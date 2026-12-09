#!/usr/bin/env python3
"""Refresh the files on an open release pull request's branch.

release-plz opens or regenerates the release branch on every push to main.
This runs straight after, in the same checkout, and commits to that branch
whatever the release still needs:

    --fragments   write each new changelog entry from its changelog.d/
                  fragments, replacing release-plz's draft
                  (changelog_fragments.py)
    --credit      end each new entry by thanking the outside authors of its
                  pull requests (changelog_credit.py); never fails
    --command     a shell command for files that embed the version, such as
                  generated documentation or a second lockfile

They run in that order and land in one commit, pushed to the branch. With
nothing to change, nothing is committed. An empty --branch means no release
pull request is open, which is not an error.

    release_branch.py --branch release-plz-2026-12-09 --base origin/main \\
        --credit --repo owner/repo

Run from the repository's root, with the branch on `origin` and, for
--credit, GH_TOKEN or GITHUB_TOKEN set. A failed fragment check or command
exits non-zero before anything is committed.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import changelog_credit
import changelog_fragments

# The shared scripts are fetched into the checkout; they are not the release's.
FETCHED = ".198x-workflows/"
MESSAGE = "chore(release): refresh files the release changes"
FRAGMENTS_MESSAGE = "docs(changelog): write the release notes from their fragments"
CREDIT_MESSAGE = "docs(changelog): thank the release's outside contributors"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def message_for(fragments: bool, command: str, message: str) -> str:
    """The commit's subject: the caller's when it gave a command, otherwise
    one that says which changelog step ran."""
    if command:
        return message
    return FRAGMENTS_MESSAGE if fragments else CREDIT_MESSAGE


def exclude_fetched() -> None:
    exclude = Path(git("rev-parse", "--git-path", "info/exclude").strip())
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    if FETCHED not in lines.splitlines():
        exclude.write_text(lines + FETCHED + "\n", encoding="utf-8")


def refresh(
    branch: str,
    base: str,
    *,
    fragments: bool = False,
    credit: changelog_credit.Lookup | None = None,
    pulls_url: str = "",
    command: str = "",
    message: str = MESSAGE,
) -> int:
    """Returns the exit status. `credit` is the lookup to thank authors
    with, or nothing to skip the step."""
    if not branch:
        print("No open release PR; nothing to refresh.")
        return 0
    git("fetch", "origin", branch)
    git("checkout", "-B", branch, f"origin/{branch}")
    exclude_fetched()

    if fragments:
        problems = changelog_fragments.assemble(base)
        for problem in problems:
            print(f"::error::{problem}", file=sys.stderr)
        if problems:
            return 1
    if credit is not None:
        try:
            changelog_credit.credit(base, pulls_url, credit)
        except changelog_credit.FAILURES as error:
            print(f"::warning::could not thank this release's contributors: {error}")
    if command:
        ran = subprocess.run(["bash", "-euo", "pipefail", "-c", command])
        if ran.returncode != 0:
            print(f"::error::the release branch command failed ({ran.returncode})")
            return ran.returncode

    if not git("status", "--porcelain").strip():
        print(f"Files on {branch} are already current.")
        return 0
    git("add", "-A")
    git(
        "-c", f"user.name={BOT_NAME}",
        "-c", f"user.email={BOT_EMAIL}",
        "commit", "-q", "-m", message_for(fragments, command, message),
    )  # fmt: skip
    git("push", "origin", f"HEAD:{branch}")
    print(f"Refreshed files on {branch}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--branch", required=True, help="empty when none is open")
    parser.add_argument("--base", required=True)
    parser.add_argument("--fragments", action="store_true")
    parser.add_argument("--credit", action="store_true")
    parser.add_argument("--repo", default="", help="owner/name, for --credit")
    parser.add_argument("--server-url", default="https://github.com")
    parser.add_argument("--api-url", default="https://api.github.com")
    parser.add_argument("--command", default="")
    parser.add_argument("--message", default=MESSAGE)
    args = parser.parse_args(argv)

    lookup = None
    if args.credit:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token and args.repo:
            lookup = changelog_credit.github_lookup(args.repo, token, args.api_url)
        else:
            print("::warning::--credit needs --repo and a token, so no one is thanked")
    return refresh(
        args.branch,
        args.base,
        fragments=args.fragments,
        credit=lookup,
        pulls_url=f"{args.server_url}/{args.repo}/pull",
        command=args.command,
        message=args.message or MESSAGE,
    )


if __name__ == "__main__":
    sys.exit(main())
