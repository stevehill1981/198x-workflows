#!/usr/bin/env python3
"""Exercise the release workflow's Homebrew loop without publishing anything."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/binary-release.yml"


def publisher() -> str:
    """Read the named job; fail if its workflow shape changes."""
    return (
        WORKFLOW.read_text()
        .split("  publish-homebrew-formula:\n", 1)[1]
        .split("\n  announce:", 1)[0]
    )


def commit_script() -> str:
    block = publisher().split("      - name: Commit formula files\n", 1)[1]
    script = block.split("        run: |\n", 1)[1]
    return textwrap.dedent(script)


class HomebrewReleaseTest(unittest.TestCase):
    def run_publisher(
        self,
        plan: dict[str, object] | None,
        formulae: dict[str, str] | None = None,
        last_intel_mac: str = "",
        http_status: str = "200",
    ) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory(prefix="emu-homebrew-test-") as temp:
            directory = Path(temp)
            (directory / "Formula").mkdir()
            if plan is not None:
                (directory / "Formula/plan-dist-manifest.json").write_text(
                    json.dumps(plan)
                )
            for name, text in (formulae or {}).items():
                (directory / "Formula" / name).write_text(text)
            # Functions keep the stubs ahead of Homebrew's own PATH changes.
            stubs = """
            git() { printf '%s\\n' "git $*" >> "$COMMAND_LOG"; }
            brew() { printf '%s\\n' "brew $*" >> "$COMMAND_LOG"; }
            curl() { printf '%s\\n' "curl ${!#}" >> "$COMMAND_LOG"; printf '%s' "$HTTP_STATUS"; }
            """
            log = directory / "commands.log"
            result = subprocess.run(
                ["/bin/bash", "-e", "-c", stubs + commit_script()],
                cwd=directory,
                env={
                    "PATH": os.environ["PATH"],
                    "COMMAND_LOG": str(log),
                    "LAST_INTEL_MAC": last_intel_mac,
                    "HTTP_STATUS": http_status,
                    "GITHUB_USER": "test",
                    "GITHUB_EMAIL": "test@example.invalid",
                },
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.published = {
                path.name: path.read_text() for path in directory.glob("Formula/*.rb")
            }
            return (
                result.returncode,
                log.read_text().splitlines() if log.exists() else [],
            )

    def test_plan_is_not_exported_into_every_process(self) -> None:
        self.assertIsNone(re.search(r"^\s+PLAN:", publisher(), re.MULTILINE))

    def test_oversized_plan_publishes_only_its_formulae(self) -> None:
        plan = {
            "description": "x" * 250_000,
            "releases": [
                {"app_version": "0.32.1", "artifacts": ["spectrum.rb", "spectrum.tgz"]},
                {"app_version": "0.32.1", "artifacts": ["amiga.rb"]},
                {"app_version": "9.9.9", "artifacts": ["source.tar.gz"]},
            ],
        }
        status, commands = self.run_publisher(plan)
        self.assertEqual(status, 0)
        self.assertEqual(
            [line for line in commands if line.startswith("git add ")],
            ["git add Formula/spectrum.rb", "git add Formula/amiga.rb"],
        )
        self.assertEqual(
            [line for line in commands if line.startswith("git commit ")],
            ["git commit -m spectrum 0.32.1", "git commit -m amiga 0.32.1"],
        )
        self.assertEqual(commands.count("git push"), 1)

    PLAN = {"releases": [{"app_version": "0.72.0", "artifacts": ["emu198x-nes.rb"]}]}
    RELEASES = "https://github.com/emu198x/emu198x/releases"
    FORMULA = f"""class Emu198xNes < Formula
  version "0.72.0"
  if OS.mac? && Hardware::CPU.arm?
    url "{RELEASES}/download/v0.72.0/emu198x-nes-aarch64-apple-darwin.tar.gz"
  end
  license "GPL-2.0-or-later"
end
"""

    def notice(self, url: str, because: str) -> str:
        return self.FORMULA.replace(
            '  license "GPL-2.0-or-later"\n',
            f"""  license "GPL-2.0-or-later"
  if OS.mac? && Hardware::CPU.intel?
    url "{url}"
    disable! date: "2026-12-24", because: "{because}"
  end
""",
        )

    def test_an_intel_mac_is_sent_to_the_last_version_built_for_it(self) -> None:
        status, commands = self.run_publisher(
            self.PLAN, {"emu198x-nes.rb": self.FORMULA}, "0.71.0"
        )
        self.assertEqual(status, 0)
        last = f"{self.RELEASES}/download/v0.71.0/emu198x-nes-x86_64-apple-darwin.tar.gz"
        self.assertIn(f"curl {last}", commands)
        self.assertEqual(
            self.published["emu198x-nes.rb"],
            self.notice(
                last,
                "no longer supports Intel Macs. The last version that does is "
                f"0.71.0: {self.RELEASES}/tag/v0.71.0",
            ),
        )

    def test_a_machine_that_never_had_an_intel_package_says_only_no(self) -> None:
        status, _ = self.run_publisher(
            self.PLAN, {"emu198x-nes.rb": self.FORMULA}, "0.71.0", "404"
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            self.published["emu198x-nes.rb"],
            self.notice(
                f"{self.RELEASES}/download/v0.72.0/emu198x-nes-aarch64-apple-darwin.tar.gz",
                "does not support Intel Macs",
            ),
        )

    def test_an_unclear_answer_publishes_nothing(self) -> None:
        for answer in ("000", "503"):
            with self.subTest(answer=answer):
                status, commands = self.run_publisher(
                    self.PLAN, {"emu198x-nes.rb": self.FORMULA}, "0.71.0", answer
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(any(line.startswith("git add") for line in commands))

    def test_formulae_are_untouched_while_intel_macs_are_supported(self) -> None:
        both = self.FORMULA.replace("aarch64", "x86_64")
        for text, last in ((self.FORMULA, ""), (both, "0.71.0")):
            with self.subTest(last=last):
                status, commands = self.run_publisher(
                    self.PLAN, {"emu198x-nes.rb": text}, last
                )
                self.assertEqual(status, 0)
                self.assertEqual(self.published["emu198x-nes.rb"], text)
                self.assertFalse(any(line.startswith("curl") for line in commands))

    def test_missing_or_empty_plan_cannot_report_publication(self) -> None:
        for plan in (None, {"releases": []}):
            with self.subTest(plan=plan):
                status, commands = self.run_publisher(plan)
                self.assertNotEqual(status, 0)
                self.assertFalse(any(line.startswith("git ") for line in commands))


if __name__ == "__main__":
    unittest.main()
