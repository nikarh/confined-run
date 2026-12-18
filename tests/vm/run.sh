#!/bin/sh
# Builds a container and boots a VM in it, to run the integration checks against confined-run as installed by
# `make install` (or by a package given with --package), with the example AppArmor profiles, config and session file.
# See README.md.
#
#   tests/vm/run.sh [--package <confined-run-*.pkg.tar.zst>]
#
# The image and the container are called confined-run-ci-*; nothing else on the host is touched.
set -e
cd "$(dirname "$0")"
image=confined-run-ci-vm
name=confined-run-ci-$(date +%s)-$$
package=
if [ "$1" = --package ]; then
	package=$(realpath "$2")
	shift 2
fi
podman build --security-opt label=disable -t "$image" .
set -- -v "$(cd ../.. && pwd)":/src/confined-run:ro -v "$(pwd)":/src/vm:ro
if [ -n "$package" ]; then
	set -- "$@" -v "$package":/src/package.pkg.tar.zst:ro
fi
exec podman run --rm --name "$name" --security-opt label=disable --device /dev/kvm "$@" \
	"$image" sh /src/vm/container.sh
