"""Tests for release_branch.py. Run with: python3 -m unittest discover scripts"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import release_branch as rb

BRANCH = "release-plz-2026-12-09"
PULLS = "https://example.invalid/owner/repo/pull"

PREVIOUS = """# Changelog

## [0.1.0](https://example.invalid/releases/v0.1.0) - 2026-11-01

The first release.
"""

DRAFT = """# Changelog

## [0.2.0](https://example.invalid/compare/v0.1.0...v0.2.0) - 2026-12-09

### Fixed

- *(audio)* a commit subject, as release-plz drafts it

## [0.1.0](https://example.invalid/releases/v0.1.0) - 2026-11-01

The first release.
"""

AUTHORED = "- **Samples start where they should.** A sentence for people upgrading.\n"
THANKS = f"### Thanks\n\n- @someone for [#4]({PULLS}/4)"


def outside(number: int, login: str) -> dict:
    return {
        "number": number,
        "user": {"login": login, "type": "User"},
        "author_association": "NONE",
        "merged_at": "2026-12-09T14:34:08Z",
    }


class ReleaseBranchTest(unittest.TestCase):
    """A clone with a release branch on its remote, checked out on main, as
    the workflow finds it after release-plz has run."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cwd = os.getcwd()
        root = Path(self._tmp.name)
        self.remote = root / "origin.git"
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True
        )
        work = root / "work"
        work.mkdir()
        os.chdir(work)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("remote", "add", "origin", str(self.remote))
        self.commit("chore: release v0.1.0", {"CHANGELOG.md": PREVIOUS})
        self.theirs = self.commit(
            "fix(audio): theirs",
            {"src/lib.rs": "2", "changelog.d/4.fixed.md": AUTHORED},
        )
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", BRANCH)
        self.commit("chore: release v0.2.0", {"CHANGELOG.md": DRAFT})
        self.git("push", "-q", "origin", BRANCH)
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", BRANCH)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        ).stdout

    def commit(self, subject: str, files: dict[str, str]) -> str:
        for name, text in files.items():
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)
        return self.git("rev-parse", "HEAD").strip()

    def lookup(self, sha: str) -> list[dict]:
        return [outside(4, "someone")] if sha == self.theirs else []

    def refresh(self, branch: str = BRANCH, **options) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = rb.refresh(branch, "origin/main", pulls_url=PULLS, **options)
        return status, out.getvalue() + err.getvalue()

    def on_remote(self, name: str) -> str:
        return self.git("--git-dir", str(self.remote), "show", f"{BRANCH}:{name}")

    def remote_subjects(self) -> list[str]:
        return self.git(
            "--git-dir", str(self.remote), "log", "--format=%s", f"main..{BRANCH}"
        ).splitlines()

    def test_no_open_release_pull_request_is_not_an_error(self):
        status, said = self.refresh(branch="")
        self.assertEqual(status, 0)
        self.assertIn("No open release PR", said)
        self.assertEqual(self.git("branch", "--show-current").strip(), "main")

    def test_the_credit_alone_is_committed_and_pushed(self):
        status, said = self.refresh(credit=self.lookup)

        self.assertEqual(status, 0, said)
        self.assertIn(THANKS, self.on_remote("CHANGELOG.md"))
        self.assertIn("as release-plz drafts it", self.on_remote("CHANGELOG.md"))
        self.assertEqual(self.remote_subjects()[0], rb.CREDIT_MESSAGE)
        author = self.git(
            "--git-dir", str(self.remote), "log", "-1", "--format=%an", BRANCH
        )
        self.assertEqual(author.strip(), rb.BOT_NAME)

    def test_fragments_then_credit_share_one_commit(self):
        status, said = self.refresh(fragments=True, credit=self.lookup)

        self.assertEqual(status, 0, said)
        changelog = self.on_remote("CHANGELOG.md")
        self.assertIn("Samples start where they should", changelog)
        self.assertNotIn("as release-plz drafts it", changelog)
        self.assertLess(changelog.index("### Fixed"), changelog.index("### Thanks"))
        self.assertLess(changelog.index(THANKS), changelog.index("## [0.1.0]"))
        self.assertEqual(
            self.remote_subjects(), [rb.FRAGMENTS_MESSAGE, "chore: release v0.2.0"]
        )
        gone = subprocess.run(
            ["git", "--git-dir", str(self.remote), "cat-file", "-e",
             f"{BRANCH}:changelog.d/4.fixed.md"],
            capture_output=True,
        )  # fmt: skip
        self.assertNotEqual(gone.returncode, 0, "the fragment is deleted")

    def test_a_command_runs_last_and_names_the_commit(self):
        status, said = self.refresh(
            fragments=True,
            credit=self.lookup,
            command="grep -q Thanks CHANGELOG.md && echo generated > docs.txt",
            message="chore(release): regenerate documentation",
        )

        self.assertEqual(status, 0, said)
        self.assertEqual(self.on_remote("docs.txt"), "generated\n")
        self.assertEqual(
            self.remote_subjects()[0], "chore(release): regenerate documentation"
        )

    def test_a_second_run_finds_nothing_to_do(self):
        self.refresh(fragments=True, credit=self.lookup)
        before = self.remote_subjects()

        status, said = self.refresh(fragments=True, credit=self.lookup)

        self.assertEqual(status, 0, said)
        self.assertIn("already current", said)
        self.assertEqual(self.remote_subjects(), before)

    def test_a_release_of_our_own_work_gets_no_commit(self):
        status, said = self.refresh(credit=lambda sha: [])

        self.assertEqual(status, 0, said)
        self.assertIn("already current", said)
        self.assertEqual(self.remote_subjects(), ["chore: release v0.2.0"])

    def test_a_failing_command_pushes_nothing(self):
        status, said = self.refresh(credit=self.lookup, command="exit 7")

        self.assertEqual(status, 7)
        self.assertIn("::error::", said)
        self.assertEqual(self.remote_subjects(), ["chore: release v0.2.0"])

    def test_a_bad_fragment_fails_before_anything_is_pushed(self):
        self.commit("fix: a malformed fragment", {"changelog.d/5.fixed.md": "no bullet\n"})
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "rebuilt", "main")
        self.commit("chore: release v0.2.0", {"CHANGELOG.md": DRAFT})
        self.git("push", "-q", "--force", "origin", f"rebuilt:{BRANCH}")
        self.git("checkout", "-q", "main")

        status, said = self.refresh(fragments=True, credit=self.lookup)

        self.assertEqual(status, 1)
        self.assertIn("::error::", said)
        self.assertEqual(self.remote_subjects(), ["chore: release v0.2.0"])

    def test_a_failed_lookup_warns_and_the_rest_still_lands(self):
        def unreachable(sha: str) -> list[dict]:
            raise OSError("unreachable")

        status, said = self.refresh(fragments=True, credit=unreachable)

        self.assertEqual(status, 0, said)
        self.assertIn("::warning::could not thank", said)
        self.assertIn("Samples start where they should", self.on_remote("CHANGELOG.md"))
        self.assertNotIn("### Thanks", self.on_remote("CHANGELOG.md"))

    def test_the_fetched_scripts_are_never_committed(self):
        Path(".198x-workflows").mkdir()
        Path(".198x-workflows/script.py").write_text("x", encoding="utf-8")

        status, said = self.refresh(credit=self.lookup)

        self.assertEqual(status, 0, said)
        files = self.git(
            "--git-dir", str(self.remote), "ls-tree", "-r", "--name-only", BRANCH
        )
        self.assertNotIn(".198x-workflows", files)

    def test_raised_dependents_are_committed_before_the_pull_request_is_corrected(self):
        raised = {"a": ("0.1.1", "0.2.0")}

        def raise_dependents(base):
            Path("raised").write_text(base)
            return raised

        pushed = []

        def correct(branch, versions):
            log = ["git", "log", "-1", "--format=%s", f"origin/{branch}"]
            head = subprocess.run(log, check=True, capture_output=True, text=True)
            pushed.append((versions, head.stdout.strip()))

        with (
            mock.patch.object(rb.raise_dependents, "raise_dependents", raise_dependents),
            mock.patch.object(rb, "correct_pull_request", correct),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(rb.refresh(BRANCH, "origin/main", dependents=True), 0)
        self.assertEqual(pushed, [(raised, rb.RAISE_MESSAGE)])

    def test_a_release_that_cannot_be_raised_is_not_pushed(self):
        problem = rb.raise_dependents.Problem("a: no version")
        before = rb.git("rev-parse", f"origin/{BRANCH}")
        with (
            mock.patch.object(
                rb.raise_dependents, "raise_dependents", side_effect=problem
            ),
            contextlib.redirect_stderr(io.StringIO()) as said,
        ):
            self.assertEqual(rb.refresh(BRANCH, "origin/main", dependents=True), 1)
        self.assertIn("::error::a: no version", said.getvalue())
        self.assertEqual(rb.git("rev-parse", f"origin/{BRANCH}"), before)


class MessageTest(unittest.TestCase):
    def test_the_subject_says_what_ran(self):
        self.assertEqual(rb.message_for(True, "", "x"), rb.FRAGMENTS_MESSAGE)
        self.assertEqual(rb.message_for(False, "", "x"), rb.CREDIT_MESSAGE)
        self.assertEqual(rb.message_for(True, "make docs", "chore: x"), "chore: x")


if __name__ == "__main__":
    unittest.main()
