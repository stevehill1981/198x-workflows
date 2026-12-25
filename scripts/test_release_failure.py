"""Tests for release_failure.py. Run with: python3 -m unittest discover scripts"""

import json
import unittest
from unittest import mock

import release_failure as rf
from test_capacity_retry import BUILT, STRANDED, annotated, job, run

BROKEN = job(5, "build (x86_64-pc-windows-msvc)", "failure", "GitHub Actions 3")


class QuietReasonTest(unittest.TestCase):
    def quiet(self, the_run, jobs, head="a" * 40, retried=("Release",)):
        return rf.quiet_reason(the_run, list(jobs), annotated(1), head, 3, set(retried))

    def test_a_real_failure_is_reported(self):
        self.assertIsNone(self.quiet(run(), [BROKEN, BUILT]))
        self.assertIsNone(self.quiet(run(conclusion="timed_out"), [BROKEN]))

    def test_a_run_about_to_be_retried_is_not(self):
        self.assertIn("being retried", self.quiet(run(), [STRANDED, BUILT]))
        self.assertIn("being retried", self.quiet(run(), [STRANDED, BROKEN]))
        self.assertIn("being retried", self.quiet(run(conclusion="cancelled"), [STRANDED]))

    def test_the_last_attempt_is_reported(self):
        self.assertIsNone(self.quiet(run(run_attempt=3), [STRANDED]))
        self.assertIsNone(self.quiet(run(run_attempt=3, conclusion="cancelled"), [STRANDED]))

    def test_a_replaced_run_is_reported_only_for_a_real_failure(self):
        self.assertIn("lacked a runner", self.quiet(run(), [STRANDED], head="b" * 40))
        self.assertIsNone(self.quiet(run(), [STRANDED, BROKEN], head="b" * 40))

    def test_a_workflow_nothing_retries_is_reported_at_once(self):
        self.assertIsNone(self.quiet(run(name="Publish"), [STRANDED]))

    def test_a_cancelled_or_successful_run_is_not_a_failure(self):
        cancelled = job(6, "tests", "cancelled", "GitHub Actions 9")
        self.assertIn("cancelled", self.quiet(run(conclusion="cancelled"), [cancelled]))
        self.assertIn("ended success", self.quiet(run(conclusion="success"), [BUILT]))


class TrackingIssueTest(unittest.TestCase):
    def issue(self, number, state="open", body=rf.MARKER, **extra):
        return {"number": number, "state": state, "body": body, **extra}

    def test_other_issues_and_pull_requests_are_ignored(self):
        others = [self.issue(1, body=None), self.issue(2, body="x"), self.issue(3, pull_request={})]
        self.assertIsNone(rf.tracking_issue(others))

    def test_an_open_issue_wins_over_a_newer_closed_one(self):
        found = rf.tracking_issue([self.issue(4), self.issue(9, "closed")])
        self.assertEqual(found["number"], 4)

    def test_a_closed_issue_is_used_again(self):
        self.assertEqual(rf.tracking_issue([self.issue(4, "closed")])["number"], 4)


class MainTest(unittest.TestCase):
    def report(self, issues):
        """Runs main() on a broken release and returns the `gh issue` calls."""
        failed = run(html_url="https://example.test/runs/7")
        calls = []

        def gh(*args, stdin=None):
            if args[0] == "issue":
                calls.append((*args[1:3], stdin))
                return "https://example.test/issues/1\n"
            path = next(a for a in args if a.startswith("repos/"))
            if "/jobs" in path:
                return json.dumps(BROKEN)
            if "/issues" in path:
                return "\n".join(json.dumps(i) for i in issues)
            return json.dumps(failed)

        with mock.patch.object(rf, "_gh", gh), mock.patch.object(rf.cr, "_branch_head", return_value="a" * 40):
            with mock.patch("builtins.print"):
                rf.main(["--repo", "o/r", "--run-id", "7", "--attempt", "1", "--retried", '["Release"]'])
        return calls

    def test_the_first_failure_opens_the_issue(self):
        (call,) = self.report([])
        self.assertEqual(call[0], "create")
        self.assertIn(rf.MARKER, call[2])
        self.assertIn("build (x86_64-pc-windows-msvc)", call[2])
        self.assertIn("https://example.test/runs/7/attempts/1", call[2])

    def test_a_later_failure_updates_it_and_comments(self):
        calls = self.report([{"number": 4, "state": "open", "body": rf.MARKER}])
        self.assertEqual([c[:2] for c in calls], [("edit", "4"), ("comment", "4")])
        self.assertIn(rf.MARKER, calls[0][2])
        self.assertNotIn(rf.MARKER, calls[1][2])

    def test_a_closed_issue_is_reopened(self):
        calls = self.report([{"number": 4, "state": "closed", "body": rf.MARKER}])
        self.assertEqual([c[0] for c in calls], ["reopen", "edit", "comment"])


if __name__ == "__main__":
    unittest.main()
