# Check macOS by cross-compiling on Linux

Status: done (v1.16.0, 2 December 2026)

## Why

GitHub's Apple Silicon runners (`macos-latest`) are scarce. Over 29 November
to 2 December 2026, macOS jobs across the family's repositories waited a median
of 5 minutes for a runner, one in ten waited over 37 minutes, and the longest
waited 64. About 60 jobs were cancelled, nearly all before they started: a
newer push superseded them, or they hit a time limit while queued. Release pull
requests wait on this job (the 198x family's decision *198x standard project skeleton*, private,
2026-11-07), so every release waits on it too. In the same sample, jobs on
`macos-15-intel` started within seconds.

Steve chose to gate on a Linux cross-compile check, and to keep a real macOS
build and test running on the Intel runner after each merge.

## What changes in `rust-ci.yml`

1. A new job, **Cross-check (macOS)**, runs on Ubuntu for every pull request
   and push. It runs `cargo check --workspace --all-targets` for
   `aarch64-apple-darwin` and `x86_64-apple-darwin`, and again with
   `--all-features` when `all-features` is set. It compiles every
   `cfg(target_os = "macos")` path for both Apple architectures. It cannot run
   anything.
2. The macOS leg of **Build** moves from `macos-latest` to `macos-15-intel`. It
   still runs `cargo check` and `cargo test`, after each merge to the default
   branch, and on every pull request where a repository sets
   `platform-build: true`. It no longer runs on release-plz pull requests. A
   test failure there shows up after merge and before the release is merged.
3. Windows is unchanged.

The job name changes from `Build (macos-latest)` to `Build (macos-15-intel)`.
Rulesets have not required it since 2026-11-03, because ordinary pull requests
skip it. Check that before tagging.

## What it does not cover

- **Runtime behaviour on Apple Silicon.** No job runs the code on arm64 macOS
  before release. Release qualification still runs the arm64 binary on a Mac.
- **Linking.** `cargo check` does not link, so a missing framework shows up
  only in the Intel test run or at release.
- **Per-repository workflows** that pick `macos-latest` themselves:
  - Asm198x and Build198x release qualification (`test-linux-packages.yml`).
  - Build198x's `audit-workflows.yml`.
  - Emu198x's nightly `platform-tests.yml`.

  Each is a separate change in its own repository.

GitHub has said `macos-15-intel` is its last Intel image. When it retires, the
Intel test run has to move back to arm64 or stop.

## Steps

1. Measure: cross-check representative repositories in a Linux container,
   both plain and through cargo-zigbuild:
   - isa198x
   - asm198x, with and without `--all-features`, because `lua` vendors C
   - cat198x
   - an Emu198x machine crate
   - emu198x

   Use zig only where a plain check fails.
2. Edit `rust-ci.yml` and the README row. Verify by pointing asm198x's caller at
   the branch on a draft pull request. The cross-check must pass on main's code.
   It must also fail when a macOS-only compile error is planted behind
   `cfg(target_os = "macos")`.
3. Merge, tag `v1.16.0`, and move `v1`.
4. Amend the umbrella decision with a dated entry, committed with an explicit
   pathspec from a detached worktree.
5. Add `Rust / Cross-check (macOS)` as a required check to every repository
   whose `Protect main` ruleset already requires the shared CI jobs.
