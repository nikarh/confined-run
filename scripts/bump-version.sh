#!/usr/bin/env bash
# Bumps the version in VERSION and prints the new one. `current` keeps it, for the first release.
#
#   scripts/bump-version.sh current|patch|minor|major|X.Y.Z
set -euo pipefail
cd "$(dirname "$0")/.."

current=$(cat VERSION)
IFS=. read -r major minor patch <<< "$current"
case "${1:?usage: bump-version.sh current|patch|minor|major|X.Y.Z}" in
  current) next=$current ;;
  patch) next="$major.$minor.$((patch + 1))" ;;
  minor) next="$major.$((minor + 1)).0" ;;
  major) next="$((major + 1)).0.0" ;;
  *.*.*) next=$1 ;;
  *) echo "unknown bump $1" >&2 && exit 1 ;;
esac

echo "$next" > VERSION
echo "$next"
