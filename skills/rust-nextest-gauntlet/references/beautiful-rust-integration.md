# BeautifulRust × cargo-nextest integration notes

Reference material for the `rust-nextest-gauntlet` skill. This file records what
was verified, not assumptions from a README.

## Upstream snapshot

- Repository: `https://github.com/morganlinton/BeautifulRust`
- Verified commit: `b9718436d77ee7bcf17cdcb6aa27628feb95d97a` (2026-11-08)
- License: MIT (skill text, digests, banner, generator scripts)
- Contents: three Agent Skills (`rust-best-practices`, `rust-review`,
  `rust-port`), a drop-in clippy lint set (`lints/`), an MCP server (`mcp/`),
  eval cases, and a benchmark harness.

It is **not** a Cargo workspace. The only Rust crate is `lints/check/`, a
deliberate one-violation-per-lint fixture. Therefore "integration" means using
nextest as the test runner for repositories that adopt the skills and lints, not
merging two codebases.

## Verified compatibility matrix

| Concern | BeautifulRust expectation | cargo-nextest behavior | Resolution |
|---|---|---|---|
| Unit/integration tests | `cargo test` | runs all test binaries, process-per-test | use nextest |
| Doctests | "Doc examples are tests too" | not supported (issue #16) | mandatory `cargo test --doc` |
| Clippy lints | `cargo clippy --all-targets --all-features -- -D warnings` | not a test runner | optional `nextest-gate --clippy` |
| Eval harness | `claude plugin eval ...` | not a model evaluator | keep separate |
| Criterion/divan | `cargo bench` | nextest has benchmark support only for compatible harnesses | keep `cargo bench` |
| Custom harness | `harness = false` allowed | needs libtest-mimic 0.4.0 / >=0.5.2 | audit per crate |
| CI evidence | test logs | JUnit XML at `target/nextest/<profile>/junit.xml` | parse JUnit |

## Exact upstream commands

From `skills/rust-best-practices/SKILL.md` (pre-handback checklist):

```bash
cargo fmt
cargo clippy --all-targets --all-features -- -D warnings
cargo test
cargo doc --no-deps
```

From `skills/rust-review/SKILL.md`:

```bash
cargo fmt --check
cargo clippy --all-targets --all-features -- -W clippy::pedantic
cargo test
```

From `skills/rust-port/SKILL.md`:

```bash
cargo build
cargo test
cargo clippy --all-targets -- -D warnings
```

Recommended replacement for the `cargo test` line:

```bash
cargo nextest run --profile ci --no-fail-fast
cargo test --doc
```

Or, as one evidence-producing command:

```bash
nextest-gate --profile ci --clippy --all-features
```

## Adoption sequence for a repository

1. Copy the lint configuration, as upstream documents:
   - `lints/clippy.toml` next to the crate's `Cargo.toml`
   - paste the `[lints]` block from `lints/lints.toml`
2. Add `.config/nextest.toml` with a `ci` profile (see
   `assets/nextest.toml.example`).
3. Add the gate to CI:
   ```bash
   nextest-gate --profile ci --json > nextest-gate.json
   ```
4. Add the pre-commit hook (optional):
   ```yaml
   - id: nextest-gate
     entry: nextest-gate --staged
     language: python
     pass_filenames: false
     always_run: true
   ```
5. Keep `cargo test --doc` in CI even if every other test runs through nextest.

## Known traps

1. **Silent doctest loss.** Switching `cargo test` to `cargo nextest run` without
   the doctest step removes coverage without failing CI. This is the primary
   reason the gate exists.
2. **Doctest output is not per-test in cargo's default format.** The gate parses
   `test result:` summaries and `---- <name> stdout ----` blocks.
3. **Experimental JSON.** `--message-format libtest-json-plus` requires
   `NEXTEST_EXPERIMENTAL_LIBTEST_JSON=1`; use JUnit for stable parsing.
4. **Profile inheritance across config layers.** A profile declared in
   `--tool-config-file` cannot inherit a profile defined only in the repository
   config (verified: exit 96, "inherits from an unknown profile"). The gate
   therefore adds `junit` to the *same* profile name; repository config keeps
   priority and the settings still merge.
5. **Retries hide flakiness.** Use `retries` only in CI and keep final failures
   failing (`flaky-result = "fail"` is nextest's default).
6. **Custom harnesses.** `harness = false` binaries must follow nextest's
   listing protocol; libtest-mimic is the supported path.

## License and attribution

BeautifulRust is MIT licensed. If you copy its files into a repository, keep the
upstream `LICENSE` and attribution. This integration is reference-only: it links
to upstream and does not redistribute the skills, lints, MCP server, or evals.
