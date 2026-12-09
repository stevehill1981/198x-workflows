#!/usr/bin/env python3
"""Decide the version a commit on main releases, from the commits since the
last version tag.

    next_version.py --commit SHA

Prints the tag to create, such as `v1.18.0`, or nothing when the commits
since the newest `vX.Y.Z` tag release nothing or `SHA` is not ahead of it.
The rule is the one the tags here have always followed:

    feat                           a new minor version
    fix, perf, revert, refactor    a new patch version
    anything else                  no release (docs, ci, test, chore, build)

A refactor releases here, unlike in a crate. The workflows and scripts are
what callers run, so a refactor of them changes every caller the moment it
ships; it should ship when it has just been piloted, not unannounced with
whatever is released next.

A breaking change (`feat!:`, or a `BREAKING CHANGE:` footer) is refused with
an error. AGENTS.md makes that a new major version with its own moving tag,
which callers adopt one at a time, so a person starts it.

Run from the repository's root, in a checkout that has every tag.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

_VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
_SUBJECT = re.compile(r"^(?P<type>[a-z]+)(\([^)]*\))?(?P<breaking>!)?:")
_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.MULTILINE)
MINOR = {"feat"}
PATCH = {"fix", "perf", "revert", "refactor"}


class Breaking(Exception):
    """A commit that needs a new major version."""


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def newest(tags: list[str]) -> tuple[int, int, int] | None:
    """The highest `vX.Y.Z` among `tags`; moving tags such as `v1` are not
    versions."""
    versions = [
        tuple(int(part) for part in match.groups())
        for tag in tags
        if (match := _VERSION.match(tag))
    ]
    return max(versions, default=None)


def bump(messages: list[str]) -> str | None:
    """`minor`, `patch` or nothing, for commit messages given whole."""
    found = None
    for message in messages:
        subject = message.split("\n", 1)[0]
        match = _SUBJECT.match(subject)
        if (match and match.group("breaking")) or _FOOTER.search(message):
            raise Breaking(subject)
        kind = match.group("type") if match else None
        if kind in MINOR:
            found = "minor"
        elif kind in PATCH and found is None:
            found = "patch"
    return found


def following(version: tuple[int, int, int], kind: str) -> str:
    major, minor, patch = version
    if kind == "minor":
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def next_version(commit: str) -> str | None:
    version = newest(git("tag", "--list", "v*").split())
    if version is None:
        return None
    tag = "v{}.{}.{}".format(*version)
    log = git("log", "--format=%B%x00", f"{tag}..{commit}")
    messages = [message.strip() for message in log.split("\0") if message.strip()]
    kind = bump(messages)
    return following(version, kind) if kind else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    try:
        version = next_version(args.commit)
    except Breaking as error:
        print(
            f"::error::`{error}` is a breaking change, which is a new major "
            "version: tag it and create its moving tag by hand (AGENTS.md)",
            file=sys.stderr,
        )
        return 1
    if version:
        print(version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
