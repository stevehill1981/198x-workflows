#!/usr/bin/env python3
"""Thank a release's outside contributors in its changelog entry.

On a release branch, each CHANGELOG.md whose newest entry is new since
`--base` gains a `### Thanks` section naming whoever opened the pull
requests behind it, when they are not one of the repository's own people:

    ### Thanks

    - @someone for [#4](https://github.com/owner/repo/pull/4)

Whose work a release holds is asked of GitHub, commit by commit, because a
commit's own author line need not match an account. An author is outside
when GitHub says the pull request's author is not the repository's owner, a
member of its organisation or a collaborator. Bots are never thanked.

The commits behind an entry are those on `--base` that touch the
changelog's folder and are newer than the last commit there to change the
changelog, which is the previous release. A changelog at the repository's
root covers every commit.

    changelog_credit.py --base origin/main --repo owner/repo

Run from the repository's root, with GH_TOKEN or GITHUB_TOKEN set. It never
fails a release: a problem is printed as a warning, the changelog is left as
it was, and the exit status is 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

USER_AGENT = "198x-workflows-changelog-credit"
HEADING = "### Thanks"
# What GitHub calls a pull request author who belongs to the repository.
INSIDE = {"OWNER", "MEMBER", "COLLABORATOR"}
# More commits than this in one release are not looked up, so a first
# release of a long history cannot spend the token's hourly allowance.
MOST_COMMITS = 200
# A released version's heading, `## [0.2.0](...)`; never `## [Unreleased]`.
_ENTRY = re.compile(r"^## \[\d")

# Maps a commit's SHA to the pull requests GitHub associates with it.
Lookup = Callable[[str], list[dict]]
# What can go wrong asking git or GitHub, none of it worth failing a release.
FAILURES = (
    subprocess.CalledProcessError,
    urllib.error.URLError,
    TimeoutError,
    ValueError,
    OSError,
)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def github_lookup(repo: str, token: str, api_url: str) -> Lookup:
    def lookup(sha: str) -> list[dict]:
        request = urllib.request.Request(
            f"{api_url}/repos/{repo}/commits/{sha}/pulls",
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)

    return lookup


def newest_heading(text: str) -> str | None:
    return next((line for line in text.splitlines() if _ENTRY.match(line)), None)


def base_text(base: str, path: Path) -> str:
    try:
        return git("show", f"{base}:{path.as_posix()}")
    except subprocess.CalledProcessError:
        return ""


def released_commits(base: str, changelog: Path) -> list[str]:
    """The commits on `base` behind the changelog's new entry, oldest first."""
    previous = git(
        "log", "-1", "--format=%H", base, "--", changelog.as_posix()
    ).strip()
    span = f"{previous}..{base}" if previous else base
    folder = changelog.parent.as_posix()
    return git("log", "--reverse", "--format=%H", span, "--", folder).split()


def outside_pulls(commits: list[str], lookup: Lookup) -> dict[str, list[int]]:
    """Each outside author's merged pull requests among `commits`, authors in
    the order their first commit landed."""
    thanked: dict[str, list[int]] = {}
    for sha in commits:
        for pull in lookup(sha):
            user = pull.get("user") or {}
            login = user.get("login")
            if (
                not login
                or not pull.get("merged_at")
                or user.get("type") != "User"
                or pull.get("author_association") in INSIDE
            ):
                continue
            numbers = thanked.setdefault(login, [])
            if pull["number"] not in numbers:
                numbers.append(pull["number"])
    return thanked


def listed(items: list[str]) -> str:
    if len(items) < 3:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def thanks(thanked: dict[str, list[int]], pulls_url: str) -> str:
    """The section's text, or nothing when there is no one to thank."""
    if not thanked:
        return ""
    lines = [
        f"- @{login} for "
        + listed([f"[#{n}]({pulls_url}/{n})" for n in sorted(numbers)])
        for login, numbers in thanked.items()
    ]
    return HEADING + "\n\n" + "\n".join(lines)


def with_thanks(changelog: str, section: str) -> str:
    """The changelog with its newest entry ending in `section`, replacing
    any thanks already there. An empty `section` only removes them."""
    lines = changelog.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if _ENTRY.match(line))
    end = next(
        (i for i in range(start + 1, len(lines)) if _ENTRY.match(lines[i])), len(lines)
    )
    body = lines[start + 1 : end]
    for i, line in enumerate(body):
        if line.strip() == HEADING:
            stop = next(
                (j for j in range(i + 1, len(body)) if body[j].startswith("#")),
                len(body),
            )
            body = body[:i] + body[stop:]
            break
    text = "".join(body).strip("\n")
    if section:
        text = f"{text}\n\n{section}" if text else section
    following = "\n" if end < len(lines) else ""
    entry = lines[start].rstrip("\n") + "\n" + (f"\n{text}\n" if text else "")
    return "".join(lines[:start]) + entry + following + "".join(lines[end:])


def credit(base: str, pulls_url: str, lookup: Lookup) -> None:
    """Rewrites each changelog whose newest entry is new since `base`."""
    for name in git("ls-files", "CHANGELOG.md", "*/CHANGELOG.md").splitlines():
        changelog = Path(name)
        text = changelog.read_text(encoding="utf-8")
        heading = newest_heading(text)
        if heading is None or heading in base_text(base, changelog).splitlines():
            continue
        commits = released_commits(base, changelog)
        if len(commits) > MOST_COMMITS:
            print(
                f"::warning::{changelog}: {len(commits)} commits in this release, "
                f"more than the {MOST_COMMITS} this looks up; thank its outside "
                "contributors by hand"
            )
            continue
        thanked = outside_pulls(commits, lookup)
        new = with_thanks(text, thanks(thanked, pulls_url))
        if new != text:
            changelog.write_text(new, encoding="utf-8")
        people = ", ".join(f"@{login}" for login in thanked) or "no one outside"
        print(f"{changelog}: {heading.strip()} thanks {people}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--server-url", default="https://github.com")
    parser.add_argument("--api-url", default="https://api.github.com")
    args = parser.parse_args(argv)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("::warning::no GH_TOKEN or GITHUB_TOKEN, so no one is thanked")
        return 0
    try:
        credit(
            args.base,
            f"{args.server_url}/{args.repo}/pull",
            github_lookup(args.repo, token, args.api_url),
        )
    except FAILURES as error:
        # Later changelogs are left alone; one already written stays written.
        print(f"::warning::could not thank this release's contributors: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
