"""Tests for changelog_credit.py. Run with: python3 -m unittest discover scripts"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path

import changelog_credit as cc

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


def pull(number, login, association="NONE", kind="User", merged=True):
    return {
        "number": number,
        "user": {"login": login, "type": kind},
        "author_association": association,
        "merged_at": "2026-12-09T14:34:08Z" if merged else None,
    }


class Repo:
    """A throwaway git repository the script runs in."""

    def __init__(self, root: Path):
        self.root = root
        self.run("init", "-q", "-b", "main")
        self.run("config", "user.name", "test")
        self.run("config", "user.email", "test@example.invalid")
        self.run("config", "commit.gpgsign", "false")

    def run(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def commit(self, subject: str, files: dict[str, str]) -> str:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.run("add", "-A")
        self.run("commit", "-q", "-m", subject)
        return self.run("rev-parse", "HEAD").strip()


class OutsidePullsTest(unittest.TestCase):
    def thanked(self, by_commit):
        return cc.outside_pulls(list(by_commit), lambda sha: by_commit[sha])

    def test_an_outside_author_is_thanked_for_their_pull_request(self):
        self.assertEqual(self.thanked({"a": [pull(4, "someone")]}), {"someone": [4]})

    def test_the_repository_s_own_people_are_not_thanked(self):
        for association in ("OWNER", "MEMBER", "COLLABORATOR"):
            self.assertEqual(self.thanked({"a": [pull(4, "us", association)]}), {})

    def test_a_returning_contributor_is_still_outside(self):
        self.assertEqual(
            self.thanked({"a": [pull(4, "someone", "CONTRIBUTOR")]}), {"someone": [4]}
        )

    def test_bots_are_not_thanked(self):
        self.assertEqual(self.thanked({"a": [pull(4, "dependabot[bot]", kind="Bot")]}), {})

    def test_an_unmerged_pull_request_holding_the_commit_is_ignored(self):
        self.assertEqual(self.thanked({"a": [pull(4, "someone", merged=False)]}), {})

    def test_a_commit_with_no_pull_request_thanks_no_one(self):
        self.assertEqual(self.thanked({"a": []}), {})

    def test_several_commits_of_one_pull_request_name_it_once(self):
        both = [pull(4, "someone")]
        self.assertEqual(self.thanked({"a": both, "b": both}), {"someone": [4]})

    def test_authors_keep_the_order_their_work_landed(self):
        thanked = self.thanked(
            {"a": [pull(9, "second")], "b": [pull(4, "first")], "c": [pull(11, "second")]}
        )
        self.assertEqual(list(thanked.items()), [("second", [9, 11]), ("first", [4])])


class ThanksTest(unittest.TestCase):
    def test_no_one_to_thank_writes_nothing(self):
        self.assertEqual(cc.thanks({}, PULLS), "")

    def test_each_author_gets_a_line_linking_their_pull_requests(self):
        self.assertEqual(
            cc.thanks({"one": [4], "two": [7, 5], "three": [1, 2, 3]}, PULLS),
            "### Thanks\n\n"
            f"- @one for [#4]({PULLS}/4)\n"
            f"- @two for [#5]({PULLS}/5) and [#7]({PULLS}/7)\n"
            f"- @three for [#1]({PULLS}/1), [#2]({PULLS}/2) and [#3]({PULLS}/3)",
        )


class WithThanksTest(unittest.TestCase):
    SECTION = f"### Thanks\n\n- @someone for [#4]({PULLS}/4)"

    def test_the_section_ends_the_newest_entry_only(self):
        self.assertEqual(
            cc.with_thanks(DRAFT, self.SECTION),
            DRAFT.replace(
                "as release-plz drafts it\n",
                "as release-plz drafts it\n\n" + self.SECTION + "\n",
            ),
        )

    def test_writing_it_twice_changes_nothing_more(self):
        once = cc.with_thanks(DRAFT, self.SECTION)
        self.assertEqual(cc.with_thanks(once, self.SECTION), once)

    def test_stale_thanks_are_replaced_or_removed(self):
        stale = cc.with_thanks(DRAFT, "### Thanks\n\n- @gone for [#1](x)")
        self.assertEqual(
            cc.with_thanks(stale, self.SECTION), cc.with_thanks(DRAFT, self.SECTION)
        )
        self.assertEqual(cc.with_thanks(stale, ""), DRAFT)

    def test_no_one_to_thank_leaves_the_changelog_alone(self):
        self.assertEqual(cc.with_thanks(DRAFT, ""), DRAFT)

    def test_an_entry_that_is_the_whole_changelog(self):
        only = "# Changelog\n\n## [0.1.0](x) - 2026-11-01\n\n### Added\n\n- it\n"
        self.assertEqual(cc.with_thanks(only, self.SECTION), only + "\n" + self.SECTION + "\n")


class CreditTest(unittest.TestCase):
    """A release branch in a throwaway repository, as release-plz leaves it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cwd = os.getcwd()
        self.repo = Repo(Path(self._tmp.name))
        os.chdir(self._tmp.name)
        self.by_commit: dict[str, list[dict]] = {}
        self.asked: list[str] = []

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def lookup(self, sha: str) -> list[dict]:
        self.asked.append(sha)
        return self.by_commit.get(sha, [])

    def credit(self) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cc.credit("main", PULLS, self.lookup)
        return out.getvalue()

    def release_branch(self, files: dict[str, str]) -> None:
        self.repo.run("checkout", "-q", "-b", "release-plz-1")
        self.repo.commit("chore: release", files)

    def test_the_new_entry_thanks_the_outside_author_since_the_last_release(self):
        old = self.repo.commit("fix: before the last release", {"src/lib.rs": "1"})
        self.repo.commit("chore: release v0.1.0", {"CHANGELOG.md": PREVIOUS})
        theirs = self.repo.commit("fix(audio): theirs", {"src/lib.rs": "2"})
        ours = self.repo.commit("fix: ours", {"src/lib.rs": "3"})
        self.by_commit = {
            old: [pull(1, "earlier")],
            theirs: [pull(4, "someone")],
            ours: [pull(5, "us", "MEMBER")],
        }
        self.release_branch({"CHANGELOG.md": DRAFT})

        said = self.credit()

        self.assertEqual(self.asked, [theirs, ours])
        self.assertIn("thanks @someone", said)
        self.assertEqual(
            Path("CHANGELOG.md").read_text(encoding="utf-8"),
            cc.with_thanks(DRAFT, f"### Thanks\n\n- @someone for [#4]({PULLS}/4)"),
        )

    def test_a_release_of_our_own_work_is_left_as_drafted(self):
        self.repo.commit("chore: release v0.1.0", {"CHANGELOG.md": PREVIOUS})
        ours = self.repo.commit("fix: ours", {"src/lib.rs": "3"})
        self.by_commit = {ours: [pull(5, "us", "OWNER")]}
        self.release_branch({"CHANGELOG.md": DRAFT})

        self.assertIn("no one outside", self.credit())
        self.assertEqual(Path("CHANGELOG.md").read_text(encoding="utf-8"), DRAFT)
        self.assertEqual(self.repo.run("status", "--porcelain"), "")

    def test_a_changelog_with_no_new_entry_is_not_looked_up(self):
        self.repo.commit("chore: release v0.1.0", {"CHANGELOG.md": PREVIOUS})
        self.repo.commit("docs: nothing that releases", {"README.md": "x"})
        self.release_branch({"notes.txt": "no release"})

        self.assertEqual(self.credit(), "")
        self.assertEqual(self.asked, [])

    def test_each_crate_thanks_only_the_authors_of_its_own_folder(self):
        self.repo.commit(
            "chore: release",
            {"crates/a/CHANGELOG.md": PREVIOUS, "crates/b/CHANGELOG.md": PREVIOUS},
        )
        in_a = self.repo.commit("fix: in a", {"crates/a/src/lib.rs": "1"})
        in_b = self.repo.commit("fix: in b", {"crates/b/src/lib.rs": "1"})
        self.by_commit = {in_a: [pull(4, "alpha")], in_b: [pull(6, "beta")]}
        self.release_branch(
            {"crates/a/CHANGELOG.md": DRAFT, "crates/b/CHANGELOG.md": DRAFT}
        )

        self.credit()

        a = Path("crates/a/CHANGELOG.md").read_text(encoding="utf-8")
        b = Path("crates/b/CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("@alpha", a)
        self.assertNotIn("@beta", a)
        self.assertIn("@beta", b)
        self.assertNotIn("@alpha", b)

    def test_a_first_release_looks_at_the_whole_history(self):
        first = self.repo.commit("feat: the first commit", {"src/lib.rs": "1"})
        self.by_commit = {first: [pull(2, "someone")]}
        self.release_branch({"CHANGELOG.md": PREVIOUS})

        self.credit()

        self.assertIn("@someone", Path("CHANGELOG.md").read_text(encoding="utf-8"))

    def test_a_very_long_release_is_left_for_a_person(self):
        self.repo.commit("chore: release v0.1.0", {"CHANGELOG.md": PREVIOUS})
        for n in range(3):
            self.repo.commit(f"fix: {n}", {"src/lib.rs": str(n)})
        self.release_branch({"CHANGELOG.md": DRAFT})
        most, cc.MOST_COMMITS = cc.MOST_COMMITS, 2
        try:
            said = self.credit()
        finally:
            cc.MOST_COMMITS = most

        self.assertIn("::warning::", said)
        self.assertEqual(self.asked, [])
        self.assertEqual(Path("CHANGELOG.md").read_text(encoding="utf-8"), DRAFT)


class MainTest(unittest.TestCase):
    def run_main(self, env: dict[str, str]) -> tuple[int, str]:
        out = io.StringIO()
        saved = {name: os.environ.pop(name, None) for name in ("GH_TOKEN", "GITHUB_TOKEN")}
        os.environ.update(env)
        try:
            with contextlib.redirect_stdout(out):
                status = cc.main(["--base", "main", "--repo", "owner/repo"])
        finally:
            for name in ("GH_TOKEN", "GITHUB_TOKEN"):
                os.environ.pop(name, None)
                if saved[name] is not None:
                    os.environ[name] = saved[name]
        return status, out.getvalue()

    def test_no_token_warns_and_does_not_fail_the_release(self):
        status, said = self.run_main({})
        self.assertEqual(status, 0)
        self.assertIn("::warning::", said)

    def test_a_failed_lookup_warns_and_does_not_fail_the_release(self):
        def failing(base, pulls_url, lookup):
            raise urllib.error.URLError("unreachable")

        credit, cc.credit = cc.credit, failing
        try:
            status, said = self.run_main({"GH_TOKEN": "not-a-real-token"})
        finally:
            cc.credit = credit
        self.assertEqual(status, 0)
        self.assertIn("::warning::could not thank", said)


if __name__ == "__main__":
    unittest.main()
