# Release binaries from one shared workflow

Status: piloting (9 December 2026). No release has been run through it yet.

## Why

Each emulator family repository will ship one binary, and each should release
it the way `emu198x/emu198x` does: build every target, sign and notarise on
macOS, bind each archive to its source with a receipt, qualify the Linux
packages, publish the GitHub release, then publish the Homebrew formulae and
announce it. That path lived only in Emu198x's `release.yml` and `scripts/`.
Copying it into every repository would give the family one release path per
repository, each drifting on its own.

## What moves here

1. `.github/workflows/binary-release.yml` (`workflow_call`) is Emu198x's
   `release.yml` job graph: `plan`, `build-local-artifacts`,
   `build-global-artifacts`, `host`, `custom-qualify-packages`,
   `publish-homebrew-formula`, `announce` and `custom-notify-discord`. Steps,
   order, conditions, runners, permissions and timeouts are unchanged, except
   where this plan says otherwise. `custom-qualify-packages` is the `install`
   job that `qualify-packages.yml` reached through `test-linux-packages.yml`,
   folded in, because a `./` reference in a shared workflow cannot name a file
   in the caller. The Discord notice calls `discord-release.yml@v1` directly,
   as Emu198x's `notify-discord.yml` wrapper did.
2. The scripts, with their tests, under this repository's naming:
   `source_lock.py`, `publish_github_release.py`, `qualify_linux_packages.py`
   (Emu198x's `test-linux-packages.py`), `smoke_package.sh`,
   `dist_apt_packages.py`, `test_release_homebrew.py`, and
   `release_apt_install.sh`.
3. `.github/actionlint.yaml`, carrying the shellcheck findings that were
   accepted for dist's generated lines in Emu198x.

## What changes in the move

- **Inputs.** `homebrew-tap-repository` and `package-prefix` are required, so
  no caller inherits Emu198x's values by accident. `workflows-ref` defaults to
  `v1`. `pre-build` is a shell command run after the dependencies and before
  the build, with the target triples in `$TARGETS`; Emu198x passes the command
  that builds its GTK window. `qualify-linux-packages` lists the apt packages
  the Linux qualification job needs. `linux-gtk-window` and `package-exercise`
  say what a caller's packages carry (below).
- **What the packages carry.** `smoke_package.sh` no longer assumes the suite.
  Past its `--help` check it does two things only when asked, and both inputs
  default to empty, so a caller that passes nothing gets neither.
  `linux-gtk-window` is the file name of a GTK window every Linux package
  holds under `share/<package>/libexec/`; set, a package without it, or whose
  copy does not link GTK 4, fails. `package-exercise` is a script in the
  caller's checkout, run for each package as `bash <script> <package>
  <bin dir> <scratch dir>`; it picks the packages it applies to and fails by
  exiting non-zero. The job passes them on as `PACKAGE_GTK_WINDOW` and
  `PACKAGE_EXERCISE`, the way `package-prefix` becomes `PACKAGE_PREFIX`.
  Emu198x passes `emu198x-gtk-window` and `scripts/smoke-nes-frame.sh`, which
  is the NES frame test the script used to hold, so its releases check what
  they did before.
- **Secrets.** All ten are declared optional and passed by name, because
  `secrets: inherit` reaches only within one organisation. A missing secret
  arrives empty, which is what the Apple signing gate already reads: none set
  builds unsigned with a notice, some set fails.
- **Where the scripts run from.** Each job that runs one checks this
  repository out to `.198x-workflows`, moves it to `$RUNNER_TEMP`, and uses the
  copy there. It cannot stay in the workspace: `source_lock.py` compares the
  working `Cargo.lock` with `HEAD`, and an untracked folder makes the
  checkout dirty. The scripts read `Cargo.toml`, `Cargo.lock` and
  `target/distrib` from the working directory, which is the caller's checkout.
- **The package prefix.** `source_lock.py` and `smoke_package.sh` read it from
  `PACKAGE_PREFIX`, defaulting to `emu198x-` so the tests and Emu198x stay as
  they were.
- **The apt script.** `release_apt_install.sh` is a copy of Emu198x's
  `scripts/ci/apt-install.sh`. `apt_install.sh` differs in behaviour (it runs
  under `set -e`, sleeps 10, 20 then 30 seconds between attempts, and checks
  for mirror rotation once), so the release path keeps the script it ran with.
- **Tests that read the caller.** The controls in `test_source_lock.py` that
  read the caller's `Cargo.toml` and `.gitattributes` are skipped here and run
  in the release job, from the caller's checkout.
- **Concurrency.** `test-linux-packages.yml` gave the install job its own
  group, `linux-packages-<ref>`. Concurrency belongs to the caller, so that
  group is gone. The caller's release group still applies to the whole run.

## Still in Emu198x for now

`scripts/build-gtk-window.sh`, the crate it builds, `scripts/smoke-nes-frame.sh`
and the dispatch-only audits in `test-linux-packages.yml`. That workflow's
manual `install` job runs this repository's `qualify_linux_packages.py` and
`smoke_package.sh`, fetched at the same ref as the release, so there is one
copy of each. It does not call `binary-release.yml`, because it builds the
packages itself on a native runner when no release run is named.

## How it is piloted

1. Emu198x's `release.yml` calls this workflow at `@feat/binary-release` with
   `workflows-ref: feat/binary-release`.
2. Dispatch Emu198x's `Release` workflow on its release branch. A dispatch
   run builds and qualifies but does not publish. Compare its asset names with
   the last suite release's, and check that every archive's receipt verifies.
3. Confirm in that run that the receipts record `build-local-artifacts` as the
   producer job (`source_lock.py` checks the name from `GITHUB_JOB`, which this
   plan could not confirm from documentation inside a reusable workflow).
   Also note the job names: a called job shows as `release / plan`, and
   Emu198x's `Protect main` ruleset requires a check named `plan`. The ruleset
   must change to the new name when the caller merges, or pull requests will
   wait for a check that never reports.
4. Merge this repository to `main`, which tags and moves `v1`. Then change
   Emu198x's caller to `@v1` and drop `workflows-ref`, and merge that. The
   first real tag release is the final proof.
