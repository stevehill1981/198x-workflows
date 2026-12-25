#!/usr/bin/env python3
"""Keep one issue here listing the family's repositories whose last release failed.

    release_watch.py --repo OWNER/NAME [--dry-run]

Most family repositories are small packages that release through
release-plz.yml. A listener in each would need well over a hundred pull requests,
so release-watch.yml runs this every hour instead. It reads the newest finished
release run of every public, unarchived repository in ORGS, and of this one.

The issue in --repo lists every repository whose newest run failed. A run not
listed before adds a comment and reopens the issue if it was closed. When
nothing is failing any more, the issue is closed.

A repository with its own release-failure.yml listener reports for itself and is
left out.

If a repository can't be read, this stops without touching the issue.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ORGS = (
    "asm198x", "build198x", "cat198x", "code198x", "debug198x", "emu198x", "format198x",
    "isa198x", "lang198x", "machine198x", "play198x", "studio198x", "trace198x",
)
WORKFLOW = "release-plz.yml"
# This repository releases through its own workflow.
OWN = ("stevehill1981/198x-workflows", "main", "release.yml")

MARKER = "<!-- release-watch -->"
TITLE = "Releases are failing in the family's repositories"
FAILED = ("failure", "timed_out", "startup_failure")
TRIES = 3


def newest_failure(runs: list[dict]) -> dict | None:
    """The newest finished run, if it failed. `runs` is newest first."""
    for run in runs:
        if run.get("event") == "pull_request" or run.get("status") != "completed":
            continue
        if run.get("conclusion") in ("cancelled", "skipped"):
            continue
        return run if run.get("conclusion") in FAILED else None
    return None


def line(repo: str, run: dict) -> str:
    return f"- **{repo}**: [{run['name']} ended with {run['conclusion']}]({run['html_url']}) on {run['created_at'][:10]}"


def issue_body(failing: dict[str, dict]) -> str:
    lines = "\n".join(line(repo, run) for repo, run in sorted(failing.items()))
    return (
        f"The newest release run failed in:\n\n{lines}\n\n"
        "This list is checked every hour, and the issue closes when it is empty.\n\n"
        f"{MARKER}"
    )


def plan(failing: dict[str, dict], issue: dict | None) -> list[tuple[str, str]]:
    """The `gh issue` steps to take, as (command, text) pairs."""
    is_open = issue is not None and issue["state"] == "open"
    if not failing:
        return [("close", "Every release run is passing again.")] if is_open else []
    body = issue_body(failing)
    if issue is None:
        return [("create", body)]
    known = set(re.findall(r"/actions/runs/(\d+)", issue.get("body") or ""))
    new = {repo: run for repo, run in failing.items() if str(run["id"]) not in known}
    if not is_open and not new:
        return []  # Somebody closed it knowing about these.
    steps = [] if is_open else [("reopen", "")]
    if body != issue.get("body"):
        steps.append(("edit", body))
    if new:
        steps.append(("comment", "Newly failing:\n\n" + "\n".join(line(r, new[r]) for r in sorted(new))))
    return steps


def _gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, input=stdin).stdout


def _get(path: str, *args: str) -> str | None:
    """A GET's output, or None if there is nothing at `path`."""
    for attempt in range(1, TRIES + 1):
        try:
            return _gh("api", path, *args)
        except subprocess.CalledProcessError as error:
            if "HTTP 404" in error.stderr:
                return None
            if attempt == TRIES:
                raise RuntimeError(f"can't read {path}: {error.stderr.strip()}") from error
    raise AssertionError("unreachable")


def _list(path: str) -> list[dict]:
    out = _get(path, "--paginate", "--jq", ".[] | tojson")
    if out is None:
        raise RuntimeError(f"nothing at {path}")
    return [json.loads(row) for row in out.splitlines()]


def _check(target: tuple[str, str, str]) -> tuple[str, bool, dict | None]:
    """The repository, whether it has release runs, and its failure if any."""
    repo, branch, workflow = target
    out = _get(f"repos/{repo}/actions/workflows/{workflow}/runs?branch={branch}&per_page=10")
    runs = json.loads(out)["workflow_runs"] if out else []
    run = newest_failure(runs)
    if run and repo != OWN[0] and _get(f"repos/{repo}/contents/.github/workflows/release-failure.yml"):
        run = None  # It reports for itself.
    return repo, bool(runs), run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    with ThreadPoolExecutor(max_workers=8) as pool:
        repos = [r for found in pool.map(lambda o: _list(f"orgs/{o}/repos?type=public&per_page=100"), ORGS) for r in found]
        targets = [(r["full_name"], r["default_branch"], WORKFLOW) for r in repos if not r["archived"]]
        checked = list(pool.map(_check, [*targets, OWN]))
    releasing = sum(has_runs for _, has_runs, _ in checked)
    if releasing < 2:
        raise RuntimeError("found no release runs, so something is wrong with the check itself")
    failing = {repo: run for repo, _, run in checked if run}

    # Only this repository's own workflows can post as this account, so nobody
    # else can plant an issue for us to edit.
    issues = _list(f"repos/{args.repo}/issues?state=all&creator=github-actions%5Bbot%5D&per_page=100")
    ours = [i for i in issues if "pull_request" not in i and MARKER in (i.get("body") or "")]
    issue = max(ours, key=lambda i: (i["state"] == "open", i["number"]), default=None)

    print(f"{releasing} of {len(checked)} repositories have release runs; failing: {', '.join(sorted(failing)) or 'none'}")
    for command, text in plan(failing, issue):
        print(f"{'would ' if args.dry_run else ''}{command}")
        if args.dry_run:
            print(text)
        elif command == "create":
            _gh("issue", "create", "--repo", args.repo, "--title", TITLE, "--body-file", "-", stdin=text)
        elif command in ("reopen", "close"):
            extra = ["--comment", text] if text else []
            _gh("issue", command, str(issue["number"]), "--repo", args.repo, *extra)
        else:
            _gh("issue", command, str(issue["number"]), "--repo", args.repo, "--body-file", "-", stdin=text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
