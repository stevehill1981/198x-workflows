"""Tests for capacity_retry.py. Run with: python3 -m unittest discover scripts"""

import unittest

import capacity_retry as cr

ANNOTATION = (
    "The job was not acquired by Runner of type hosted even after multiple attempts"
)


def job(job_id, name, conclusion, runner=""):
    return {"id": job_id, "name": name, "conclusion": conclusion, "runner_name": runner}


def run(**overrides):
    base = {
        "name": "Release",
        "status": "completed",
        "conclusion": "failure",
        "run_attempt": 1,
        "head_sha": "a" * 40,
        "head_branch": "main",
    }
    base.update(overrides)
    return base


STRANDED = job(1, "build (aarch64-apple-darwin)", "cancelled")
BUILT = job(2, "build (x86_64-apple-darwin)", "success", "GitHub Actions 7")


def annotated(*job_ids):
    return lambda job_id: [ANNOTATION] if job_id in job_ids else []


class NeverAcquiredTest(unittest.TestCase):
    def test_a_cancelled_job_with_no_runner_and_the_annotation_was_never_placed(self):
        self.assertEqual(cr.never_acquired([STRANDED, BUILT], annotated(1)), [STRANDED["name"]])

    def test_a_job_cancelled_after_it_started_is_not_capacity(self):
        started = job(3, "tests", "cancelled", "GitHub Actions 9")
        self.assertEqual(cr.never_acquired([started], annotated(3)), [])

    def test_a_cancel_without_the_annotation_is_not_capacity(self):
        # A newer push cancels queued jobs too, with no runner and no annotation.
        self.assertEqual(cr.never_acquired([STRANDED], annotated()), [])

    def test_failed_jobs_are_not_capacity(self):
        self.assertEqual(cr.never_acquired([job(4, "tests", "failure")], annotated(4)), [])


class DecideTest(unittest.TestCase):
    def decide(self, the_run, jobs=(STRANDED, BUILT), annotations=annotated(1), head="a" * 40, full=()):
        return cr.decide(the_run, list(jobs), annotations, head, 3, set(full))

    def test_a_release_left_without_a_runner_keeps_its_finished_builds(self):
        decision = self.decide(run())
        self.assertEqual(decision.action, "failed")
        self.assertIn("aarch64-apple-darwin", decision.reason)
        self.assertIn("attempt 2 of 3", decision.reason)

    def test_a_workflow_named_for_a_full_re_run_re_runs_every_job(self):
        self.assertEqual(self.decide(run(), full=("Release",)).action, "all")
        self.assertEqual(self.decide(run(name="CI"), full=("Release",)).action, "failed")

    def test_a_cancelled_run_counts_too(self):
        self.assertEqual(self.decide(run(conclusion="cancelled")).action, "failed")

    def test_a_run_that_succeeded_is_left_alone(self):
        self.assertEqual(self.decide(run(conclusion="success")).action, "none")

    def test_a_run_still_going_is_left_alone(self):
        self.assertEqual(self.decide(run(status="in_progress", conclusion=None)).action, "none")

    def test_a_real_failure_alone_is_left_for_a_person(self):
        decision = self.decide(run(), jobs=[job(4, "tests", "failure")], annotations=annotated())
        self.assertEqual(decision.action, "none")

    def test_the_attempt_limit_stops_the_retries(self):
        decision = self.decide(run(run_attempt=3))
        self.assertEqual(decision.action, "none")
        self.assertIn("attempt 3 of 3", decision.reason)

    def test_a_run_for_a_commit_the_branch_has_left_behind_is_not_revived(self):
        decision = self.decide(run(head_branch="feature"), head="b" * 40)
        self.assertEqual(decision.action, "none")
        self.assertIn("moved on", decision.reason)

    def test_a_workflow_named_for_it_is_re_run_after_new_commits(self):
        def audit(name="Audit", **overrides):
            the_run = run(name=name, **overrides)
            return cr.decide(the_run, [STRANDED, BUILT], annotated(1), "b" * 40, 3, set(), {"Audit"}).action

        self.assertEqual(audit(), "failed")
        self.assertEqual(audit(name="Release"), "none")
        self.assertEqual(audit(run_attempt=3), "none", "the attempt limit still holds")

    def test_a_tag_or_deleted_branch_counts_as_current(self):
        self.assertEqual(self.decide(run(head_branch="v0.55.0"), head=None).action, "failed")


if __name__ == "__main__":
    unittest.main()
