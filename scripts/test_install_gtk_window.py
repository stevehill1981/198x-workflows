#!/usr/bin/env python3
"""install_gtk_window.sh: what each target gets, and the protocol check.

Cargo is a stub that writes the window it was asked for, so the tests need
neither GTK nor the network. The sources it would have fetched are laid out in
a registry of the tests' own.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("install_gtk_window.sh")
LINUX = "x86_64-unknown-linux-gnu"
CARGO = """#!/usr/bin/env bash
echo "$*" >> "$CARGO_LOG"
if [ "$1" = install ]; then
  mkdir -p target/gtk-window/install/bin
  echo window > target/gtk-window/install/bin/emu198x-gtk-window
fi
"""


def lock(ui: str) -> str:
    return (
        "version = 4\n\n"
        '[[package]]\nname = "emu198x-shell"\nversion = "0.1.0"\n\n'
        f'[[package]]\nname = "emu198x-ui"\nversion = "{ui}"\n'
    )


class InstallGtkWindow(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.log = root / "cargo.log"
        self.log.write_text("")
        stub = root / "bin" / "cargo"
        stub.parent.mkdir()
        stub.write_text(CARGO)
        stub.chmod(0o755)
        self.sources = root / "cargo-home/registry/src/index"
        self.env = {
            "PATH": f"{stub.parent}:{os.environ['PATH']}",
            "CARGO_HOME": str(root / "cargo-home"),
            "CARGO_LOG": str(self.log),
        }
        self.ui("0.1.0", 2)
        self.ui("0.2.0", 3)
        window = self.sources / "emu198x-gtk-window-1.0.0"
        window.mkdir(parents=True)
        (window / "Cargo.lock").write_text(lock("0.1.0"))

    def ui(self, version: str, protocol: int) -> None:
        source = self.sources / f"emu198x-ui-{version}/src"
        source.mkdir(parents=True)
        (source / "window_protocol.rs").write_text(
            f"pub const PROTOCOL_VERSION: u32 = {protocol};\n"
        )

    def install(self, ui: str, target: str = LINUX) -> subprocess.CompletedProcess[str]:
        (self.repo / "Cargo.lock").write_text(lock(ui))
        return subprocess.run(
            ["bash", str(SCRIPT), "1.0.0", target],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def packed(self) -> list[str]:
        return os.listdir(self.repo / "target/gtk-window/libexec")

    def test_linux_gets_the_pinned_window(self) -> None:
        result = self.install("0.1.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.packed(), ["emu198x-gtk-window"])
        self.assertIn("emu198x-gtk-window@1.0.0", self.log.read_text())
        self.assertIn(f"--target {LINUX}", self.log.read_text())

    def test_a_window_with_another_protocol_fails(self) -> None:
        result = self.install("0.2.0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("speak window protocol '3'", result.stderr)
        self.assertIn("speaks '2'", result.stderr)

    def test_a_repository_that_locks_no_ui_fails(self) -> None:
        (self.sources / "emu198x-ui-/src").mkdir(parents=True)
        (self.repo / "Cargo.lock").write_text("version = 4\n")
        self.assertNotEqual(self.install("").returncode, 0)

    def test_other_targets_get_an_empty_directory(self) -> None:
        for target in ("aarch64-apple-darwin", "x86_64-pc-windows-msvc"):
            with self.subTest(target=target):
                self.assertEqual(self.install("0.1.0", target).returncode, 0)
                self.assertEqual(self.packed(), [])
        self.assertEqual(self.log.read_text(), "")

    def test_a_window_from_an_earlier_build_is_cleared(self) -> None:
        self.assertEqual(self.install("0.1.0").returncode, 0)
        self.assertEqual(self.install("0.1.0", "aarch64-apple-darwin").returncode, 0)
        self.assertEqual(self.packed(), [])


if __name__ == "__main__":
    unittest.main()
