"""Tests for release_watch.py. Run with: python3 -m unittest discover scripts"""

import subprocess
import unittest
from unittest import mock

import release_watch as rw


def run(number, conclusion="failure", **extra):
    return {
        "id": number, "name": "Release-plz", "event": "push", "status": "completed", "conclusion": conclusion,
        "html_url": f"https://github.com/o/r/actions/runs/{number}", "created_at": "2026-12-25T10:00:00Z", **extra,
    }


def issue(failing, state="open"):
    return {"number": 4, "state": state, "body": rw.issue_body(failing)}


class NewestFailureTest(unittest.TestCase):
    def test_only_the_newest_finished_run_counts(self):
        self.assertEqual(rw.newest_failure([run(2), run(1, "success")])["id"], 2)
        self.assertIsNone(rw.newest_failure([run(2, "success"), run(1)]))
        self.assertIsNone(rw.newest_failure([]))

    def test_runs_that_prove_nothing_are_passed_over(self):
        noise = [run(5, None, status="in_progress"), run(4, "cancelled"), run(3, "success", event="pull_request")]
        self.assertEqual(rw.newest_failure([*noise, run(2)])["id"], 2)


class PlanTest(unittest.TestCase):
    def commands(self, failing, existing):
        return [command for command, _ in rw.plan(failing, existing)]

    def test_nothing_failing(self):
        self.assertEqual(self.commands({}, None), [])
        self.assertEqual(self.commands({}, issue({"o/r": run(1)}, "closed")), [])
        self.assertEqual(self.commands({}, issue({"o/r": run(1)})), ["close"])

    def test_the_first_failure_opens_the_issue(self):
        ((command, body),) = rw.plan({"o/r": run(1)}, None)
        self.assertEqual(command, "create")
        self.assertIn("**o/r**", body)
        self.assertIn(rw.MARKER, body)

    def test_an_unchanged_failure_is_left_alone(self):
        failing = {"o/r": run(1)}
        self.assertEqual(self.commands(failing, issue(failing)), [])

    def test_a_new_failure_comments_on_itself_only(self):
        old = {"o/r": run(1)}
        steps = rw.plan({**old, "o/s": run(2)}, issue(old))
        self.assertEqual([c for c, _ in steps], ["edit", "comment"])
        self.assertIn("**o/s**", steps[1][1])
        self.assertNotIn("**o/r**", steps[1][1])

    def test_a_repaired_repository_leaves_the_list_quietly(self):
        existing = issue({"o/r": run(1), "o/s": run(2)})
        self.assertEqual(self.commands({"o/s": run(2)}, existing), ["edit"])

    def test_a_closed_issue_reopens_only_for_a_new_failure(self):
        closed = issue({"o/r": run(1)}, "closed")
        self.assertEqual(self.commands({"o/r": run(1)}, closed), [])
        self.assertEqual(self.commands({"o/r": run(9)}, closed), ["reopen", "edit", "comment"])


class GetTest(unittest.TestCase):
    def fail(self, stderr):
        return mock.patch.object(rw, "_gh", side_effect=subprocess.CalledProcessError(1, "gh", stderr=stderr))

    def test_a_missing_workflow_is_not_an_error(self):
        with self.fail("gh: Not Found (HTTP 404)"):
            self.assertIsNone(rw._get("x"))

    def test_an_unreadable_repository_is(self):
        with self.fail("gh: Bad gateway (HTTP 502)") as gh, self.assertRaises(RuntimeError):
            rw._get("x")
        self.assertEqual(gh.call_count, rw.TRIES)


if __name__ == "__main__":
    unittest.main()
