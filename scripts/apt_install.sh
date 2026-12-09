#!/usr/bin/env bash
# Install apt packages on a GitHub-hosted Ubuntu runner, within bounded time.
#
#   apt_install.sh libasound2-dev libudev-dev
#
# Bounded: an unreachable mirror otherwise stalls apt for twenty minutes or
# more and looks like a hang (Emu198x's check-workflow-apt.py rule).
#
# apt moves down the runner's mirror list only on an error, so a slow Azure
# mirror would fail every attempt. Each retry puts another mirror first
# (amd64 runners using /etc/apt/apt-mirrors.txt only; Emu198x's
# scripts/ci/apt-install.sh does the same).
set -euo pipefail

if [ "$#" -eq 0 ]; then
  echo "usage: apt_install.sh PACKAGE..." >&2
  exit 2
fi

apt_opts=(-o Acquire::Retries=2 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20)
list=/etc/apt/apt-mirrors.txt
fallbacks=(http://archive.ubuntu.com/ubuntu/ http://mirrors.edge.kernel.org/ubuntu/)
rotates=false
if [ -f "$list" ] && [ "$(dpkg --print-architecture)" = amd64 ] \
  && grep -rqs "mirror+file:$list" /etc/apt/sources.list /etc/apt/sources.list.d; then
  rotates=true
  sudo cp "$list" "$list.runner"
fi
for attempt in 1 2 3; do
  if [ "$attempt" -gt 1 ] && [ "$rotates" = true ]; then
    first=${fallbacks[attempt - 2]}
    {
      printf '%s\tpriority:1\n' "$first"
      grep -v -F "$first" "$list.runner" | awk -F'\t' '{ print $1 "\tpriority:" NR + 1 }'
    } | sudo tee "$list" > /dev/null
    echo "apt: mirror $first first"
  fi
  sudo timeout 120 apt-get "${apt_opts[@]}" update \
    || echo "::warning::apt-get update attempt ${attempt} incomplete (mirror unreachable)"
  if sudo timeout 180 apt-get "${apt_opts[@]}" install -y --no-install-recommends "$@"; then
    exit 0
  fi
  echo "::warning::apt-get install attempt ${attempt} failed; retrying"
  sleep $((attempt * 10))
done
echo "::error::could not install: $*"
exit 1
