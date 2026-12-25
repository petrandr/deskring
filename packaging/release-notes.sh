#!/bin/sh
# Prints what CHANGELOG.md says about a version, for its release:  packaging/release-notes.sh 0.1.3
# Fails if it says nothing, so that no release goes out without its notes.
set -eu
version=${1:?usage: packaging/release-notes.sh VERSION}
cd "$(dirname "$(readlink -f "$0")")/.."
notes=$(awk -v version="$version" '
    /^## / { here = $2 == version; next }
    here' CHANGELOG.md)
if ! printf '%s\n' "$notes" | grep -q '^[^#[:space:]]'; then
    echo "CHANGELOG.md has nothing under \"## $version\"" >&2
    exit 1
fi
printf '%s\n' "$notes" | sed '/./,$!d'
