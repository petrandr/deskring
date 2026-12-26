#!/bin/sh
# Builds dist/deskring-VERSION-1-any.pkg.tar.zst, for Arch Linux and Manjaro, from this copy:
#     packaging/build-arch.sh 0.1.0
# Needs makepkg (base-devel), which does not run as root.
set -eu
cd "$(dirname "$(readlink -f "$0")")/.."
version=${1:?usage: packaging/build-arch.sh VERSION}
echo "$version" | grep -Eqx '[0-9]+(\.[0-9]+)*([~+][A-Za-z0-9.]+)?' ||
    { echo "Not a usable version: $version" >&2; exit 1; }
version=$(echo "$version" | tr '~' '_')
top=$(mktemp -d)
mkdir -p "$top/out" dist
sed "s/^pkgver=.*/pkgver=$version/" packaging/arch/PKGBUILD > "$top/PKGBUILD"
tar -czf "$top/deskring-$version.tar.gz" --transform "s,^,deskring-$version/," \
    --exclude=__pycache__ deskring data deskring.sh packaging README.md
(cd "$top" && PKGDEST=$top/out makepkg --nodeps)
cp "$top"/out/*.pkg.tar.* dist/
