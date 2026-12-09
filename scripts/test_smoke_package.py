"""Exercise smoke_package.sh's two caller-controlled checks, on and off.

The script asks `uname` and `readelf` about the GTK window, so the tests put
stand-ins for both first on PATH. That makes them run the same on any host.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("smoke_package.sh")
PACKAGE = "app-cli"


class SmokePackageTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="smoke-package-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / "prefix/bin"
        self.bin.mkdir(parents=True)
        self.fixtures = self.root / "fixtures"
        self.fixtures.mkdir()
        self.write_executable(self.bin / PACKAGE, "echo usage\n")
        self.window = self.root / "prefix/share" / PACKAGE / "libexec/app-gtk-window"
        self.tools = self.root / "tools"
        self.tools.mkdir()
        self.write_executable(self.tools / "uname", "echo Linux\n")
        self.links_gtk = True
        self.set_readelf(links_gtk=True)
        self.marker = self.root / "exercise-ran.txt"
        self.exercise = self.root / "exercise.sh"
        self.exercise.write_text(f'echo "$@" > "{self.marker}"\n')

    @staticmethod
    def write_executable(path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def set_readelf(self, links_gtk: bool) -> None:
        line = " 0x01 (NEEDED) Shared library: [libgtk-4.so.1]" if links_gtk else ""
        self.write_executable(self.tools / "readelf", f"echo '{line}'\n")

    def smoke(self, package: str = PACKAGE, **env: str) -> subprocess.CompletedProcess[str]:
        environment = {
            "PATH": f"{self.tools}{os.pathsep}{os.environ['PATH']}",
            "PACKAGE_PREFIX": "app-",
            **env,
        }
        return subprocess.run(
            ["bash", str(SCRIPT), package, str(self.bin), str(self.fixtures)],
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_a_caller_that_passes_nothing_runs_only_the_help_check(self) -> None:
        # No GTK window anywhere and no exercise: nothing suite-specific runs.
        result = self.smoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.fixtures / f"{PACKAGE}-smoke/help.txt").is_file())
        self.assertFalse(self.marker.exists())

    def test_the_default_prefix_is_still_the_suites(self) -> None:
        self.write_executable(self.bin / "emu198x-nes", "echo usage\n")
        environment = {"PATH": os.environ["PATH"]}
        result = subprocess.run(
            ["bash", str(SCRIPT), "emu198x-nes", str(self.bin), str(self.fixtures)],
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_package_without_the_prefix_is_rejected(self) -> None:
        self.write_executable(self.bin / "other-cli", "echo usage\n")
        result = self.smoke("other-cli")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unexpected package: other-cli", result.stderr)

    def test_gtk_window_check_off_ignores_a_missing_window(self) -> None:
        self.assertFalse(self.window.exists())
        self.assertEqual(self.smoke(PACKAGE_GTK_WINDOW="").returncode, 0)

    def test_gtk_window_check_on_fails_when_the_window_is_missing(self) -> None:
        result = self.smoke(PACKAGE_GTK_WINDOW="app-gtk-window")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{PACKAGE}: no GTK window at", result.stderr)

    def test_gtk_window_check_on_passes_a_window_that_links_gtk_4(self) -> None:
        self.write_executable(self.window, "")
        result = self.smoke(PACKAGE_GTK_WINDOW="app-gtk-window")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_gtk_window_check_on_fails_a_window_that_does_not_link_gtk_4(self) -> None:
        self.write_executable(self.window, "")
        self.set_readelf(links_gtk=False)
        result = self.smoke(PACKAGE_GTK_WINDOW="app-gtk-window")
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not link GTK 4", result.stderr)

    def test_gtk_window_check_on_names_the_window_the_caller_gave(self) -> None:
        self.write_executable(self.window.with_name("another-window"), "")
        self.assertEqual(self.smoke(PACKAGE_GTK_WINDOW="another-window").returncode, 0)
        self.assertEqual(self.smoke(PACKAGE_GTK_WINDOW="app-gtk-window").returncode, 1)

    def test_gtk_window_check_is_skipped_off_linux(self) -> None:
        self.write_executable(self.tools / "uname", "echo Darwin\n")
        self.assertEqual(self.smoke(PACKAGE_GTK_WINDOW="app-gtk-window").returncode, 0)

    def test_exercise_off_runs_nothing(self) -> None:
        self.assertEqual(self.smoke(PACKAGE_EXERCISE="").returncode, 0)
        self.assertFalse(self.marker.exists())

    def test_exercise_on_runs_once_per_package_with_its_arguments(self) -> None:
        result = self.smoke(PACKAGE_EXERCISE=str(self.exercise))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.marker.read_text().split(),
            [PACKAGE, str(self.bin), str(self.fixtures / f"{PACKAGE}-smoke")],
        )

    def test_exercise_on_fails_when_the_exercise_fails(self) -> None:
        self.exercise.write_text("exit 3\n")
        result = self.smoke(PACKAGE_EXERCISE=str(self.exercise))
        self.assertNotEqual(result.returncode, 0)

    def test_exercise_on_fails_when_the_script_is_missing(self) -> None:
        result = self.smoke(PACKAGE_EXERCISE=str(self.root / "absent.sh"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("PACKAGE_EXERCISE: no script at", result.stderr)

    def test_exercise_runs_after_the_other_checks(self) -> None:
        # A failed GTK check stops the run before the caller's exercise.
        result = self.smoke(
            PACKAGE_GTK_WINDOW="app-gtk-window", PACKAGE_EXERCISE=str(self.exercise)
        )
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
