"""Tests for changelog_fragments.py. Run with: python3 -m unittest discover scripts"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import changelog_fragments as cf

DRAFT = """# Changelog

## [0.2.0](https://example.invalid/compare/v0.1.0...v0.2.0) - 2026-12-02

### Added

- *(lower)* a commit subject, as release-plz drafts it

## [0.1.0](https://example.invalid/releases/v0.1.0) - 2026-11-01

The first release.
"""

PREVIOUS = """# Changelog

## [0.1.0](https://example.invalid/releases/v0.1.0) - 2026-11-01

The first release.
"""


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

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, subject: str, files: dict[str, str] | None = None) -> str:
        for name, text in (files or {}).items():
            self.write(name, text)
        self.run("add", "-A")
        self.run("commit", "-q", "--allow-empty", "-m", subject)
        return self.run("rev-parse", "HEAD").strip()


class InRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cwd = os.getcwd()
        self.repo = Repo(Path(self._tmp.name))
        os.chdir(self._tmp.name)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()


class ProblemsTest(InRepo):
    def setUp(self):
        super().setUp()
        self.repo.write("CHANGELOG.md", PREVIOUS)

    def problems(self, name: str, text: str) -> list[str]:
        return cf.problems(Path("changelog.d") / name, text)

    def test_a_bullet_in_a_section_is_well_formed(self):
        self.assertEqual(
            self.problems("99.fixed.md", "- **A fix.** It works now.\n"), []
        )

    def test_a_summary_is_paragraphs(self):
        self.assertEqual(self.problems("99.summary.md", "One paragraph.\n"), [])
        self.assertTrue(self.problems("99.summary.md", "- not a paragraph\n"))

    def test_a_section_fragment_must_be_bullets(self):
        self.assertTrue(self.problems("99.added.md", "A paragraph.\n"))

    def test_an_unknown_section_or_name_is_refused(self):
        self.assertTrue(self.problems("99.other.md", "- x\n"))
        self.assertTrue(self.problems("fixed.md", "- x\n"))

    def test_empty_and_headed_fragments_are_refused(self):
        self.assertTrue(self.problems("99.fixed.md", "\n\n"))
        self.assertTrue(self.problems("99.fixed.md", "### Fixed\n\n- x\n"))

    def test_a_fragment_needs_a_changelog_beside_its_folder(self):
        found = cf.problems(Path("elsewhere/changelog.d/99.fixed.md"), "- x\n")
        self.assertTrue(any("no CHANGELOG.md" in p for p in found))


class ReleasingTest(unittest.TestCase):
    def test_family_release_commits(self):
        for subject in ["feat: x", "fix(lower): x", "perf: x", "revert: x", "feat!: x"]:
            self.assertTrue(cf.releasing(subject), subject)
        for subject in [
            "feat(ci): x",
            "fix(release): x",
            "docs: x",
            "chore(deps): x",
            "test: x",
        ]:
            self.assertFalse(cf.releasing(subject), subject)


class PullRequestTest(InRepo):
    def setUp(self):
        super().setUp()
        self.base = self.repo.commit("chore: start", {"CHANGELOG.md": PREVIOUS})

    def test_a_releasing_commit_needs_a_fragment(self):
        self.repo.commit("fix: mend it", {"src/a": "1"})
        self.assertTrue(cf.pull_request(self.base))

    def test_a_fragment_satisfies_it(self):
        self.repo.commit(
            "fix: mend it", {"src/a": "1", "changelog.d/7.fixed.md": "- Mended.\n"}
        )
        self.assertEqual(cf.pull_request(self.base), [])

    def test_a_pull_request_that_does_not_release_needs_none(self):
        self.repo.commit("docs: explain it", {"README.md": "x"})
        self.assertEqual(cf.pull_request(self.base), [])

    def test_a_bad_fragment_fails_even_without_a_release(self):
        self.repo.commit(
            "docs: explain it", {"changelog.d/7.fixed.md": "Not a bullet.\n"}
        )
        self.assertTrue(cf.pull_request(self.base))


class AssembleTest(InRepo):
    def setUp(self):
        super().setUp()
        self.repo.commit("chore: start", {"CHANGELOG.md": PREVIOUS})
        # Two pull requests land on main, the later one first by name.
        self.repo.commit(
            "fix: b",
            {"changelog.d/b-later.fixed.md": "- Second fix.\n"},
        )
        self.repo.commit(
            "feat: a",
            {
                "changelog.d/a-later.fixed.md": "- Third fix.\n",
                "changelog.d/a.added.md": "- **New thing.** Does a thing.\n",
                "changelog.d/a.summary.md": "This release adds a thing.\n",
                "changelog.d/README.md": "How to write one.\n",
            },
        )
        self.main = self.repo.run("rev-parse", "HEAD").strip()
        # release-plz's branch: its draft entry on top of main.
        self.repo.run("checkout", "-q", "-b", "release")
        self.repo.commit("chore: release v0.2.0", {"CHANGELOG.md": DRAFT})

    def test_the_new_entry_is_written_from_fragments_in_order(self):
        self.assertEqual(cf.assemble(self.main), [])
        text = Path("CHANGELOG.md").read_text(encoding="utf-8")
        self.assertEqual(
            text,
            """# Changelog

## [0.2.0](https://example.invalid/compare/v0.1.0...v0.2.0) - 2026-12-02

This release adds a thing.

### Added

- **New thing.** Does a thing.

### Fixed

- Second fix.
- Third fix.

## [0.1.0](https://example.invalid/releases/v0.1.0) - 2026-11-01

The first release.
""",
        )

    def test_the_fragments_are_deleted_and_the_readme_kept(self):
        cf.assemble(self.main)
        self.assertEqual(
            sorted(p.name for p in Path("changelog.d").iterdir()), ["README.md"]
        )

    def test_assembling_twice_changes_nothing_more(self):
        cf.assemble(self.main)
        once = Path("CHANGELOG.md").read_text(encoding="utf-8")
        cf.assemble(self.main)
        self.assertEqual(Path("CHANGELOG.md").read_text(encoding="utf-8"), once)

    def test_fragments_wait_while_there_is_no_new_entry(self):
        self.repo.run("checkout", "-q", "main")
        self.assertEqual(cf.assemble(self.main), [])
        self.assertEqual(Path("CHANGELOG.md").read_text(encoding="utf-8"), PREVIOUS)
        fragments = [p for p in Path("changelog.d").iterdir() if cf.is_fragment(p)]
        self.assertEqual(len(fragments), 4)

    def test_a_bad_fragment_stops_its_changelog(self):
        self.repo.commit("fix: c", {"changelog.d/c.fixed.md": "Not a bullet.\n"})
        self.assertTrue(cf.assemble(self.main))
        self.assertEqual(Path("CHANGELOG.md").read_text(encoding="utf-8"), DRAFT)


class UnreleasedTest(InRepo):
    """release-plz keeps a `## [Unreleased]` heading above the entries, as
    Keep a Changelog does; it is never the new entry."""

    def test_the_versioned_entry_below_unreleased_is_written(self):
        unreleased = "# Changelog\n\n## [Unreleased]\n\n"
        self.repo.commit(
            "chore: start",
            {"CHANGELOG.md": PREVIOUS.replace("# Changelog\n\n", unreleased)},
        )
        self.repo.commit("fix: a", {"changelog.d/a.fixed.md": "- Fixed.\n"})
        main = self.repo.run("rev-parse", "HEAD").strip()
        self.repo.run("checkout", "-q", "-b", "release")
        self.repo.commit(
            "chore: release v0.2.0",
            {"CHANGELOG.md": DRAFT.replace("# Changelog\n\n", unreleased)},
        )
        self.assertEqual(cf.assemble(main), [])
        text = Path("CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## [Unreleased]\n\n## [0.2.0]", text)
        self.assertIn("### Fixed\n\n- Fixed.\n\n## [0.1.0]", text)
        self.assertNotIn("a commit subject", text)


class ReleaseCheckTest(InRepo):
    def setUp(self):
        super().setUp()
        self.repo.commit("chore: start", {"CHANGELOG.md": PREVIOUS})
        self.repo.commit("fix: a", {"changelog.d/a.fixed.md": "- Fixed.\n"})
        self.main = self.repo.run("rev-parse", "HEAD").strip()
        self.repo.run("checkout", "-q", "-b", "release")
        self.repo.commit("chore: release v0.2.0", {"CHANGELOG.md": DRAFT})

    def test_a_draft_entry_fails(self):
        self.assertTrue(cf.release_check(self.main))

    def test_an_assembled_entry_passes(self):
        cf.assemble(self.main)
        self.repo.commit("docs(changelog): assemble the release notes")
        self.assertEqual(cf.release_check(self.main), [])


if __name__ == "__main__":
    unittest.main()
