#!/bin/sh
# Builds dist/phonedesk_VERSION_all.deb:  packaging/build-deb.sh 1.0.0
set -eu
cd "$(dirname "$(readlink -f "$0")")/.."
version=${1:?usage: packaging/build-deb.sh VERSION}
echo "$version" | grep -Eqx '[0-9]+(\.[0-9]+)*([~+][A-Za-z0-9.]+)?' ||
    { echo "Not a usable version: $version" >&2; exit 1; }
id=local.phonedesk.PhoneDesk
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

app=$root/usr/share/phonedesk
install -Dm644 -t "$app/phonedesk" phonedesk/*.py
install -Dm644 -t "$app/data" data/icon.svg data/style.css
install -Dm755 -t "$app" phonedesk.sh
install -dm755 "$root/usr/bin"
ln -s ../share/phonedesk/phonedesk.sh "$root/usr/bin/phonedesk"
install -Dm644 -t "$root/usr/share/applications" "data/$id.desktop"
install -Dm644 data/icon.svg "$root/usr/share/icons/hicolor/scalable/apps/$id.svg"
install -Dm644 -t "$root/usr/share/doc/phonedesk" README.md packaging/copyright

mkdir "$root/DEBIAN"
{
    sed "s/@VERSION@/$version/" packaging/control
    echo "Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)"
} > "$root/DEBIAN/control"
(cd "$root" && find usr -type f -exec md5sum {} +) > "$root/DEBIAN/md5sums"
chmod 644 "$root"/DEBIAN/*
mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/phonedesk_${version}_all.deb"
