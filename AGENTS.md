# 198x-workflows

Reusable GitHub Actions workflows (`on: workflow_call`) shared by every 198x family repo. The binding rule is the 198x family's decision *198x standard project skeleton* (private; not part of this repository). The migration plan is the 198x family's plan *Faster CI without losing what it proves*, dated 2026-10-19, part C (private; not part of this repository).

- Every job has `timeout-minutes`. Every action is pinned to a major version.
- Concurrency belongs to the calling workflow, not here.
- Per-repo behaviour is an input with a default that keeps existing callers unchanged.
- Changing what an input means, or removing one, is a new major version (`v2`), not a change to `v1`.
- Merging to `main` releases. Once CI passes there, `release.yml` tags the next `vX.Y.Z` and moves `v1` to it: `feat` is a minor version, `fix`, `perf`, `revert` and `refactor` a patch, and other types release nothing. A refactor releases because the workflows are what callers run. The `v1` tag is the one moving ref; never move a `vX.Y.Z` tag. `release-on-merge.yml` offers the same steps to other repositories; `release.yml` does not call it, so a change there cannot stop this repository releasing. Keep the two in step.
- A breaking change fails the release on purpose. Tag its new major version and create its moving tag by hand.
- Test a change on a pilot repo by pointing its caller at the branch (`@my-branch`) before merging, because merging is what ships it.
