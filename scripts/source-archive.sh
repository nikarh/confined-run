#!/usr/bin/env bash
# Writes the source archive of a commit: confined-run.tar.gz, with everything under confined-run/, from `git archive`.
# With a version suffix (-dev.205+abc1234, for builds of main), VERSION in the archive gets it, so what is built from
# it says which build it is.
#
#   scripts/source-archive.sh <out dir> [<commit>] [<version suffix>]
set -euo pipefail
cd "$(dirname "$0")/.."

out=${1:?usage: source-archive.sh <out dir> [<commit>] [<version suffix>]}
commit=${2:-HEAD}
suffix=${3:-}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

git archive --format=tar --prefix=confined-run/ "$commit" | tar -C "$work" -xf -
if [[ -n $suffix ]]; then
  echo "$(cat "$work/confined-run/VERSION")$suffix" > "$work/confined-run/VERSION"
fi
mkdir -p "$out"
# Reproducible: the commit's time for every file, sorted, without owners
time=$(git log -1 --format=%ct "$commit")
tar -C "$work" --sort=name --mtime="@$time" --owner=0 --group=0 --numeric-owner -cf - confined-run \
  | gzip -n9 > "$out/confined-run.tar.gz"
echo "$out/confined-run.tar.gz: version $(cat "$work/confined-run/VERSION")"
