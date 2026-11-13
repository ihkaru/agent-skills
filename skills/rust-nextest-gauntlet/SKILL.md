---
name: rust-nextest-gauntlet
description: >-
  Fast, agent-first Rust test verification with cargo-nextest plus mandatory
  doctest execution (cargo test --doc), because nextest does not run doctests.
  Use whenever writing, reviewing, or refactoring Rust, wiring CI/pre-commit
  gates for Cargo workspaces, or combining nextest with BeautifulRust's
  rust-best-practices, rust-review, rust-port skills and clippy lint set.
---

# Rust Nextest Gauntlet: process-per-test plus doctest integrity

A repo-agnostic verification gate for Rust workspaces. It runs
`cargo nextest run` for test binaries and **always** pairs it with
`cargo test --doc`, then reports machine-readable evidence.

---

## Why this skill exists

`cargo-nextest` is faster and more informative than `cargo test`: it lists tests
before running them, executes each test in its own process, retries flaky tests,
enforces timeouts, and emits JUnit XML.

It also **does not run doctests**. The nextest documentation states:

> Doctests are currently not supported ... run doctests in a separate step with
> `cargo test --doc`.

Projects that treat doc examples as tests — BeautifulRust explicitly does —
silently lose coverage when they switch to nextest. `nextest-gate` closes that
gap by construction: the doctest phase is not optional unless you pass
`--no-doctest` explicitly.

---

## Install

```bash
cargo install cargo-nextest --locked
# or a prebuilt binary: https://get.nexte.st
```

The gate itself is a single Python 3 standard-library script and is installed by
this repository's `install.sh` as `nextest-gate` in `~/.local/bin`.

---

## The gate

```bash
nextest-gate                       # nextest + doctests
nextest-gate --profile ci --json   # CI profile, machine-readable
nextest-gate --staged              # pre-commit fast path (<0.1s if no Rust change)
nextest-gate --clippy --all-features
nextest-gate --dry-run             # print commands, execute nothing
```

Exit codes:

| Code | Meaning |
|---|---|
| `0` | Clean, or skipped because the path has no `Cargo.toml` / no staged Rust files |
| `1` | Verification failure: tests, doctests, compile error, or clippy |
| `2` | Setup error: cargo/nextest missing, invalid profile, git/staged problem |

`--json` keeps stdout pure JSON. Child process output goes to stderr, so agents
can parse stdout without ANSI or progress-bar noise.

Minimal JSON shape:

```json
{
  "status": "failed",
  "exit_code": 1,
  "project": "/repo",
  "profile": "ci",
  "phases": {
    "nextest": {"status": "failed", "passed": 2, "failed": 1, "skipped": 0,
                 "junit_path": "/repo/target/nextest/ci/junit.xml"},
    "doctest": {"status": "passed", "passed": 4, "failed": 0, "skipped": 0}
  },
  "failures": [{"phase": "nextest", "name": "probe::boom", "message": "..."}]
}
```

---

## Direct commands (when you do not need the gate)

```bash
# Fast local loop: test binaries only.
cargo nextest run

# Mandatory companion: doctests. Never skip this in CI.
cargo test --doc

# CI profile with retries, timeouts, and JUnit.
cargo nextest run --profile ci --no-fail-fast
```

Recommended repository config (`.config/nextest.toml`):

```toml
[profile.default]
fail-fast = false

[profile.ci]
fail-fast = false
retries = 2
slow-timeout = { period = "30s", terminate-after = 4 }
status-level = "fail"
final-status-level = "slow"

[profile.ci.junit]
path = "junit.xml"
```

`nextest-gate` injects a JUnit tool-config for the selected profile, so a repo
does not have to duplicate the `junit` block. If the repo already defines one,
the repo's path wins and the gate discovers it under `target/nextest/<profile>/`.

---

## Workflow (Old Coder gauntlet)

1. **Spec & blast radius** — map callers/callees before editing Rust.
2. **RED** — write a failing unit/integration/doctest.
3. **GREEN** — minimal implementation.
4. **REFACTOR + evidence** — run:
   ```bash
   nextest-gate --profile ci --clippy --all-features
   ```
   Report the JSON summary and exit code as evidence.
5. **Commit** — pre-commit hook runs `nextest-gate --staged`.

---

## Combining with BeautifulRust

BeautifulRust provides three Agent Skills (`rust-best-practices`, `rust-review`,
`rust-port`) and a drop-in clippy lint set. They are complementary:

| BeautifulRust | This gate | How they combine |
|---|---|---|
| `cargo test` in its checklists | `cargo nextest run` | Replace the runner; keep doctests |
| clippy lints in `lints/lints.toml` | optional `--clippy` | Gate runs `clippy --all-targets -D warnings` |
| Doc examples are tests | nextest cannot run them | Gate's mandatory `cargo test --doc` phase |
| `claude plugin eval` | — | Model evaluation stays a separate harness |
| criterion/divan benches | — | Keep `cargo bench`; nextest is not a bench runner |
| custom harness (`harness = false`) | — | Must use libtest-mimic or adapt to nextest |

Reference-only integration: install upstream with
`npx skills add morganlinton/BeautifulRust`, or copy the skill folders. Do not
vendor the whole repository into this one; see
[`references/beautiful-rust-integration.md`](./references/beautiful-rust-integration.md)
for the pinned revision, license, and exact commands.

---

## Limitations and policy

- **Doctests are never covered by nextest.** `--no-doctest` exists only for
  emergency debugging; CI must not use it.
- `libtest-json` output is experimental and requires
  `NEXTEST_EXPERIMENTAL_LIBTEST_JSON=1`. This gate uses stable JUnit XML instead.
- Retries can mask flaky tests. Keep `retries` in the CI profile only, and treat
  final failures as failures.
- Do not run `cargo test` and `cargo nextest run` as substitutes for each other;
  run nextest for test binaries and cargo test for doctests.
- Compile failures surface as exit `1` (verification), missing tools as exit `2`
  (environment), so agents can react correctly.

---

## Verification

```bash
python3 skills/rust-nextest-gauntlet/tests/test_nextest_gate.py
# real cargo/nextest round-trip (opt-in):
NEXTEST_GATE_INTEGRATION=1 python3 skills/rust-nextest-gauntlet/tests/test_nextest_gate.py TestRealToolchain
```
