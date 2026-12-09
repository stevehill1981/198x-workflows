"""Check the apt package list is read from the calling repository's Cargo.toml."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("dist_apt_packages.py")


class DistAptPackagesTest(unittest.TestCase):
    def test_prints_sorted_package_names_from_the_working_directory(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dist-apt-packages-") as temporary:
            Path(temporary, "Cargo.toml").write_text(
                "[workspace.metadata.dist.dependencies.apt]\n"
                'pkg-config = { version = "*", stage = ["build"] }\n'
                'libasound2-dev = { version = "*", stage = ["build"] }\n'
            )
            result = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=temporary,
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
        self.assertEqual(result.stdout, "libasound2-dev pkg-config\n")


if __name__ == "__main__":
    unittest.main()
