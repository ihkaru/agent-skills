#!/usr/bin/env python3
"""
nextest_gate.py - Agent-first Rust test gate: cargo-nextest + doctest integrity.

Why this tool exists
--------------------
cargo-nextest is fast and gives per-test results, but it deliberately does NOT
run doctests (https://nexte.st/docs/running/ footnote). Projects that treat doc
examples as tests therefore lose coverage silently if they switch to nextest.
This gate always pairs `cargo nextest run` with `cargo test --doc`.

Design contract (AI-agent-ready)
--------------------------------
- Non-interactive, no prompts, no pager, no ANSI when piped.
- `--json` keeps stdout machine-readable (child output goes to stderr).
- `--dry-run` prints the exact commands without executing them.
- Typed exit codes: 0 = clean/skipped, 1 = verification failure, 2 = setup error.
- Standard library only; no third-party Python dependencies.

Usage
-----
    nextest-gate [PATH] [--profile ci] [--staged] [--json] [--dry-run]
                 [--no-doctest] [--clippy] [--all-features] [--package PKG]
                 [--partition hash:1/2] [--allow-no-tests] [--require-rust]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

TOOL_NAME = "nextest-gate"
TOOL_VERSION = "1.0.0"

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_ENV = 2

# Nextest exit codes (nextest-metadata::NextestExitCode).
NEXTEST_TEST_FAILED = 100
NEXTEST_NO_TESTS = 4
NEXTEST_SETUP_ERRORS = {95, 96}

# Files that can change Rust test outcomes.
RUST_MANIFEST_NAMES = {"Cargo.toml", "Cargo.lock"}
RUST_TOOLCHAIN_NAMES = {"rust-toolchain", "rust-toolchain.toml", "clippy.toml", ".clippy.toml"}
RUST_CONFIG_PATHS = {".config/nextest.toml", ".cargo/config.toml", ".cargo/config"}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class CommandResult:
    command: List[str]
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_s: float = 0.0
    launched: bool = True
    error: Optional[str] = None


@dataclass
class PhaseResult:
    name: str
    status: str = "skipped"  # passed | failed | skipped | error
    exit_code: Optional[int] = None
    passed: Optional[int] = None
    failed: Optional[int] = None
    skipped: Optional[int] = None
    flaky: Optional[int] = None
    duration_s: Optional[float] = None
    junit_path: Optional[str] = None
    message: Optional[str] = None
    command: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        data: Dict[str, object] = {"status": self.status}
        for key in (
            "exit_code",
            "passed",
            "failed",
            "skipped",
            "flaky",
            "duration_s",
            "junit_path",
            "message",
            "command",
        ):
            value = getattr(self, key)
            if value not in (None, [], ""):
                data[key] = value
        return data


@dataclass
class GateResult:
    status: str
    exit_code: int
    project: Optional[str]
    profile: str
    reason: Optional[str] = None
    staged: bool = False
    phases: Dict[str, PhaseResult] = field(default_factory=dict)
    failures: List[Dict[str, str]] = field(default_factory=list)
    toolchain: Dict[str, str] = field(default_factory=dict)
    duration_s: float = 0.0
    dry_run: bool = False

    def to_dict(self) -> Dict[str, object]:
        payload: Dict[str, object] = {
            "tool": TOOL_NAME,
            "version": TOOL_VERSION,
            "status": self.status,
            "exit_code": self.exit_code,
            "project": self.project,
            "profile": self.profile,
            "staged": self.staged,
            "dry_run": self.dry_run,
            "duration_s": round(self.duration_s, 3),
            "phases": {name: phase.to_dict() for name, phase in self.phases.items()},
            "failures": self.failures,
        }
        if self.reason:
            payload["reason"] = self.reason
        if self.toolchain:
            payload["toolchain"] = self.toolchain
        return payload


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested)
# ---------------------------------------------------------------------------


def find_project_root(start: Path) -> Optional[Path]:
    """Walk up from *start* to the nearest directory containing Cargo.toml."""
    path = start.resolve()
    if path.is_file():
        path = path.parent
    for candidate in (path, *path.parents):
        if (candidate / "Cargo.toml").is_file():
            return candidate
    return None


def is_relevant_staged_path(relative_path: str) -> bool:
    """Return True when a staged path can change Rust test results."""
    normalized = relative_path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    path = Path(normalized)
    if normalized.endswith(".rs"):
        return True
    if path.name in RUST_MANIFEST_NAMES or path.name in RUST_TOOLCHAIN_NAMES:
        return True
    if normalized in RUST_CONFIG_PATHS:
        return True
    # rust-toolchain.* variants such as rust-toolchain.nightly
    if path.name.startswith("rust-toolchain"):
        return True
    return False


def build_tool_config(profile: str) -> str:
    """JUnit-only tool config for the selected profile.

    The profile inherits settings from the repository's own profile because no
    `inherits` key is emitted: nextest merges config layers, and the repository
    config has higher priority than `--tool-config-file`.
    """
    safe_profile = profile.replace("\n", " ").strip() or "default"
    return (
        "# Generated by nextest-gate; deleted after the run.\n"
        f"[profile.{safe_profile}.junit]\n"
        'path = "junit.xml"\n'
        'report-name = "nextest-gate"\n'
    )


def parse_junit(junit_path: Path) -> Dict[str, object]:
    """Parse a nextest JUnit report into counts plus failure details."""
    result: Dict[str, object] = {
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "flaky": 0,
        "failures": [],
    }
    try:
        root = ET.parse(str(junit_path)).getroot()
    except (ET.ParseError, OSError) as exc:
        result["error"] = f"cannot parse JUnit report: {exc}"
        return result

    failures: List[Dict[str, str]] = []
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        full_name = "::".join(part for part in (classname, name) if part) or "unknown-test"
        failure_el = case.find("failure")
        if failure_el is None:
            failure_el = case.find("error")
        skipped_el = case.find("skipped")
        flaky_el = case.find("flakyFailure")

        if failure_el is not None:
            result["failed"] = int(result["failed"]) + 1
            message = (failure_el.text or failure_el.get("message") or "").strip()
            failures.append(
                {
                    "phase": "nextest",
                    "name": full_name,
                    "message": message[:4000],
                }
            )
        elif skipped_el is not None:
            result["skipped"] = int(result["skipped"]) + 1
        else:
            result["passed"] = int(result["passed"]) + 1

        if flaky_el is not None:
            result["flaky"] = int(result["flaky"]) + 1

    result["failures"] = failures
    return result


DOCTEST_SUMMARY_RE = re.compile(
    r"test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored"
)
DOCTEST_BLOCK_RE = re.compile(r"^---- (.+?) stdout ----$", re.MULTILINE)
CLIPPY_LINE_RE = re.compile(r"^(?:error|warning)(?:\[[^\]]+\])?: (.+)$", re.MULTILINE)


def parse_doctest_output(output: str, exit_code: int) -> Dict[str, object]:
    passed = failed = ignored = 0
    for match in DOCTEST_SUMMARY_RE.finditer(output):
        passed += int(match.group(2))
        failed += int(match.group(3))
        ignored += int(match.group(4))
    failures: List[Dict[str, str]] = []
    if exit_code != 0 or failed:
        names = DOCTEST_BLOCK_RE.findall(output) or ["doctest"]
        for name in names:
            failures.append(
                {
                    "phase": "doctest",
                    "name": name.strip(),
                    "message": output.strip()[-4000:],
                }
            )
    return {
        "passed": passed,
        "failed": failed,
        "skipped": ignored,
        "failures": failures,
    }


def parse_clippy_output(output: str) -> List[Dict[str, str]]:
    findings: List[Dict[str, str]] = []
    for match in CLIPPY_LINE_RE.finditer(output):
        findings.append({"phase": "clippy", "name": "clippy", "message": match.group(0).strip()})
        if len(findings) >= 20:
            break
    if not findings and output.strip():
        findings.append({"phase": "clippy", "name": "clippy", "message": output.strip()[-4000:]})
    return findings


def classify_nextest_exit(exit_code: int, allow_no_tests: bool) -> str:
    if exit_code == 0:
        return "passed"
    if exit_code == NEXTEST_TEST_FAILED:
        return "failed"
    if exit_code == 101:  # cargo build/compile failure: a verification failure
        return "failed"
    if exit_code == NEXTEST_NO_TESTS:
        return "passed" if allow_no_tests else "failed"
    return "error"


def classify_cargo_exit(exit_code: int) -> str:
    return "passed" if exit_code == 0 else "failed"


def overall_exit(phases: Sequence[PhaseResult]) -> int:
    if any(phase.status == "error" for phase in phases):
        return EXIT_ENV
    if any(phase.status == "failed" for phase in phases):
        return EXIT_FAIL
    return EXIT_OK


def find_junit_report(target_dir: Path, profile: str) -> Optional[Path]:
    base = target_dir / "nextest" / profile
    candidate = base / "junit.xml"
    if candidate.is_file():
        return candidate
    if base.is_dir():
        reports = sorted(base.rglob("*.xml"))
        if reports:
            return reports[0]
    return None


# ---------------------------------------------------------------------------
# Execution helpers
# ---------------------------------------------------------------------------


def run_command(
    command: Sequence[str],
    cwd: Path,
    capture: bool,
    env: Optional[Dict[str, str]] = None,
) -> CommandResult:
    started = time.monotonic()
    try:
        if capture:
            completed = subprocess.run(
                list(command),
                cwd=str(cwd),
                capture_output=True,
                text=True,
                env=env,
            )
            return CommandResult(
                command=list(command),
                exit_code=completed.returncode,
                stdout=completed.stdout or "",
                stderr=completed.stderr or "",
                duration_s=time.monotonic() - started,
            )
        completed = subprocess.run(list(command), cwd=str(cwd), env=env)
        return CommandResult(
            command=list(command),
            exit_code=completed.returncode,
            duration_s=time.monotonic() - started,
        )
    except FileNotFoundError as exc:
        return CommandResult(
            command=list(command),
            exit_code=127,
            duration_s=time.monotonic() - started,
            launched=False,
            error=str(exc),
        )


def echo_streams(result: CommandResult) -> None:
    if result.stdout:
        sys.stderr.write(result.stdout)
        if not result.stdout.endswith("\n"):
            sys.stderr.write("\n")
    if result.stderr:
        sys.stderr.write(result.stderr)
        if not result.stderr.endswith("\n"):
            sys.stderr.write("\n")
    sys.stderr.flush()


def child_env() -> Dict[str, str]:
    env = dict(os.environ)
    env.setdefault("CARGO_TERM_COLOR", "never")
    env.setdefault("NO_COLOR", "1")
    # nextest reads this for pager/progress; keep CI logs clean.
    env.setdefault("NEXTEST_SHOW_PROGRESS", "none")
    return env


def cargo_metadata(project: Path) -> Dict[str, object]:
    result = run_command(
        ["cargo", "metadata", "--no-deps", "--format-version", "1"],
        cwd=project,
        capture=True,
        env=child_env(),
    )
    if result.exit_code != 0:
        return {}
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}


def preflight(project: Path) -> Optional[PhaseResult]:
    """Validate cargo + cargo-nextest before touching the project."""
    if shutil.which("cargo") is None:
        return PhaseResult(
            name="preflight",
            status="error",
            message="cargo not found in PATH; install Rust from https://rustup.rs",
        )
    result = run_command(
        ["cargo", "nextest", "--version"],
        cwd=project,
        capture=True,
        env=child_env(),
    )
    if result.exit_code != 0:
        detail = (result.stderr or result.stdout).strip()
        return PhaseResult(
            name="preflight",
            status="error",
            exit_code=result.exit_code,
            message=(
                "cargo-nextest is not installed or failed to start. "
                "Install it with `cargo install cargo-nextest --locked` "
                "(or download a prebuilt binary from https://get.nexte.st)."
                + (f" Detail: {detail[:500]}" if detail else "")
            ),
        )
    return None


def git_staged_paths(project: Path) -> List[str]:
    root = run_command(
        ["git", "-C", str(project), "rev-parse", "--show-toplevel"],
        cwd=project,
        capture=True,
        env=child_env(),
    )
    if root.exit_code != 0:
        raise RuntimeError("not a git repository; remove --staged or run inside a git checkout")
    git_root = root.stdout.strip()
    staged = run_command(
        ["git", "-C", git_root, "diff", "--cached", "--name-only", "--diff-filter=ACMRD", "-z"],
        cwd=project,
        capture=True,
        env=child_env(),
    )
    if staged.exit_code != 0:
        raise RuntimeError((staged.stderr or "git diff --cached failed").strip())
    return [item for item in staged.stdout.split("\0") if item]


# ---------------------------------------------------------------------------
# Command planning
# ---------------------------------------------------------------------------


def build_nextest_command(
    profile: str,
    tool_config: Path,
    args: argparse.Namespace,
) -> List[str]:
    command = [
        "cargo",
        "nextest",
        "run",
        "--profile",
        profile,
        "--tool-config-file",
        f"{TOOL_NAME}:{tool_config}",
        "--no-fail-fast",
        "--color",
        "never",
        "--no-pager",
        "--show-progress",
        "none",
        "--status-level",
        "fail",
        "--final-status-level",
        "flaky",
        "--failure-output",
        "immediate-final",
    ]
    if args.allow_no_tests:
        command.extend(["--no-tests", "pass"])
    if args.all_features:
        command.append("--all-features")
    for package in args.package:
        command.extend(["--package", package])
    if args.partition:
        command.extend(["--partition", args.partition])
    return command


def build_doctest_command(args: argparse.Namespace) -> List[str]:
    command = ["cargo", "test", "--doc", "--color", "never"]
    if args.all_features:
        command.append("--all-features")
    for package in args.package:
        command.extend(["--package", package])
    return command


def build_clippy_command(args: argparse.Namespace) -> List[str]:
    command = ["cargo", "clippy", "--all-targets", "--color", "never"]
    if args.all_features:
        command.append("--all-features")
    for package in args.package:
        command.extend(["--package", package])
    command.extend(["--", "-D", "warnings"])
    return command


# ---------------------------------------------------------------------------
# Gate orchestration
# ---------------------------------------------------------------------------


def run_gate(args: argparse.Namespace) -> GateResult:
    started = time.monotonic()
    project_path = Path(args.path).expanduser()
    result = GateResult(
        status="skipped",
        exit_code=EXIT_OK,
        project=None,
        profile=args.profile,
        staged=args.staged,
        dry_run=args.dry_run,
    )

    if not project_path.exists():
        result.status = "error"
        result.exit_code = EXIT_ENV
        result.reason = f"path does not exist: {project_path}"
        result.duration_s = time.monotonic() - started
        return result

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.profile):
        result.status = "error"
        result.exit_code = EXIT_ENV
        result.reason = f"invalid nextest profile name: {args.profile!r}"
        result.duration_s = time.monotonic() - started
        return result

    if args.profile.startswith("default-"):
        result.status = "error"
        result.exit_code = EXIT_ENV
        result.reason = "profile names starting with 'default-' are reserved by nextest"
        result.duration_s = time.monotonic() - started
        return result

    project = find_project_root(project_path)
    if project is None:
        if args.require_rust:
            result.status = "error"
            result.exit_code = EXIT_ENV
            result.reason = f"no Cargo.toml found at or above {project_path}"
        else:
            result.reason = "no Cargo.toml found; nothing to verify"
        result.duration_s = time.monotonic() - started
        return result

    result.project = str(project)

    if args.staged:
        try:
            staged = git_staged_paths(project)
        except RuntimeError as exc:
            result.status = "error"
            result.exit_code = EXIT_ENV
            result.reason = str(exc)
            result.duration_s = time.monotonic() - started
            return result
        relevant = [path for path in staged if is_relevant_staged_path(path)]
        if not relevant:
            result.reason = f"no Rust-relevant staged files ({len(staged)} staged path(s) checked)"
            result.duration_s = time.monotonic() - started
            return result

    if args.dry_run:
        tool_config = Path(tempfile.gettempdir()) / f"{TOOL_NAME}.dry-run.toml"
        result.phases["nextest"] = PhaseResult(
            name="nextest",
            status="skipped",
            command=build_nextest_command(args.profile, tool_config, args),
        )
        result.phases["doctest"] = PhaseResult(
            name="doctest",
            status="skipped",
            command=[] if args.no_doctest else build_doctest_command(args),
        )
        if args.clippy:
            result.phases["clippy"] = PhaseResult(
                name="clippy",
                status="skipped",
                command=build_clippy_command(args),
            )
        result.reason = "dry run"
        result.duration_s = time.monotonic() - started
        return result

    setup_error = preflight(project)
    if setup_error is not None:
        result.phases["preflight"] = setup_error
        result.status = "error"
        result.exit_code = EXIT_ENV
        result.failures.append(
            {
                "phase": "preflight",
                "name": "toolchain",
                "message": setup_error.message or "preflight failed",
            }
        )
        result.duration_s = time.monotonic() - started
        return result

    metadata = cargo_metadata(project)
    target_dir = Path(str(metadata.get("target_directory") or project / "target"))
    result.toolchain["nextest"] = "available"

    tool_config_path: Optional[Path] = None
    phases: List[PhaseResult] = []
    try:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".toml", prefix="nextest-gate-", delete=False
        ) as handle:
            handle.write(build_tool_config(args.profile))
            tool_config_path = Path(handle.name)

        # Phase 1: nextest (all test binaries, process-per-test, parallel).
        # Remove a stale report first: if the build fails, nextest never writes a
        # new one and old evidence must not be reported as this run's result.
        stale_report = find_junit_report(target_dir, args.profile)
        if stale_report is not None:
            try:
                stale_report.unlink()
            except OSError:
                pass
        nextest_command = build_nextest_command(args.profile, tool_config_path, args)
        nextest_capture = bool(args.json)
        nextest_run = run_command(
            nextest_command,
            cwd=project,
            capture=nextest_capture,
            env=child_env(),
        )
        if nextest_capture:
            echo_streams(nextest_run)
        nextest_phase = PhaseResult(
            name="nextest",
            status=classify_nextest_exit(nextest_run.exit_code, args.allow_no_tests),
            exit_code=nextest_run.exit_code,
            duration_s=round(nextest_run.duration_s, 3),
            command=nextest_command,
        )
        if not nextest_run.launched:
            nextest_phase.status = "error"
            nextest_phase.message = nextest_run.error or "failed to launch cargo nextest"
        elif nextest_run.exit_code == NEXTEST_NO_TESTS and not args.allow_no_tests:
            nextest_phase.message = "no tests found (pass --allow-no-tests to accept this)"
        elif nextest_run.exit_code == 101:
            nextest_phase.message = "cargo build failed; see stderr for compiler diagnostics"
        elif nextest_run.exit_code in NEXTEST_SETUP_ERRORS:
            nextest_phase.message = "nextest configuration/setup error; see stderr for details"

        junit_path = find_junit_report(target_dir, args.profile)
        if junit_path is not None:
            parsed = parse_junit(junit_path)
            nextest_phase.passed = int(parsed["passed"])
            nextest_phase.failed = int(parsed["failed"])
            nextest_phase.skipped = int(parsed["skipped"])
            nextest_phase.flaky = int(parsed["flaky"])
            nextest_phase.junit_path = str(junit_path)
            if parsed.get("error"):
                nextest_phase.message = str(parsed["error"])
            result.failures.extend(parsed["failures"])  # type: ignore[arg-type]
        phases.append(nextest_phase)
        result.phases["nextest"] = nextest_phase

        # A broken toolchain/config should stop the gate; a test failure should not.
        if nextest_phase.status == "error":
            result.status = "error"
            result.exit_code = EXIT_ENV
            result.duration_s = time.monotonic() - started
            return result

        # Phase 2: doctests. nextest cannot run these, so they are mandatory.
        if args.no_doctest:
            doctest_phase = PhaseResult(
                name="doctest",
                status="skipped",
                message="disabled with --no-doctest",
            )
        else:
            doctest_command = build_doctest_command(args)
            doctest_run = run_command(
                doctest_command,
                cwd=project,
                capture=True,
                env=child_env(),
            )
            echo_streams(doctest_run)
            parsed_doctest = parse_doctest_output(
                (doctest_run.stdout or "") + (doctest_run.stderr or ""),
                doctest_run.exit_code,
            )
            doctest_phase = PhaseResult(
                name="doctest",
                status=classify_cargo_exit(doctest_run.exit_code),
                exit_code=doctest_run.exit_code,
                passed=int(parsed_doctest["passed"]),
                failed=int(parsed_doctest["failed"]),
                skipped=int(parsed_doctest["skipped"]),
                duration_s=round(doctest_run.duration_s, 3),
                command=doctest_command,
            )
            if not doctest_run.launched:
                doctest_phase.status = "error"
                doctest_phase.message = doctest_run.error or "failed to launch cargo test --doc"
            result.failures.extend(parsed_doctest["failures"])  # type: ignore[arg-type]
        phases.append(doctest_phase)
        result.phases["doctest"] = doctest_phase

        # Phase 3: optional clippy gate (BeautifulRust lints live in Cargo.toml).
        if args.clippy:
            clippy_command = build_clippy_command(args)
            clippy_run = run_command(
                clippy_command,
                cwd=project,
                capture=True,
                env=child_env(),
            )
            echo_streams(clippy_run)
            combined = (clippy_run.stdout or "") + (clippy_run.stderr or "")
            clippy_phase = PhaseResult(
                name="clippy",
                status=classify_cargo_exit(clippy_run.exit_code),
                exit_code=clippy_run.exit_code,
                duration_s=round(clippy_run.duration_s, 3),
                command=clippy_command,
            )
            if not clippy_run.launched:
                clippy_phase.status = "error"
                clippy_phase.message = (
                    clippy_run.error
                    or "failed to launch cargo clippy; install it with `rustup component add clippy`"
                )
            elif clippy_run.exit_code != 0:
                if re.search(r"no such command|not installed|component 'clippy'", combined, re.I):
                    clippy_phase.status = "error"
                    clippy_phase.message = (
                        "cargo clippy is unavailable; install it with "
                        "`rustup component add clippy`"
                    )
                else:
                    result.failures.extend(parse_clippy_output(combined))
            phases.append(clippy_phase)
            result.phases["clippy"] = clippy_phase

        result.exit_code = overall_exit(phases)
        result.status = {EXIT_OK: "passed", EXIT_FAIL: "failed", EXIT_ENV: "error"}[
            result.exit_code
        ]
        result.duration_s = time.monotonic() - started
        return result
    finally:
        if tool_config_path is not None:
            try:
                tool_config_path.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def format_phase(phase: PhaseResult) -> str:
    label = phase.status.upper()
    if phase.status == "passed":
        counts = []
        if phase.passed is not None:
            counts.append(f"{phase.passed} passed")
        if phase.failed is not None:
            counts.append(f"{phase.failed} failed")
        if phase.skipped is not None:
            counts.append(f"{phase.skipped} skipped")
        if phase.flaky:
            counts.append(f"{phase.flaky} flaky")
        detail = ", ".join(counts) if counts else "ok"
    elif phase.status == "failed":
        detail = phase.message or f"exit {phase.exit_code}"
    elif phase.status == "skipped":
        detail = phase.message or "skipped"
    else:
        detail = phase.message or "error"
    duration = f" ({phase.duration_s:.2f}s)" if phase.duration_s else ""
    return f"  {phase.name:<8} {label:<7} {detail}{duration}"


def print_human(result: GateResult) -> None:
    print(f"{TOOL_NAME} v{TOOL_VERSION}")
    if result.project:
        print(f"project: {result.project}")
    print(f"profile: {result.profile}")
    if result.staged:
        print("mode: staged")
    if result.dry_run:
        print("mode: dry-run")
    if result.reason:
        print(f"reason: {result.reason}")
    print("")
    for phase in result.phases.values():
        print(format_phase(phase))
        if result.dry_run and phase.command:
            print(f"    $ {shlex.join(phase.command)}")
    if result.failures:
        print("")
        print("failures:")
        for failure in result.failures[:20]:
            print(f"  [{failure.get('phase')}] {failure.get('name')}")
    print("")
    print(f"RESULT: {result.status.upper()}")
    if result.status == "error" and result.phases.get("preflight"):
        print(result.phases["preflight"].message or "")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description=(
            "Rust test gate: cargo-nextest for test binaries plus cargo test --doc "
            "for doctests (which nextest cannot run)."
        ),
        epilog=(
            "Examples:\n"
            "  nextest-gate\n"
            "  nextest-gate --profile ci --json\n"
            "  nextest-gate --staged            # pre-commit fast path\n"
            "  nextest-gate --clippy --all-features\n"
            "  nextest-gate --dry-run\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="project directory or file inside a Cargo workspace (default: .)",
    )
    parser.add_argument(
        "--profile",
        default="default",
        help="nextest profile to run (default: default; use ci when the repo defines it)",
    )
    parser.add_argument(
        "--staged",
        action="store_true",
        help="skip in <0.1s unless a Rust-relevant file is staged in git",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON on stdout")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the commands without executing them",
    )
    parser.add_argument(
        "--no-doctest",
        action="store_true",
        help="skip cargo test --doc (unsafe: doc examples stop being tested)",
    )
    parser.add_argument(
        "--clippy",
        action="store_true",
        help="also run cargo clippy --all-targets -- -D warnings",
    )
    parser.add_argument(
        "--all-features",
        action="store_true",
        help="enable all features for nextest, doctests, and clippy",
    )
    parser.add_argument(
        "--package",
        action="append",
        default=[],
        metavar="PKG",
        help="limit to a package (repeatable)",
    )
    parser.add_argument(
        "--partition",
        default=None,
        metavar="SPEC",
        help="nextest partition, e.g. hash:1/2 or count:2/3",
    )
    parser.add_argument(
        "--allow-no-tests",
        action="store_true",
        help="treat 'no tests found' as success (nextest exit code 4)",
    )
    parser.add_argument(
        "--require-rust",
        action="store_true",
        help="fail with exit 2 instead of skipping when no Cargo.toml is found",
    )
    parser.add_argument("--version", action="version", version=f"{TOOL_NAME} {TOOL_VERSION}")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = run_gate(args)
    except KeyboardInterrupt:
        print(f"{TOOL_NAME}: interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # defensive: never traceback in agent pipelines
        if args.json:
            print(
                json.dumps(
                    {
                        "tool": TOOL_NAME,
                        "version": TOOL_VERSION,
                        "status": "error",
                        "exit_code": EXIT_ENV,
                        "reason": f"{type(exc).__name__}: {exc}",
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            print(f"{TOOL_NAME}: error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ENV

    if args.json:
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
    else:
        print_human(result)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
