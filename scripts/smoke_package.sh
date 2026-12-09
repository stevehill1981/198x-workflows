#!/usr/bin/env bash
# Exercise one installed package.
#
# usage: smoke_package.sh PACKAGE BIN_DIR FIXTURE_DIR
#
# Always: the package's binary prints --help, and its name starts with
# $PACKAGE_PREFIX (default emu198x-). Two further checks run only when the
# caller asks for them, so a repository that asks for neither gets neither:
#
#   PACKAGE_GTK_WINDOW  The file name of a GTK window carried by every Linux
#                       package. On Linux it must be executable under
#                       BIN_DIR/../share/PACKAGE/libexec/ and link GTK 4.
#                       Empty (the default) checks nothing.
#   PACKAGE_EXERCISE    The path of a script in the caller's checkout, run for
#                       each package as `bash $PACKAGE_EXERCISE PACKAGE BIN_DIR
#                       PACKAGE_FIXTURE_DIR`, where the last is a directory it
#                       may write to. It decides for itself which packages it
#                       applies to and fails by exiting non-zero. Empty (the
#                       default) runs nothing.
set -euo pipefail
package=$1
package_bin=$2
fixture_dir=$3/$package-smoke
mkdir -p "$fixture_dir"
case "$package" in
  "${PACKAGE_PREFIX:-emu198x-}"*) "$package_bin/$package" --help > "$fixture_dir/help.txt"; test -s "$fixture_dir/help.txt" ;;
  *) echo "Unexpected package: $package" >&2; exit 1 ;;
esac
# Homebrew installs the GTK window under share/, not bin/
# (decisions/gtk-window-process.md). It must be the GTK build, so the machine
# opens it rather than falling back.
if [ -n "${PACKAGE_GTK_WINDOW:-}" ] && [ "$(uname -s)" = Linux ]; then
  window="$package_bin/../share/$package/libexec/$PACKAGE_GTK_WINDOW"
  test -x "$window" || { echo "$package: no GTK window at $window" >&2; exit 1; }
  readelf -d "$window" | grep 'NEEDED.*libgtk-4\.so' >/dev/null \
    || { echo "$package: $window does not link GTK 4" >&2; exit 1; }
fi
if [ -n "${PACKAGE_EXERCISE:-}" ]; then
  test -f "$PACKAGE_EXERCISE" || { echo "PACKAGE_EXERCISE: no script at $PACKAGE_EXERCISE" >&2; exit 1; }
  bash "$PACKAGE_EXERCISE" "$package" "$package_bin" "$fixture_dir"
fi
