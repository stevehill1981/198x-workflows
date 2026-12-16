"""Tests for raise_dependents.py. Run with: python3 -m unittest discover scripts"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import raise_dependents as rd

UPDATED = "- updated the following local packages:"


def entry(name: str, old: str, new: str, body: str) -> str:
    link = f"https://example.invalid/compare/{name}-v{old}...{name}-v{new}"
    return f"## [{new}]({link}) - 2026-12-16\n\n{body}\n"


class Versions(unittest.TestCase):
    def test_breaking_follows_cargo(self):
        for old, new, expected in [
            ("0.53.7", "0.53.8", False),
            ("0.53.7", "0.54.0", True),
            ("1.2.3", "1.3.0", False),
            ("1.2.3", "2.0.0", True),
            ("0.0.1", "0.0.2", True),
            ("0.9.0", "1.0.0", True),
            ("1.0.0-rc.1", "1.0.0", False),
        ]:
            with self.subTest(old=old, new=new):
                self.assertEqual(rd.is_breaking(old, new), expected)

    def test_next_breaking(self):
        self.assertEqual(rd.next_breaking("0.53.7"), "0.54.0")
        self.assertEqual(rd.next_breaking("1.2.3"), "2.0.0")
        self.assertEqual(rd.next_breaking("0.0.3"), "0.0.4")


class Text(unittest.TestCase):
    def test_only_the_packages_own_version_changes(self):
        text = (
            '[package]\nname = "a"\nversion = "0.1.1"\n\n[dependencies]\nb = "0.1.1"\n'
        )
        self.assertEqual(
            rd.set_package_version(text, "0.1.1", "0.2.0"),
            text.replace('version = "0.1.1"', 'version = "0.2.0"'),
        )

    def test_a_missing_version_is_a_problem(self):
        with self.assertRaises(rd.Problem):
            rd.set_package_version('[package]\nname = "a"\n', "0.1.1", "0.2.0")

    def test_requirements_on_the_path_crate_only(self):
        text = (
            'a = { path = "../a", version = "0.1.1" }\n'
            'alias = { package = "a", path = "../a", version = "=0.1.1" }\n'
            'a-b = { path = "../a-b", version = "0.1.1" }\n'
            'a = { version = "0.1.1" }\n'
        )
        self.assertEqual(
            rd.set_requirements(text, "a", "0.2.0"),
            'a = { path = "../a", version = "0.2.0" }\n'
            'alias = { package = "a", path = "../a", version = "=0.2.0" }\n'
            'a-b = { path = "../a-b", version = "0.1.1" }\n'
            'a = { version = "0.1.1" }\n',
        )

    def test_the_lockfiles_registry_copy_is_left_alone(self):
        local = '[[package]]\nname = "a"\nversion = "0.1.1"\n\n'
        registry = '[[package]]\nname = "a"\nversion = "0.1.1"\nsource = "registry"\n'
        self.assertEqual(
            rd.set_locked(local + registry, "a", "0.1.1", "0.2.0"),
            local.replace("0.1.1", "0.2.0") + registry,
        )

    def test_the_changelog_keeps_the_previous_version_and_older_entries(self):
        older = entry("a", "0.1.0", "0.1.1", f"{UPDATED} b")
        text = "# Changelog\n\n" + entry("a", "0.1.1", "0.1.2", f"{UPDATED} b")
        changed = rd.set_changelog(
            text + "\n" + older, "0.1.2", "0.2.0", {"b": "0.2.0"}
        )
        marked = UPDATED.replace("- ", "- [**breaking**] ", 1)
        self.assertEqual(
            changed,
            "# Changelog\n\n"
            + entry("a", "0.1.1", "0.2.0", f"{marked} b")
            + "\n"
            + older,
        )

    def test_an_entry_about_something_else_gains_the_reason(self):
        text = entry("a", "0.1.1", "0.1.2", "### Fixed\n\n- a typo")
        changed = rd.set_changelog(text, "0.1.2", "0.2.0", {"b": "0.2.0"})
        self.assertEqual(
            changed,
            entry(
                "a",
                "0.1.1",
                "0.2.0",
                "### Fixed\n\n- a typo\n\n### Dependencies\n\n"
                "- [**breaking**] moved to b 0.2.0",
            ),
        )

    def test_without_a_drafted_entry_the_changelog_is_unchanged(self):
        text = entry("a", "0.1.0", "0.1.1", "### Fixed\n\n- a typo")
        self.assertEqual(rd.set_changelog(text, "0.1.2", "0.2.0", {}), text)

    def test_the_pull_requests_text(self):
        body = (
            "* `b`: 0.1.0 -> 0.2.0 (⚠ API breaking changes)\n* `a`: 0.1.1 -> 0.1.2\n"
            "* `a-b`: 0.1.1 -> 0.1.2\n\n" + entry("a", "0.1.1", "0.1.2", "x")
        )
        self.assertEqual(
            rd.correct_body(body, {"a": ("0.1.2", "0.2.0")}),
            "* `b`: 0.1.0 -> 0.2.0 (⚠ API breaking changes)\n"
            "* `a`: 0.1.1 -> 0.2.0 (raised: breaking dependency)\n"
            "* `a-b`: 0.1.1 -> 0.1.2\n\n" + entry("a", "0.1.1", "0.2.0", "x"),
        )


class ReleaseTest(unittest.TestCase):
    """base <- mid <- top, as release-plz leaves them, read through cargo."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        Path("Cargo.toml").write_text(
            '[workspace]\nresolver = "2"\nmembers = ["crates/*"]\n\n'
            '[workspace.package]\nversion = "0.1.0"\n'
        )

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], check=True, capture_output=True)

    def crate(self, name, version, deps=(), extra="", table="dependencies", log=None):
        folder = Path("crates", name)
        (folder / "src").mkdir(parents=True, exist_ok=True)
        (folder / "src/lib.rs").touch()
        line = version if version.startswith("version.") else f'version = "{version}"'
        needs = "".join(
            f'{d} = {{ path = "../{d}", version = "{v}" }}\n' for d, v in deps
        )
        (folder / "Cargo.toml").write_text(
            f'[package]\nname = "{name}"\n{line}\nedition = "2021"\n{extra}\n'
            f"[{table}]\n{needs}"
        )
        if log:
            (folder / "CHANGELOG.md").write_text("# Changelog\n\n" + log)

    def commit(self) -> None:
        subprocess.run(["cargo", "generate-lockfile", "--offline", "-q"], check=True)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "state")

    def release(self) -> tuple[dict, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            raised = rd.raise_dependents("HEAD~1")
        return raised, out.getvalue()

    def versions(self) -> dict[str, str]:
        # --locked: fails if the lockfile no longer matches the manifests.
        subprocess.run(
            ["cargo", "metadata", "--locked", "--offline", "--format-version", "1"],
            check=True,
            capture_output=True,
        )
        return {name: p["version"] for name, p in rd.workspace()[1].items()}

    def test_raises_the_whole_chain(self):
        self.crate("base", "0.1.0")
        self.crate("mid", "0.1.0", [("base", "0.1.0")])
        self.crate("top", "0.1.0", [("mid", "0.1.0")])
        self.commit()
        self.crate("base", "0.2.0")
        self.crate(
            "mid",
            "0.1.1",
            [("base", "0.2.0")],
            log=entry("mid", "0.1.0", "0.1.1", f"{UPDATED} base"),
        )
        self.crate("top", "0.1.1", [("mid", "0.1.1")])
        self.commit()
        raised, said = self.release()
        self.assertEqual(raised, {"mid": ("0.1.1", "0.2.0"), "top": ("0.1.1", "0.2.0")})
        self.assertEqual(
            self.versions(), {"base": "0.2.0", "mid": "0.2.0", "top": "0.2.0"}
        )
        self.assertIn('version = "0.2.0"', Path("crates/top/Cargo.toml").read_text())
        self.assertIn("## [0.2.0]", Path("crates/mid/CHANGELOG.md").read_text())
        self.assertIn("top: 0.1.1 -> 0.2.0, because it depends on mid 0.2.0", said)
        self.assertEqual(self.release()[0], {}, "a second run changes nothing")

    def unchanged(self) -> str:
        self.commit()
        raised, said = self.release()
        self.assertEqual(raised, {})
        self.assertEqual(rd.run("git", "status", "--porcelain"), "")
        return said

    def test_a_compatible_release_changes_nothing(self):
        self.crate("base", "0.1.0")
        self.crate("mid", "0.1.0", [("base", "0.1.0")])
        self.commit()
        self.crate("base", "0.1.1")
        self.crate("mid", "0.1.1", [("base", "0.1.1")])
        self.unchanged()

    def test_a_version_already_breaking_is_kept(self):
        self.crate("base", "0.1.0")
        self.crate("mid", "0.1.0", [("base", "0.1.0")])
        self.commit()
        self.crate("base", "0.2.0")
        self.crate("mid", "0.2.0", [("base", "0.2.0")])
        self.unchanged()

    def test_development_dependencies_and_unpublished_crates_are_left(self):
        self.crate("base", "0.1.0")
        self.crate("tested", "0.1.0", [("base", "0.1.0")], table="dev-dependencies")
        self.crate("private", "0.1.0", [("base", "0.1.0")], "publish = false\n")
        self.commit()
        self.crate("base", "0.2.0")
        self.crate("tested", "0.1.1", [("base", "0.2.0")], table="dev-dependencies")
        self.crate("private", "0.1.1", [("base", "0.2.0")], "publish = false\n")
        self.unchanged()

    def test_a_shared_workspace_version_is_reported_not_raised(self):
        self.crate("base", "0.1.0")
        self.crate("mid", "version.workspace = true", [("base", "0.1.0")])
        self.commit()
        root = Path("Cargo.toml")
        root.write_text(root.read_text().replace("0.1.0", "0.1.1"))
        self.crate("base", "0.2.0")
        self.crate("mid", "version.workspace = true", [("base", "0.2.0")])
        self.assertIn("::warning::mid depends on", self.unchanged())

    def test_a_requirement_it_cannot_rewrite_stops_the_release(self):
        self.crate("base", "0.1.0")
        self.crate("mid", "0.1.0", [("base", "0.1.0")])
        self.crate("top", "0.1.0")
        self.commit()
        self.crate("base", "0.2.0")
        self.crate("mid", "0.1.1", [("base", "0.2.0")])
        self.crate("top", "0.1.1")
        with Path("crates/top/Cargo.toml").open("a") as manifest:
            manifest.write('[dependencies.mid]\npath = "../mid"\nversion = "0.1.1"\n')
        self.commit()
        with self.assertRaises(rd.Problem):
            self.release()


if __name__ == "__main__":
    unittest.main()
