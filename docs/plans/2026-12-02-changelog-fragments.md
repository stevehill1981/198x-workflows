# Plan: changelog fragments

**Status:** Agreed 2026-12-02 with Steve: fragments, family-wide, Asm198x
first.
**Amends:** rule 3 of the umbrella's
[`decisions/releasing-published-crates.md`](https://github.com/stevehill1981/198x/blob/main/decisions/releasing-published-crates.md)
and Asm198x's
[`decisions/changelog-is-authored.md`](https://github.com/asm198x/asm198x/blob/main/decisions/changelog-is-authored.md).

## Why

The changelog is authored, and that stays. What changes is when. Today
release-plz drafts each entry from commit subjects, and someone rewrites it
on the release branch just before merging, because release-plz regenerates
the branch on every push to `main`. That pass comes late, away from the
work, and has to rebuild each change's context from merged pull requests.

A fragment moves the writing into the pull request that makes the change:
written while the change is fresh, by whoever knows it, and reviewed with
the code. The release PR then needs no hand edit.

## The shape

- **A fragment** is a Markdown file in a `changelog.d/` folder beside the
  `CHANGELOG.md` it feeds: `crates/asm198x/changelog.d/` for Asm198x,
  `changelog.d/` at the root of a one-crate repository. A change outside the
  package, such as Asm198x's book, still writes its fragment there, which
  ends the old blind spot where release-plz could not see it.
- **Its name** is `<slug>.<section>.md`. The section is one of `summary`,
  `added`, `changed`, `deprecated`, `removed`, `fixed`, `security` or
  `performance`. The slug is free; the pull request's number or branch
  makes it unique.
- **Its text** is one or more bullets (`- `) for a section, or one or more
  paragraphs for `summary`, which open the entry above its sections.
- **Assembly** happens on the release branch, after release-plz has opened
  or updated the release PR. For each `changelog.d/` with fragments whose
  `CHANGELOG.md` gains a new `## [x.y.z]` entry on that branch, the entry's
  body is replaced by the summaries, then each section in the order above,
  each fragment in the order it was added to `main`. The fragments are
  deleted in the same commit, so merging the release removes them from
  `main`. Each run rebuilds from what is on `main`, so release-plz
  regenerating the branch costs nothing.
- **A pull request** whose commits include a releasing subject (`feat`,
  `fix`, `perf` or `revert`, not scoped to `ci` or `release`) must add a
  fragment, unless it carries the `no-changelog` label. Every fragment it
  adds is checked for name, section and form.
- **A release PR** fails if a package it releases had no fragments to
  assemble: the entry would be release-plz's draft. Writing the entry by
  hand on the release branch and labelling the PR `changelog-by-hand`
  remains the way out.

## Where it lives

Everything that runs is in this repository, opt-in, so the hundred-odd
callers of `release-plz.yml@v1` see no change until they switch it on:

- `scripts/changelog_fragments.py`: `check` (fragments a pull request
  adds), `require` (a releasing pull request adds one), `assemble` (the
  release branch) and `release-check` (a release PR consumed them), with
  tests in `scripts/test_changelog_fragments.py`.
- `.github/workflows/changelog-fragment.yml`: new reusable workflow, the
  pull-request check.
- `release-plz.yml`: input `changelog-fragments` (default `false`), which
  runs `assemble` before `release-branch-command` and commits both.
- `release-pr.yml`: input `changelog-fragments` (default `false`), which
  adds `release-check`.

## Steps

1. **This repository.** The script, its tests, the two inputs and the new
   workflow. Verified by the script tests, including a release branch built
   in a temporary repository, and by pointing Asm198x's callers at the
   branch before tagging. Released as `v1.15.0`, then `v1` moves.
2. **The umbrella decision.** Rule 3 says the changelog is authored in
   fragments, and points here. Asm198x's `changelog-is-authored.md` says the
   same, with its fuller history kept.
3. **Asm198x.** `crates/asm198x/changelog.d/README.md` says how to write
   one; the callers switch both inputs on and add the fragment check; its
   `AGENTS.md` and `branch-and-merge-workflow.md` say a releasing pull
   request carries a fragment. Verified on its next release PR: the entry is
   assembled and the release merges without a hand edit.
4. **Lang198x** (`z80-asm`, `ca65`, `syntax`), then the other repositories
   that publish, each switching on in its own pull request. Emu198x's chip
   crates follow as they next release; a repository that has not switched on
   keeps today's hand edit.

## Drift triggers

- **"Write the fragment after merging"** — then it is the late pass again.
  The check is on the pull request so the text is reviewed with the code.
- **"Let the bot write the fragment from the commit"** — a commit subject
  speaks to a developer and a release note to someone deciding whether to
  upgrade; the decision keeps them apart.
