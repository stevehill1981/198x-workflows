#!/usr/bin/env python3
"""Write a release's changelog entry from fragments its pull requests added.

A fragment is a Markdown file in a `changelog.d/` folder beside the
CHANGELOG.md it feeds, named `<slug>.<section>.md`. A section's fragment is
one or more bullets; a `summary` fragment is one or more paragraphs, which
open the entry above its sections. The umbrella's
decision *how a published crate lands work and describes a release* (private) says why the changelog is written
this way, and docs/plans/2026-12-02-changelog-fragments.md how.

    pull-request --base SHA   check the fragments a pull request adds, and
                              that it adds one if any commit releases
    assemble --base REF       on a release branch: rewrite each new entry
                              from its fragments, and delete them
    release-check --base SHA  fail a release PR whose new entry had no
                              fragments to assemble

Run from the repository's root. Every command prints what it found and exits
non-zero on a problem.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

FOLDER = "changelog.d"
# Sections in the order an entry lists them. `summary` has no heading.
SECTIONS = {
    "summary": None,
    "added": "Added",
    "changed": "Changed",
    "deprecated": "Deprecated",
    "removed": "Removed",
    "fixed": "Fixed",
    "security": "Security",
    "performance": "Performance",
}
# Kept in a fragment folder but never assembled.
NOT_FRAGMENTS = {"README.md"}
# Subjects that make release-plz release, as the family's release_commits
# say: feat, fix, perf and revert, except release machinery scoped to ci or
# release.
_RELEASING = re.compile(r"^(feat|fix|perf|revert)(\((?P<scope>[^)]*)\))?!?:")
# A released version's heading, `## [0.2.0](...)`. release-plz keeps a
# `## [Unreleased]` heading above them, as Keep a Changelog does, and that is
# never the new entry.
_ENTRY = re.compile(r"^## \[\d")
_NAME = re.compile(r"^(?P<slug>[A-Za-z0-9][A-Za-z0-9_-]*)\.(?P<section>[a-z]+)\.md$")


def counted(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def is_fragment(path: Path) -> bool:
    return (
        path.parent.name == FOLDER
        and path.suffix == ".md"
        and path.name not in NOT_FRAGMENTS
    )


def section_of(path: Path) -> str | None:
    match = _NAME.match(path.name)
    if match and match.group("section") in SECTIONS:
        return match.group("section")
    return None


def problems(path: Path, text: str) -> list[str]:
    """What is wrong with a fragment, or nothing."""
    section = section_of(path)
    if section is None:
        return [
            f"{path}: name it <slug>.<section>.md, with the section one of "
            + ", ".join(SECTIONS)
        ]
    found = []
    if not (path.parent.parent / "CHANGELOG.md").is_file():
        found.append(
            f"{path}: there is no CHANGELOG.md beside {FOLDER}/ for it to feed"
        )
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return [*found, f"{path}: it is empty"]
    if any(line.startswith("#") for line in lines):
        found.append(f"{path}: headings belong to the entry, not a fragment")
    if section == "summary":
        if lines[0].startswith("- "):
            found.append(f"{path}: a summary is paragraphs, not bullets")
    elif not lines[0].startswith("- "):
        found.append(f"{path}: a {section} fragment is one or more `- ` bullets")
    return found


def releasing(subject: str) -> bool:
    match = _RELEASING.match(subject)
    return bool(match) and match.group("scope") not in ("ci", "release")


def pull_request(base: str) -> list[str]:
    """Checks the fragments added since `base`, and that there is one if any
    commit since `base` releases."""
    added = [
        Path(name)
        for name in git(
            "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD"
        ).splitlines()
        if is_fragment(Path(name))
    ]
    found = [
        p for path in added for p in problems(path, path.read_text(encoding="utf-8"))
    ]
    subjects = git("log", "--format=%s", f"{base}..HEAD").splitlines()
    releases = [subject for subject in subjects if releasing(subject)]
    for path in added:
        print(f"fragment {path}")
    if releases and not added:
        found.append(
            "these commits release, so the pull request needs a fragment in a "
            f"{FOLDER}/ folder beside the CHANGELOG.md it feeds (or the "
            "no-changelog label):\n  " + "\n  ".join(releases)
        )
    return found


def added_order(folder: Path) -> list[str]:
    """The folder's files in the order commits added them, oldest first."""
    names = git(
        "log",
        "--diff-filter=A",
        "--reverse",
        "--name-only",
        "--format=",
        "--",
        str(folder),
    ).splitlines()
    order: list[str] = []
    for name in names:
        if name and name not in order:
            order.append(name)
    return order


def entry(fragments: list[Path]) -> str:
    """The body of an entry made from `fragments`, already in order."""
    by_section: dict[str, list[str]] = {section: [] for section in SECTIONS}
    for path in fragments:
        section = section_of(path) or "changed"
        by_section[section].append(path.read_text(encoding="utf-8").strip())
    parts = list(by_section["summary"])
    for section, title in SECTIONS.items():
        if title and by_section[section]:
            parts.append(f"### {title}\n\n" + "\n".join(by_section[section]))
    return "\n\n".join(parts)


def rewrite_newest(changelog: str, body: str) -> str:
    """Replaces the body of the first versioned entry with `body`."""
    lines = changelog.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if _ENTRY.match(line))
    end = next(
        (i for i in range(start + 1, len(lines)) if _ENTRY.match(lines[i])), len(lines)
    )
    following = "\n" if end < len(lines) else ""
    new = lines[start].rstrip("\n") + "\n\n" + body.rstrip("\n") + "\n" + following
    return "".join(lines[:start]) + new + "".join(lines[end:])


def newest_heading(text: str) -> str | None:
    return next((line for line in text.splitlines() if _ENTRY.match(line)), None)


def base_text(base: str, path: Path) -> str:
    try:
        return git("show", f"{base}:{path.as_posix()}")
    except subprocess.CalledProcessError:
        return ""


def fragment_folders() -> list[Path]:
    tracked = git("ls-files", f"*{FOLDER}/*").splitlines()
    return sorted({Path(name).parent for name in tracked if is_fragment(Path(name))})


def assemble(base: str) -> list[str]:
    """Rewrites each changelog whose newest entry is new since `base` from
    its fragments, and deletes them."""
    found = []
    for folder in fragment_folders():
        changelog = folder.parent / "CHANGELOG.md"
        fragments = [p for p in folder.iterdir() if is_fragment(p)]
        if not fragments or not changelog.is_file():
            continue
        text = changelog.read_text(encoding="utf-8")
        heading = newest_heading(text)
        if heading is None or heading in base_text(base, changelog).splitlines():
            print(
                f"{changelog}: no new entry, so {counted(len(fragments), 'fragment')} wait"
            )
            continue
        bad = [
            p
            for path in fragments
            for p in problems(path, path.read_text(encoding="utf-8"))
        ]
        if bad:
            found.extend(bad)
            continue
        order = added_order(folder)
        rank = {name: i for i, name in enumerate(order)}
        fragments.sort(key=lambda p: (rank.get(p.as_posix(), len(order)), p.name))
        changelog.write_text(rewrite_newest(text, entry(fragments)), encoding="utf-8")
        for path in fragments:
            path.unlink()
        print(
            f"{changelog}: {heading.strip()} written from {counted(len(fragments), 'fragment')}"
        )
    return found


def release_check(base: str) -> list[str]:
    """Fails each changelog that gains an entry in this release PR without
    the PR deleting fragments beside it."""
    changed = git("diff", "--name-status", f"{base}...HEAD").splitlines()
    deleted = {Path(line.split("\t")[1]) for line in changed if line.startswith("D\t")}
    found = []
    for line in changed:
        status, name = line.split("\t")[0], line.split("\t")[-1]
        path = Path(name)
        if path.name != "CHANGELOG.md" or status.startswith("D"):
            continue
        diff = git("diff", "--unified=0", f"{base}...HEAD", "--", name)
        if not any(added.startswith("+## [") for added in diff.splitlines()):
            continue
        folder = path.parent / FOLDER
        used = [p for p in deleted if p.parent == folder and is_fragment(p)]
        if used:
            print(f"{path}: written from {counted(len(used), 'fragment')}")
        else:
            found.append(
                f"{path}: its new entry was not written from fragments in {folder}/, "
                "so it is release-plz's draft. Add a fragment on main, or write the "
                "entry here and label the pull request changelog-by-hand."
            )
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("pull-request", "assemble", "release-check"):
        commands.add_parser(name).add_argument("--base", required=True)
    args = parser.parse_args(argv)
    run = {
        "pull-request": pull_request,
        "assemble": assemble,
        "release-check": release_check,
    }
    found = run[args.command](args.base)
    for problem in found:
        print(f"::error::{problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
