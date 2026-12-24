#!/bin/sh
# Builds dist/deskring-VERSION-1.noarch.rpm, for Fedora and openSUSE:
#     packaging/build-rpm.sh 1.0.0
# Needs rpmbuild (Fedora: rpm-build).
set -eu
cd "$(dirname "$(readlink -f "$0")")/.."
version=${1:?usage: packaging/build-rpm.sh VERSION}
echo "$version" | grep -Eqx '[0-9]+(\.[0-9]+)*([~+][A-Za-z0-9.]+)?' ||
    { echo "Not a usable version: $version" >&2; exit 1; }
top=$(mktemp -d)
mkdir -p "$top/BUILD" dist
rpmbuild --quiet -bb --define "_topdir $top" --define "version $version" --define "source $PWD" \
    packaging/fedora/deskring.spec
cp "$top"/RPMS/noarch/*.rpm dist/
