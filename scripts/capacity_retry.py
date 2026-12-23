#!/usr/bin/env python3
"""Re-run a workflow run that failed only because GitHub found no runner.

    capacity_retry.py --repo OWNER/NAME --run-id ID [--dry-run] [--attempt N]

GitHub sometimes runs short of hosted runners, macOS arm64 most often. A job
it cannot place waits about 15 minutes, then ends `cancelled` with no runner
and an annotation that reads "The job was not acquired by Runner of type
hosted even after multiple attempts". Nothing in the workflow is wrong, and
the cure is to run it again. This does that, so nobody has to watch for it.

It re-runs the run when all of these hold:

- at least one job in the latest attempt was cancelled without a runner and
  carries that annotation;
- the run has had fewer attempts than --max-attempts;
- the run is for the newest commit on its branch, so a superseded run is not
  revived. A run whose branch no longer exists, or that was for a tag, counts
  as current. Workflows named in --after-new-commits skip this rule: they
  check something already published, which later commits don't replace.

A job that failed for a real reason in the same run is re-run too, and fails
again; --max-attempts bounds that.

It re-runs only the failed and cancelled jobs, so finished builds are kept.
Workflows named in --full-rerun re-run every job instead. That is for a release
whose later jobs compare the attempt that built a package with their own;
binary-release.yml does not, because each build checks its own receipts.

Prints what it decided, and why, on one line.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Iterable

NOT_ACQUIRED = "was not acquired by Runner"


@dataclass(frozen=True)
class Decision:
    """What to do with a run: `none`, `failed` or `all` jobs re-run."""

    action: str
    reason: str


def never_acquired(jobs: Iterable[dict], annotations: Callable[[int], list[str]]) -> list[str]:
    """Names of the jobs GitHub cancelled because it never found them a runner."""
    names = []
    for job in jobs:
        if job.get("conclusion") != "cancelled" or job.get("runner_name"):
            continue
        if any(NOT_ACQUIRED in message for message in annotations(job["id"])):
            names.append(job["name"])
    return names


def decide(
    run: dict,
    jobs: list[dict],
    annotations: Callable[[int], list[str]],
    branch_head: str | None,
    max_attempts: int,
    full_rerun: set[str],
    after_new_commits: set[str] = frozenset(),
) -> Decision:
    """Decide whether and how to re-run `run`, given its latest attempt's jobs.

    `branch_head` is the newest commit on the run's branch, or None when the
    branch no longer exists or the run was for a tag.
    """
    if run.get("status") != "completed" or run.get("conclusion") not in ("failure", "cancelled"):
        return Decision("none", f"the run ended {run.get('conclusion') or run.get('status')}")
    stranded = never_acquired(jobs, annotations)
    if not stranded:
        return Decision("none", "no job was left without a runner")
    attempt = int(run.get("run_attempt") or 1)
    if attempt >= max_attempts:
        return Decision("none", f"attempt {attempt} of {max_attempts} already ran; leaving it for a person")
    superseded = branch_head is not None and branch_head != run.get("head_sha")
    if superseded and run.get("name") not in after_new_commits:
        return Decision("none", f"{run.get('head_branch')} has moved on to {branch_head[:12]}")
    action = "all" if run.get("name") in full_rerun else "failed"
    return Decision(action, f"no runner for {', '.join(stranded)}; attempt {attempt + 1} of {max_attempts}")


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def _gh_json(*args: str):
    return json.loads(_gh("api", *args))


def _branch_head(repo: str, branch: str | None) -> str | None:
    if not branch:
        return None
    try:
        return _gh_json(f"repos/{repo}/branches/{branch}")["commit"]["sha"]
    except subprocess.CalledProcessError:
        # A tag, or a branch deleted since the run: nothing newer to defer to.
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--max-attempts", type=int, default=5)
    parser.add_argument("--full-rerun", default="[]", help="JSON list of workflow names to re-run in full")
    parser.add_argument(
        "--after-new-commits",
        default="[]",
        help="JSON list of workflow names to re-run even when their branch has newer commits",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--attempt", type=int, help="judge this attempt instead of the latest; implies --dry-run")
    args = parser.parse_args(argv)

    if args.attempt:
        args.dry_run = True
        run = _gh_json(f"repos/{args.repo}/actions/runs/{args.run_id}/attempts/{args.attempt}")
    else:
        run = _gh_json(f"repos/{args.repo}/actions/runs/{args.run_id}")
    attempt = run.get("run_attempt") or 1
    jobs = []
    page = 1
    while True:
        batch = _gh_json(
            f"repos/{args.repo}/actions/runs/{args.run_id}/attempts/{attempt}/jobs?per_page=100&page={page}"
        )["jobs"]
        jobs += batch
        if len(batch) < 100:
            break
        page += 1

    def annotations(job_id: int) -> list[str]:
        return [a.get("message", "") for a in _gh_json(f"repos/{args.repo}/check-runs/{job_id}/annotations")]

    decision = decide(
        run,
        jobs,
        annotations,
        _branch_head(args.repo, run.get("head_branch")),
        args.max_attempts,
        set(json.loads(args.full_rerun)),
        set(json.loads(args.after_new_commits)),
    )
    print(f"{decision.action}: {decision.reason}")
    if decision.action == "none" or args.dry_run:
        return 0
    rerun = ["run", "rerun", str(args.run_id), "--repo", args.repo]
    if decision.action == "failed":
        rerun.append("--failed")
    _gh(*rerun)
    return 0


if __name__ == "__main__":
    sys.exit(main())
