#!/usr/bin/env python3
"""third_party_notices.py: which notice each library gets, and what is missing."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("third_party_notices.py")
CARGO = """#!/usr/bin/env bash
if [ "$1" = tree ]; then cat "$STUB/tree"; else cat "$STUB/metadata"; fi
"""


class ThirdPartyNotices(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        stub = self.root / "bin" / "cargo"
        stub.parent.mkdir()
        stub.write_text(CARGO)
        stub.chmod(0o755)
        self.packages: list[dict[str, str | None]] = []
        self.locale: dict[str, str] = {}

    def package(self, name: str, files: dict[str, str], **fields: str | None) -> None:
        folder = self.root / name
        folder.mkdir()
        for file, text in files.items():
            (folder / file).write_text(text)
        self.packages.append(
            {
                "name": name,
                "version": "1.0.0",
                "license": "MIT",
                "repository": f"https://example.com/{name}",
                "source": "registry",
                "manifest_path": str(folder / "Cargo.toml"),
                **fields,
            }
        )

    def write(self, linked: list[str]) -> subprocess.CompletedProcess[str]:
        (self.root / "tree").write_text("".join(f"{name} v1.0.0\n" for name in linked))
        (self.root / "metadata").write_text(
            json.dumps({"packages": self.packages}, ensure_ascii=False), encoding="utf-8"
        )
        self.output = self.root / "out/notices.txt"
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--target", "any", "--output", str(self.output)],
            cwd=self.root,
            env={
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "STUB": str(self.root),
                **self.locale,
            },
            capture_output=True,
            text=True,
        )

    def test_a_linked_library_is_listed_with_its_notice(self) -> None:
        self.package("used", {"LICENSE": "Copyright A. Author"})
        self.package("unused", {"LICENSE": "Copyright B. Author"})
        result = self.write(["used"])
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.output.read_text()
        self.assertIn("used 1.0.0 (MIT)", text)
        self.assertIn("Copyright A. Author", text)
        self.assertNotIn("Copyright B. Author", text)

    def test_mit_is_taken_when_there_is_a_choice(self) -> None:
        self.package(
            "both",
            {"LICENSE-MIT": "the MIT text", "LICENSE-APACHE": "the Apache text"},
            license="MIT OR Apache-2.0",
        )
        self.assertEqual(self.write(["both"]).returncode, 0)
        text = self.output.read_text()
        self.assertIn("the MIT text", text)
        self.assertNotIn("the Apache text", text)

    def test_a_library_without_a_notice_fails(self) -> None:
        self.package("bare", {})
        result = self.write(["bare"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("bare 1.0.0 (MIT)", result.stderr)
        self.assertFalse(self.output.exists())

    def test_a_kept_notice_stands_in_for_one_left_out(self) -> None:
        self.package("objc2", {}, repository="https://github.com/madsmtm/objc2")
        self.assertEqual(self.write(["objc2"]).returncode, 0)
        self.assertIn("objc2 1.0.0 (MIT)", self.output.read_text())

    def test_a_linked_library_that_cargo_does_not_describe_fails(self) -> None:
        self.package("used", {"LICENSE": "Copyright A. Author"})
        result = self.write(["used", "optional"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("optional v1.0.0", result.stderr)

    def test_cargos_output_is_read_as_utf_8(self) -> None:
        # As on Windows, where Python otherwise uses the system's code page.
        self.package("used", {"LICENSE": "Copyright A. Author"}, authors="Zo\u00eb \u0141")
        self.locale = {"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}
        self.assertEqual(self.write(["used"]).returncode, 0)

    def test_the_familys_own_packages_are_not_listed(self) -> None:
        self.package("emu198x-shell", {})
        self.package("workspace-member", {}, source=None)
        self.assertEqual(self.write(["emu198x-shell", "workspace-member"]).returncode, 0)
        self.assertNotIn("emu198x-shell", self.output.read_text())


if __name__ == "__main__":
    unittest.main()
