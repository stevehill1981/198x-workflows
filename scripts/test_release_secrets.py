#!/usr/bin/env python3
"""binary-release.yml's secrets check, run as the workflow writes it."""

import os
import subprocess
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/binary-release.yml"
NAMES = (
    "CODESIGN_CERTIFICATE",
    "CODESIGN_CERTIFICATE_PASSWORD",
    "CODESIGN_IDENTITY",
    "NOTARYTOOL_KEY",
    "NOTARYTOOL_KEY_ID",
    "NOTARYTOOL_ISSUER",
    "HOMEBREW_TAP_TOKEN",
)


class ReleaseSecrets(unittest.TestCase):
    def setUp(self) -> None:
        plan = WORKFLOW.read_text().split("\n  plan:\n")[1].split("\n  build-local-artifacts:\n")[0]
        self.step = plan.split("      - name: Check the release secrets\n")[1].split("\n      - ")[0]
        self.script = textwrap.dedent(self.step.split("        run: |\n")[1])

    def run_check(self, **values: str) -> subprocess.CompletedProcess:
        # GitHub passes a secret the repository can't read as an empty string.
        env = {name: values.get(name, "") for name in NAMES}
        return subprocess.run(
            ["bash", "-c", self.script],
            env={"PATH": os.environ["PATH"], **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_every_secret_present_passes(self) -> None:
        result = self.run_check(**{name: "value" for name in NAMES})
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_each_missing_secret_fails_and_is_named(self) -> None:
        for absent in NAMES:
            with self.subTest(absent=absent):
                result = self.run_check(**{n: "value" for n in NAMES if n != absent})
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"secrets: {absent}. ", result.stdout)

    def test_none_readable_fails(self) -> None:
        self.assertEqual(self.run_check().returncode, 1)

    def test_the_step_is_given_every_secret_it_checks(self) -> None:
        for name in NAMES:
            self.assertIn(f"          {name}: ${{{{ secrets.{name} }}}}\n", self.step)
        self.assertIn("inputs.require-release-secrets && github.event_name != 'pull_request'", self.step)


if __name__ == "__main__":
    unittest.main()
