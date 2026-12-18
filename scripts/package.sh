#!/usr/bin/env bash
# Builds the Arch Linux package from a source archive (scripts/source-archive.sh) with packaging/arch/PKGBUILD, and
# writes it as <output dir>/confined-run.pkg.tar.zst: a name that doesn't change between versions, like the other
# release files.
#
#   scripts/package.sh <confined-run.tar.gz> <output dir>
#
# The version is VERSION in the archive. A build of main (0.1.0-dev.205+abc1234: the commits on main up to it, and
# the commit) sorts after the release it follows and before the next one:
#
#            after v0.1.0 is out      before it
#   Arch     0.1.0.dev205.abc1234     0.1.0dev205.abc1234
#
# makepkg doesn't run as root: as root, it builds as the user "builder", made if needed. The dependencies aren't
# checked (--nodeps); building and checking need make, scdoc and Python.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <confined-run.tar.gz> <output dir>" >&2
  exit 2
fi
archive=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")

version=$(tar -xzOf "${archive}" confined-run/VERSION)
if [[ "${version}" =~ ^([0-9]+\.[0-9]+\.[0-9]+)-dev\.([0-9]+)\+([0-9a-f]+)$ ]]; then
  base=${BASH_REMATCH[1]} build="dev${BASH_REMATCH[2]}.${BASH_REMATCH[3]}"
  if git ls-remote --exit-code --tags origin "refs/tags/v${base}" >/dev/null 2>&1; then
    pkgver="${base}.${build}"
  else
    pkgver="${base}${build}"
  fi
elif [[ "${version}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  pkgver=${version}
else
  echo "can't package version ${version}" >&2
  exit 1
fi
echo "packaging ${version} as ${pkgver}"

work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT
cp "${archive}" "${work}/confined-run.tar.gz"
sed -e "s/^pkgver=.*/pkgver=${pkgver}/" \
  -e "s/^sha256sums=.*/sha256sums=($(sha256sum "${archive}" | cut -d' ' -f1))/" \
  packaging/arch/PKGBUILD >"${work}/PKGBUILD"

run=()
if [[ $(id -u) -eq 0 ]]; then
  id builder >/dev/null 2>&1 || useradd --system --create-home builder
  chown -R builder: "${work}"
  run=(runuser -u builder --)
fi
(cd "${work}" && "${run[@]}" env PKGDEST="${work}/pkg" SRCDEST="${work}" BUILDDIR="${work}/build" \
  makepkg --force --nodeps --noconfirm --cleanbuild)
mapfile -t built < <(find "${work}/pkg" -name '*.pkg.tar.zst')
if [[ ${#built[@]} -ne 1 ]]; then
  echo "expected one package, got: ${built[*]}" >&2
  exit 1
fi
cp "${built[0]}" "${out}/confined-run.pkg.tar.zst"
bsdtar -xOf "${out}/confined-run.pkg.tar.zst" .PKGINFO | grep -E '^(pkgname|pkgver|arch) '
