#!/usr/bin/env bash
# Write the licence notices that every release archive includes.
#
# usage: write_notices.sh TARGET [GTK_WINDOW_VERSION]
#
# Run from the calling repository's checkout, after install_gtk_window.sh. The
# caller lists target/notices/THIRD-PARTY-NOTICES.txt in its dist `include`.
set -euo pipefail

target=${1:?usage: write_notices.sh TARGET [GTK_WINDOW_VERSION]}
window=${2:-}
scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

notices=(--target "$target" --extra "$scripts/notices/program.txt"
  --output target/notices/THIRD-PARTY-NOTICES.txt)
if [ -n "$window" ] && [ -x target/gtk-window/libexec/emu198x-gtk-window ]; then
  # The window is a program of its own, with its own libraries.
  manifest=$(echo "${CARGO_HOME:-$HOME/.cargo}"/registry/src/*/"emu198x-gtk-window-$window/Cargo.toml")
  notices+=(--manifest "$manifest")
fi
python3 "$scripts/third_party_notices.py" "${notices[@]}"
