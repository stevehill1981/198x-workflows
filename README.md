# 198x-workflows

The GitHub Actions workflows every 198x family repo shares. A repo calls them instead of carrying its own copy, so a fix lands everywhere at once and the copies can't drift apart.

```yaml
jobs:
  pr-title:
    uses: stevehill1981/198x-workflows/.github/workflows/pr-title.yml@v1
```

## Workflows

| Workflow | What it checks or does |
|---|---|
| [`rust-ci.yml`](.github/workflows/rust-ci.yml) | The universal Rust CI core: format, Clippy, coverage with a floor (also the Linux test run), a macOS cross-check compiled on Linux for every pull request, and a build and test on macOS (Intel) and Windows that runs after each merge to the default branch, with Windows also on release-plz release pull requests (both on every pull request with `platform-build: true`). An optional job, on when `fixture-checks` is set, rebuilds committed binaries from their source with a pinned asm198x and fails on drift. Project jobs stay in the calling `ci.yml`. |
| [`rust-fuzz.yml`](.github/workflows/rust-fuzz.yml) | Fuzzes a repo's cargo-fuzz targets on the pinned stable toolchain. Pull requests build every target and replay its committed seeds and regressions once; a daily or manual run fuzzes each target for a set time across parallel shards, keeps the grown corpus in the Actions cache, attaches any crashing input, and opens or comments on a "Fuzzing found crashes" issue. Scheduled runs also re-enable the calling workflow so a quiet repository's schedule isn't switched off. |
| [`pages-astro.yml`](.github/workflows/pages-astro.yml) | Builds an Astro site and deploys it to GitHub Pages; pull requests build and run the checks without deploying. Inputs for checks before the build and browser checks after it. |
| [`pr-title.yml`](.github/workflows/pr-title.yml) | Fails a pull request whose title or any commit subject is not a conventional commit. release-plz needs them to bump versions and write changelogs, and rebase merging puts every commit on main. |
| [`changelog-fragment.yml`](.github/workflows/changelog-fragment.yml) | Fails a pull request whose commits release but which adds no `changelog.d/` fragment, or which adds one in the wrong form. The `no-changelog` label skips the requirement. See [the fragments plan](docs/plans/2026-12-02-changelog-fragments.md). |
| [`release-pr.yml`](.github/workflows/release-pr.yml) | Fails a release pull request that sets a manifest version without adding a matching `## [x.y.z]` changelog heading. With `changelog-fragments`, also fails one whose new entry was not written from fragments, unless labelled `changelog-by-hand`. Other pull requests skip it. |
| [`release-plz.yml`](.github/workflows/release-plz.yml) | Tags merged releases, then opens or updates the next release PR. Inputs cover a pre-tag check, Discord announcements, files to refresh on the release branch, and writing each new changelog entry from its fragments. A library built on a workspace crate with a breaking release gets a breaking version too, unless `raise-dependents` is off. Each new entry also thanks the outside authors of its pull requests, unless `credit-contributors` is off. Emu198x keeps its own cut-from-commits release. |
| [`release-failure.yml`](.github/workflows/release-failure.yml) | Opens an issue when a release run fails in the calling repository, with a link to the failed attempt: one per run, or one for the whole repository that each failure updates. |
| [`release-watch.yml`](.github/workflows/release-watch.yml) | Runs here every hour, not from callers. Keeps one issue in this repository listing the family repositories whose newest release run failed, and closes it when none is. Covers the many small packages that have no `release-failure.yml` listener of their own. |
| [`capacity-retry.yml`](.github/workflows/capacity-retry.yml) | Re-runs a run that failed only because GitHub found no runner for a job, as happens when macOS arm64 runners are short, up to a limit. Finished jobs are kept. |
| [`release-on-merge.yml`](.github/workflows/release-on-merge.yml) | Releases a repository whose users pin a moving major tag, such as a GitHub Action: once CI passes on `main` it tags the next `vX.Y.Z` from the commit subjects and moves `v1` to it. Called from a `workflow_run` workflow; the header shows the caller. |
| [`workflow-lint.yml`](.github/workflows/workflow-lint.yml) | Runs actionlint, with pinned shellcheck, on a repository's workflows, honouring its `.github/actionlint.yaml`. `rust-ci.yml` and `pages-astro.yml` include it; other repositories call it directly. |
| [`rust-toolchain.yml`](.github/workflows/rust-toolchain.yml) | Keeps `rust-toolchain.toml` on the latest stable Rust: when stable moves on, opens a `chore: build with Rust <version>` PR so CI checks the new compiler first. Callers run it weekly. |
| [`codeql.yml`](.github/workflows/codeql.yml) | CodeQL code scanning, one job per language from a `languages` input. Callers run it on pushes to `main`, weekly and by hand. |
| [`discord-release.yml`](.github/workflows/discord-release.yml) | Announces a cargo-dist GitHub Release in Discord, called from a repo's `notify-discord.yml` post-announce job. Full notes go to the project channel, and a one-line digest linking to them to the family channel. |

More arrive as the family migrates. The order is set in the 198x family's plan *Faster CI without losing what it proves* (private), part C.

## Scripts

`scripts/discord_announce.py` does the posting for both Discord workflows, and `scripts/rust_toolchain.py` decides when a Rust pin needs bumping. `scripts/changelog_fragments.py` checks and assembles changelog fragments, and `scripts/changelog_credit.py` adds a release's thanks. `scripts/raise_dependents.py` gives crates built on a breaking release a breaking version. `scripts/release_branch.py` runs those and a caller's own command on a release branch and commits the result. `scripts/apt_install.sh` installs a job's Linux packages within bounded time, for every workflow that takes `linux-packages`. `scripts/release_failure.py` keeps a repository's one release failure issue. `scripts/release_watch.py` finds the family's failing releases for `release-watch.yml`. `scripts/next_version.py` decides the version a merge to `main` releases, for this repository's own `release.yml`. Their tests run with `python3 -m unittest discover scripts`.

## Release failure issues

Add a listener to the repository's default branch. Use the names from the
release workflows' `name` fields.

```yaml
name: Release failure issues
on:
  workflow_run:
    workflows: [Release, Release-plz]
    types: [completed]
permissions: {}
jobs:
  report:
    concurrency:
      group: report-release-failure-${{ github.event.workflow_run.id }}
      cancel-in-progress: false
    permissions:
      issues: write
    uses: stevehill1981/198x-workflows/.github/workflows/release-failure.yml@v1
```

The listener reports failed or timed-out runs from pushes, manual dispatches and
downstream release workflows in the caller's repository. Pull requests and
cancelled runs do not open issues. Reruns share the original run's issue.

To keep one issue for the whole repository instead, add:

```yaml
    with:
      one-issue: true
      retried: '["Release"]'
```

Each failure then replaces the issue's text, adds a comment, and reopens the issue
if it was closed. Name the workflows `capacity-retry.yml` watches in `retried`, and
a run that only lacked a runner is reported when its attempts run out, not before.
This needs a public repository, because the job reads the run with only
`issues: write`.

## Retrying runs GitHub found no runner for

When GitHub runs short of hosted runners, macOS arm64 most often, a job waits about 15 minutes and is cancelled with no runner and the annotation "The job was not acquired by Runner of type hosted even after multiple attempts". Add a listener to the repository's default branch, naming the workflows to watch:

```yaml
name: Retry runner shortages
on:
  workflow_run:
    workflows: [CI, Release]
    types: [completed]
permissions: {}
jobs:
  retry:
    concurrency:
      group: capacity-retry-${{ github.event.workflow_run.id }}
      cancel-in-progress: false
    permissions:
      actions: write
      checks: read
      contents: read
    uses: stevehill1981/198x-workflows/.github/workflows/capacity-retry.yml@v1
```

It re-runs a run only when a job in its latest attempt was never given a runner, the run has had fewer than `max-attempts` attempts (5 by default), and the run is for the newest commit on its branch. It re-runs only the failed and cancelled jobs, so finished builds are kept. Name a workflow in `full-rerun` (`'["Release"]'`, say) to re-run every job instead, for a release whose later jobs compare build attempts; `binary-release.yml` doesn't. Name one in `after-new-commits` to re-run it even when its branch has newer commits, for a workflow that checks something already published. A real failure in the same run is re-run with them and fails again. To see what it would do with a past run, without re-running anything:

```sh
python3 scripts/capacity_retry.py --repo OWNER/NAME --run-id ID --attempt N
```

## Versions

This repository's own CI (`ci.yml`) runs the script tests, lints every workflow here with `workflow-lint.yml`, and checks PR titles. `main` accepts only pull requests that pass it. Move `v1` only to a commit whose CI passed on `main`, because moving it changes every family repository at once.

Releases are tagged `vX.Y.Z`. The `v1` tag moves to the newest release that callers can take without changes, and callers pin `@v1`. A change that needs callers to change, such as a renamed or removed input, is `v2`.

Keep per-repo behaviour as inputs here, or as a separate local workflow in that repo. Don't copy a shared workflow into a repo: the 198x family's decision *198x standard project skeleton* (private) records why.

## Licence

GPL-2.0-or-later, like the rest of the family's code.
