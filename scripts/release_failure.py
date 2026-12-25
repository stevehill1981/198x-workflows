#!/usr/bin/env python3
"""Keep one issue for a repository's failed release runs.

    release_failure.py --repo OWNER/NAME --run-id ID --attempt N [--dry-run]

The first failure opens the issue. Each later one replaces the issue's text
with the newest failure and adds a comment, so the comments are the history.
If somebody has closed the issue, the next failure reopens it.

A run that capacity-retry.yml is about to re-run is not a failure yet. For the
workflows named in --retried, this stays quiet while a job was only waiting for
a runner and attempts are left. It also stays quiet when a newer commit has
replaced such a run, because the newer commit's run will speak for itself.

If it can't tell why a run failed, it reports it.

Prints what it did, and why, on one line.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Callable

import capacity_retry as cr

MARKER = "<!-- release-failures -->"
TITLE = "A release workflow failed"
FAILED = ("failure", "timed_out")


def quiet_reason(
    run: dict,
    jobs: list[dict],
    annotations: Callable[[int], list[str]],
    branch_head: str | None,
    max_attempts: int,
    retried: set[str],
) -> str | None:
    """Why this run needs no report, or None if it does."""
    conclusion = run.get("conclusion")
    if conclusion not in (*FAILED, "cancelled"):
        return f"the run ended {conclusion or run.get('status')}"
    if run.get("name") in retried:
        decision = cr.decide(run, jobs, annotations, branch_head, max_attempts, set())
        if decision.action != "none":
            return f"it is being retried: {decision.reason}"
        stranded = cr.never_acquired(jobs, annotations)
        real = [job for job in jobs if job.get("conclusion") in FAILED]
        attempts_left = int(run.get("run_attempt") or 1) < max_attempts
        if stranded and not real and attempts_left:
            return f"it only lacked a runner: {decision.reason}"
        if stranded:
            return None
    if conclusion == "cancelled":
        return "somebody or something cancelled it"
    return None


def describe(run: dict, jobs: list[dict]) -> str:
    """The failure, as Markdown."""
    attempt = run.get("run_attempt") or 1
    lines = [
        f"**{run['name']}** ended with **{run['conclusion']}** on `{run.get('head_branch')}` "
        f"at {run['head_sha']}, attempt {attempt}.",
        "",
        f"[Open the logs]({run['html_url']}/attempts/{attempt})",
    ]
    names = [job["name"] for job in jobs if job.get("conclusion") in (*FAILED, "cancelled")]
    if names:
        lines += ["", "Jobs that didn't finish:", "", *(f"- `{name}`" for name in names)]
    return "\n".join(lines)


def issue_body(failure: str) -> str:
    return (
        f"The latest failure:\n\n{failure}\n\n"
        "Each failure adds a comment here, and reopens this issue if it was closed. "
        f"Close it once releases work again.\n\n{MARKER}"
    )


def tracking_issue(issues: list[dict]) -> dict | None:
    """The issue to update: an open one if there is one, else the newest."""
    ours = [i for i in issues if "pull_request" not in i and MARKER in (i.get("body") or "")]
    return max(ours, key=lambda i: (i["state"] == "open", i["number"]), default=None)


def _gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(["gh", *args], check=True, stdout=subprocess.PIPE, text=True, input=stdin).stdout


def _list(path: str, items: str) -> list[dict]:
    out = _gh("api", "--paginate", path, "--jq", f"{items}[] | tojson")
    return [json.loads(line) for line in out.splitlines()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--retried", default="[]", help="JSON list of workflow names capacity-retry.yml watches")
    parser.add_argument("--max-attempts", type=int, default=5)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    # The attempt that failed: the retry may already have started another.
    path = f"repos/{args.repo}/actions/runs/{args.run_id}/attempts/{args.attempt}"
    run = json.loads(_gh("api", path))
    jobs = _list(f"{path}/jobs?per_page=100", ".jobs")

    def annotations(job_id: int) -> list[str]:
        found = json.loads(_gh("api", f"repos/{args.repo}/check-runs/{job_id}/annotations"))
        return [a.get("message", "") for a in found]

    quiet = quiet_reason(
        run,
        jobs,
        annotations,
        cr._branch_head(args.repo, run.get("head_branch")),
        args.max_attempts,
        set(json.loads(args.retried)),
    )
    if quiet:
        print(f"nothing to report: {quiet}")
        return 0

    failure = describe(run, jobs)
    # Only this repository's own workflows can post as this account, so nobody
    # else can plant an issue for us to edit.
    issues = _list(f"repos/{args.repo}/issues?state=all&creator=github-actions%5Bbot%5D&per_page=100", ".")
    issue = tracking_issue(issues)
    if args.dry_run:
        print(f"would {'update #' + str(issue['number']) if issue else 'open an issue'}:\n\n{failure}")
        return 0
    if issue is None:
        url = _gh("issue", "create", "--repo", args.repo, "--title", TITLE, "--body-file", "-", stdin=issue_body(failure))
        print(f"opened {url.strip()}")
        return 0
    number = str(issue["number"])
    if issue["state"] != "open":
        _gh("issue", "reopen", number, "--repo", args.repo)
    _gh("issue", "edit", number, "--repo", args.repo, "--body-file", "-", stdin=issue_body(failure))
    _gh("issue", "comment", number, "--repo", args.repo, "--body-file", "-", stdin=failure)
    print(f"updated #{number}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
