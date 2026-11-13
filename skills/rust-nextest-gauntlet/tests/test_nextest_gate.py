#!/usr/bin/env python3
"""
Unit tests for nextest_gate.py.

Hermetic: no network, no Rust toolchain, no repository state. The real
nextest/cargo integration test is opt-in via NEXTEST_GATE_INTEGRATION=1.
"""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import nextest_gate  # noqa: E402


def make_args(**overrides):
    defaults = dict(
        path=".",
        profile="default",
        staged=False,
        json=False,
        dry_run=False,
        no_doctest=False,
        clippy=False,
        all_features=False,
        package=[],
        partition=None,
        allow_no_tests=False,
        require_rust=False,
    )
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def run_main(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = nextest_gate.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class TestProjectDiscovery(unittest.TestCase):
    def test_finds_nearest_manifest_from_subdirectory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Cargo.toml").write_text("[workspace]\nmembers = []\n")
            nested = root / "crates" / "core" / "src"
            nested.mkdir(parents=True)
            self.assertEqual(nextest_gate.find_project_root(nested), root.resolve())

    def test_returns_none_without_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(nextest_gate.find_project_root(Path(tmp)))


class TestStagedFilter(unittest.TestCase):
    def test_rust_relevant_paths(self):
        relevant = [
            "src/lib.rs",
            "./src/main.rs",
            "Cargo.toml",
            "Cargo.lock",
            ".config/nextest.toml",
            ".cargo/config.toml",
            "rust-toolchain.toml",
            "clippy.toml",
        ]
        for path in relevant:
            self.assertTrue(nextest_gate.is_relevant_staged_path(path), path)

    def test_non_rust_paths(self):
        irrelevant = [
            "README.md",
            "docs/architecture/05_building_block_view.md",
            "src/notes.txt",
            "package.json",
            "nextest.toml",
        ]
        for path in irrelevant:
            self.assertFalse(nextest_gate.is_relevant_staged_path(path), path)


class TestToolConfig(unittest.TestCase):
    def test_default_profile(self):
        text = nextest_gate.build_tool_config("default")
        self.assertIn("[profile.default.junit]", text)
        self.assertIn('path = "junit.xml"', text)
        self.assertNotIn("inherits", text)

    def test_named_profile(self):
        text = nextest_gate.build_tool_config("ci")
        self.assertIn("[profile.ci.junit]", text)
        self.assertIn('report-name = "nextest-gate"', text)


class TestJUnitParsing(unittest.TestCase):
    def test_counts_and_failures(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="nextest-run" tests="5" failures="2">
  <testsuite name="probe::unit">
    <testcase name="ok" classname="probe::unit" time="0.001"/>
    <testcase name="boom" classname="probe::unit" time="0.002">
      <failure type="test failure">panicked at src/lib.rs:10</failure>
    </testcase>
    <testcase name="ignored" classname="probe::unit">
      <skipped/>
    </testcase>
    <testcase name="flaky" classname="probe::unit">
      <flakyFailure>passed on retry</flakyFailure>
    </testcase>
    <testcase name="broken" classname="probe::unit">
      <error>process crashed</error>
    </testcase>
  </testsuite>
</testsuites>
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "junit.xml"
            path.write_text(xml)
            parsed = nextest_gate.parse_junit(path)

        self.assertEqual(parsed["passed"], 2)  # ok + flaky (flaky passes on retry)
        self.assertEqual(parsed["failed"], 2)
        self.assertEqual(parsed["skipped"], 1)
        self.assertEqual(parsed["flaky"], 1)
        self.assertEqual(len(parsed["failures"]), 2)
        self.assertEqual(parsed["failures"][0]["phase"], "nextest")
        self.assertIn("probe::unit::boom", parsed["failures"][0]["name"])

    def test_missing_file_is_reported_not_raised(self):
        parsed = nextest_gate.parse_junit(Path("/nonexistent/junit.xml"))
        self.assertIn("error", parsed)


class TestDoctestParsing(unittest.TestCase):
    def test_passing_summary(self):
        output = "test result: ok. 3 passed; 0 failed; 1 ignored; 0 measured"
        parsed = nextest_gate.parse_doctest_output(output, 0)
        self.assertEqual((parsed["passed"], parsed["failed"], parsed["skipped"]), (3, 0, 1))
        self.assertEqual(parsed["failures"], [])

    def test_failing_summary_extracts_block_names(self):
        output = """---- src/lib.rs - parse (line 12) stdout ----
assertion failed
failures:
    src/lib.rs - parse (line 12)

test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured
"""
        parsed = nextest_gate.parse_doctest_output(output, 101)
        self.assertEqual(parsed["failed"], 1)
        self.assertEqual(len(parsed["failures"]), 1)
        self.assertEqual(parsed["failures"][0]["phase"], "doctest")
        self.assertIn("src/lib.rs - parse", parsed["failures"][0]["name"])


class TestExitClassification(unittest.TestCase):
    def test_nextest_codes(self):
        self.assertEqual(nextest_gate.classify_nextest_exit(0, False), "passed")
        self.assertEqual(nextest_gate.classify_nextest_exit(100, False), "failed")
        self.assertEqual(nextest_gate.classify_nextest_exit(101, False), "failed")
        self.assertEqual(nextest_gate.classify_nextest_exit(4, False), "failed")
        self.assertEqual(nextest_gate.classify_nextest_exit(4, True), "passed")
        self.assertEqual(nextest_gate.classify_nextest_exit(96, False), "error")

    def test_overall_precedence(self):
        phases = [
            nextest_gate.PhaseResult(name="nextest", status="failed"),
            nextest_gate.PhaseResult(name="doctest", status="passed"),
        ]
        self.assertEqual(nextest_gate.overall_exit(phases), nextest_gate.EXIT_FAIL)

        phases.append(nextest_gate.PhaseResult(name="preflight", status="error"))
        self.assertEqual(nextest_gate.overall_exit(phases), nextest_gate.EXIT_ENV)


class TestCommandPlanning(unittest.TestCase):
    def test_nextest_command_always_has_tool_config_and_no_fail_fast(self):
        command = nextest_gate.build_nextest_command(
            "ci", Path("/tmp/tool.toml"), make_args(all_features=True, package=["core"])
        )
        joined = " ".join(command)
        self.assertIn("cargo nextest run", joined)
        self.assertIn("--tool-config-file nextest-gate:/tmp/tool.toml", joined)
        self.assertIn("--no-fail-fast", joined)
        self.assertIn("--all-features", joined)
        self.assertIn("--package core", joined)
        self.assertIn("--color never", joined)

    def test_doctest_command_is_separate_from_nextest(self):
        command = nextest_gate.build_doctest_command(make_args())
        self.assertEqual(command[:3], ["cargo", "test", "--doc"])

    def test_clippy_command_denies_warnings(self):
        command = nextest_gate.build_clippy_command(make_args(all_features=True))
        self.assertEqual(command[-2:], ["-D", "warnings"])
        self.assertIn("--all-targets", command)


class TestGateBehaviors(unittest.TestCase):
    def test_dry_run_emits_commands_without_executing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Cargo.toml").write_text("[package]\nname='probe'\nversion='0.1.0'\n")
            code, stdout, _ = run_main([str(root), "--dry-run", "--json"])
        payload = json.loads(stdout)
        self.assertEqual(code, 0)
        self.assertTrue(payload["dry_run"])
        self.assertIn("cargo nextest run", " ".join(payload["phases"]["nextest"]["command"]))
        self.assertIn("cargo test --doc", " ".join(payload["phases"]["doctest"]["command"]))

    def test_non_rust_directory_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, _ = run_main([tmp, "--json"])
        payload = json.loads(stdout)
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "skipped")
        self.assertIn("no Cargo.toml", payload["reason"])

    def test_require_rust_turns_skip_into_environment_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, _ = run_main([tmp, "--json", "--require-rust"])
        payload = json.loads(stdout)
        self.assertEqual(code, 2)
        self.assertEqual(payload["status"], "error")

    def test_invalid_profile_is_rejected_before_cargo(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Cargo.toml").write_text("[package]\nname='probe'\n")
            code, stdout, _ = run_main([tmp, "--json", "--profile", "bad profile"])
        payload = json.loads(stdout)
        self.assertEqual(code, 2)
        self.assertIn("invalid nextest profile", payload["reason"])

    def test_staged_non_rust_change_skips(self):
        if subprocess.run(["git", "--version"], capture_output=True).returncode != 0:
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Cargo.toml").write_text("[package]\nname='probe'\nversion='0.1.0'\n")
            (root / "README.md").write_text("hello\n")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "test"], cwd=root, check=True)
            subprocess.run(["git", "add", "Cargo.toml", "README.md"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True)
            (root / "README.md").write_text("changed\n")
            subprocess.run(["git", "add", "README.md"], cwd=root, check=True)

            code, stdout, _ = run_main([str(root), "--staged", "--json"])

        payload = json.loads(stdout)
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "skipped")
        self.assertIn("no Rust-relevant staged files", payload["reason"])


@unittest.skipUnless(
    os.environ.get("NEXTEST_GATE_INTEGRATION") == "1",
    "set NEXTEST_GATE_INTEGRATION=1 to run the real cargo/nextest test",
)
class TestRealToolchain(unittest.TestCase):
    def test_end_to_end_on_temp_crate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "tests").mkdir()
            (root / "Cargo.toml").write_text(
                "[package]\nname='gate_probe'\nversion='0.1.0'\nedition='2021'\n"
            )
            (root / "src" / "lib.rs").write_text(
                "/// Adds numbers.\n///\n/// ```\n/// assert_eq!(gate_probe::add(2, 2), 4);\n/// ```\n"
                "pub fn add(a: i32, b: i32) -> i32 { a + b }\n\n"
                "#[cfg(test)]\nmod tests {\n    #[test]\n    fn unit_ok() { assert_eq!(super::add(1, 1), 2); }\n}\n"
            )
            (root / "tests" / "integration.rs").write_text(
                "#[test]\nfn integration_ok() { assert_eq!(gate_probe::add(3, 3), 6); }\n"
            )
            code, stdout, stderr = run_main([str(root), "--json"])

        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["status"], "passed")
        self.assertEqual(payload["phases"]["nextest"]["passed"], 2)
        self.assertGreaterEqual(payload["phases"]["doctest"]["passed"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
