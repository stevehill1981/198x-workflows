"""Tests for next_version.py. Run with: python3 -m unittest discover scripts"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import next_version as nv


class NewestTest(unittest.TestCase):
    def test_the_highest_version_wins_by_number_not_by_text(self):
        self.assertEqual(nv.newest(["v1.9.0", "v1.10.0", "v1.2.3"]), (1, 10, 0))

    def test_moving_tags_and_other_names_are_not_versions(self):
        self.assertEqual(nv.newest(["v1", "v2", "latest", "v1.4.0"]), (1, 4, 0))
        self.assertIsNone(nv.newest(["v1"]))


class BumpTest(unittest.TestCase):
    def test_a_feature_is_a_minor_version(self):
        self.assertEqual(nv.bump(["feat: x"]), "minor")
        self.assertEqual(nv.bump(["fix: y", "feat(ci): x", "fix: z"]), "minor")

    def test_fixes_are_a_patch_version(self):
        for subject in ("fix: x", "fix(release): x", "perf: x", "revert: x"):
            self.assertEqual(nv.bump([subject]), "patch", subject)

    def test_other_work_releases_nothing(self):
        subjects = [
            "docs(plans): x",
            "ci: x",
            "test: x",
            "chore: x",
            "build: x",
            "refactor: x",
            "Merge branch 'main'",
            "feature: not a conventional type",
        ]
        self.assertIsNone(nv.bump(subjects))
        self.assertIsNone(nv.bump([]))

    def test_a_breaking_change_is_refused(self):
        for message in (
            "feat!: x",
            "fix(ci)!: x",
            "feat: x\n\nBREAKING CHANGE: an input changed meaning",
            "docs: x\n\nBREAKING-CHANGE: y",
        ):
            with self.assertRaises(nv.Breaking, msg=message):
                nv.bump([message])

    def test_a_body_that_only_mentions_breaking_is_not_one(self):
        self.assertEqual(nv.bump(["fix: x\n\nNot a BREAKING CHANGE: at all."]), "patch")


class FollowingTest(unittest.TestCase):
    def test_minor_resets_the_patch_and_patch_adds_one(self):
        self.assertEqual(nv.following((1, 17, 3), "minor"), "v1.18.0")
        self.assertEqual(nv.following((1, 17, 3), "patch"), "v1.17.4")


class InRepoTest(unittest.TestCase):
    """The repository as main holds it: version tags and one moving tag."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.released = self.commit("feat: the last release")
        self.git("tag", "v1.17.0")
        self.git("tag", "v1")

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        ).stdout

    def commit(self, message: str) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def run_main(self, commit: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = nv.main(["--commit", commit])
        return status, out.getvalue().strip(), err.getvalue()

    def test_a_fix_after_the_last_release_is_the_next_patch(self):
        self.assertEqual(self.run_main(self.commit("fix: x")), (0, "v1.17.1", ""))

    def test_every_commit_since_the_tag_counts(self):
        self.commit("feat: x")
        self.commit("docs: y")
        self.assertEqual(self.run_main(self.commit("fix: z"))[:2], (0, "v1.18.0"))

    def test_docs_alone_release_nothing(self):
        self.assertEqual(self.run_main(self.commit("docs: x")), (0, "", ""))

    def test_the_released_commit_itself_releases_nothing(self):
        self.assertEqual(self.run_main(self.released), (0, "", ""))

    def test_a_commit_behind_the_newest_tag_releases_nothing(self):
        older = self.commit("fix: an earlier merge whose run started late")
        self.commit("fix: a later merge, already released")
        self.git("tag", "v1.17.1")
        self.assertEqual(self.run_main(older), (0, "", ""))

    def test_a_breaking_change_fails_and_names_no_version(self):
        status, out, err = self.run_main(self.commit("feat!: x"))
        self.assertEqual((status, out), (1, ""))
        self.assertIn("::error::", err)

    def test_a_repository_with_no_version_tag_releases_nothing(self):
        self.git("tag", "-d", "v1.17.0")
        self.assertEqual(self.run_main(self.commit("feat: x")), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
