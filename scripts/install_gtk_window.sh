#!/usr/bin/env bash
# Put the GTK window where dist packs it from, for a release target.
#
# usage: install_gtk_window.sh VERSION TARGET
#
# Run from the calling repository's checkout. Every archive includes
# target/gtk-window/libexec, because dist's includes are the same for every
# target. On Linux this installs emu198x-gtk-window there from crates.io; on
# other targets the directory stays empty. Why the window is a program of its
# own: emu198x/emu198x's decisions/gtk-window-process.md.
set -euo pipefail

version=${1:?usage: install_gtk_window.sh VERSION TARGET}
target=${2:?usage: install_gtk_window.sh VERSION TARGET}
out=target/gtk-window/libexec
rm -rf "$out"
mkdir -p "$out"

# The version of emu198x-ui a lockfile holds.
locked_ui() {
  awk '/^name = "emu198x-ui"$/ { getline; gsub(/[^0-9.]/, ""); print }' "$1"
}

# The window protocol that a version of emu198x-ui speaks.
protocol() {
  awk '/^pub const PROTOCOL_VERSION/ { gsub(/[^0-9]/, "", $NF); print $NF }' \
    "$sources/emu198x-ui-$1/src/window_protocol.rs"
}

case "$target" in
  *-unknown-linux-gnu)
    # One codegen unit, as the emulators' release profile has; an installed
    # crate doesn't see that profile.
    CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1 \
      cargo install --locked --target "$target" --features gtk \
      --root target/gtk-window/install "emu198x-gtk-window@$version"
    cp target/gtk-window/install/bin/emu198x-gtk-window "$out/"

    # A window that speaks another protocol is refused, and every emulator
    # then opens its plain window instead, without an error. Fail here rather
    # than ship that.
    cargo fetch --locked --target "$target"
    window=$(echo "${CARGO_HOME:-$HOME/.cargo}"/registry/src/*/"emu198x-gtk-window-$version")
    sources=$(dirname "$window")
    ours=$(protocol "$(locked_ui Cargo.lock)")
    theirs=$(protocol "$(locked_ui "$window/Cargo.lock")")
    if [ -z "$ours" ] || [ "$ours" != "$theirs" ]; then
      echo "::error::the emulators speak window protocol '$ours' and emu198x-gtk-window $version speaks '$theirs'" >&2
      exit 1
    fi
    ;;
  *)
    echo "no GTK window for $target; $out stays empty"
    ;;
esac
