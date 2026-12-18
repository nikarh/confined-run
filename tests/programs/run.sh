#!/usr/bin/env bash
# How the real programs read the command line that the launcher writes (see docs/arguments.md). Installs them in an
# Arch Linux container and runs checks.sh there, as a user: nothing starts on the host, and no window opens.
#
#   tests/programs/run.sh            uses podman; the container is removed afterwards
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
name=confined-run-ci-programs-$(date +%s)-$$
packages=(code chromium firefox zed telegram-desktop keepassxc hyprlock strace python)

trap 'podman rm -f "$name" >/dev/null 2>&1 || true' EXIT
podman run -d --name "$name" -v "$here/checks.sh:/checks.sh:ro" docker.io/library/archlinux:latest sleep infinity \
  >/dev/null
podman exec "$name" bash -c "sed -i '/^\[options\]/a DisableSandbox' /etc/pacman.conf
  pacman -Syu --noconfirm --needed ${packages[*]} >/dev/null && useradd -m t"
podman exec "$name" pacman -Q "${packages[@]:0:7}"
podman exec -u t -w /home/t "$name" bash /checks.sh
