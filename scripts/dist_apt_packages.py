#!/usr/bin/env python3
"""Print the apt packages dist's Linux release builds need, one line.

They are the keys of `[workspace.metadata.dist.dependencies.apt]` in the
workspace `Cargo.toml`. The release job installs them with
`release_apt_install.sh` rather than dist's own unbounded
`packages_install` command (emu198x's scripts/check-workflow-apt.py).

It reads the Cargo.toml in the working directory, which is the calling
repository's checkout.
"""

import tomllib
from pathlib import Path

manifest = tomllib.loads(Path("Cargo.toml").read_text())
packages = manifest["workspace"]["metadata"]["dist"]["dependencies"]["apt"]
print(" ".join(sorted(packages)))
