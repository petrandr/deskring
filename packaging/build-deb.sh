#!/bin/sh
# Builds dist/deskring_VERSION_all.deb, for Ubuntu 26.04 and Debian 13:
#     packaging/build-deb.sh 1.0.0
# For Ubuntu 24.04, with oFono for the calls:  packaging/build-deb.sh 1.0.0 24.04
set -eu
cd "$(dirname "$(readlink -f "$0")")/.."
version=${1:?usage: packaging/build-deb.sh VERSION [24.04]}
echo "$version" | grep -Eqx '[0-9]+(\.[0-9]+)*([~+][A-Za-z0-9.]+)?' ||
    { echo "Not a usable version: $version" >&2; exit 1; }
old=${2:-}
[ -z "$old" ] || [ "$old" = 24.04 ] || { echo "No package for Ubuntu $old" >&2; exit 1; }
# Lower than the same version for newer Ubuntu, which replaces it after an upgrade.
[ -z "$old" ] || version=$version~ubuntu$old
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

packaging/files.sh "$root"
install -Dm644 -t "$root/usr/share/doc/deskring" README.md packaging/copyright

mkdir "$root/DEBIAN"
depends=
if [ -n "$old" ]; then
    from=packaging/$old
    install -Dm644 "$from/ofono.conf" "$root/usr/lib/systemd/system/ofono.service.d/deskring.conf"
    install -Dm644 "$from/dbus.conf" "$root/usr/share/dbus-1/system.d/deskring-ofono.conf"
    install -Dm644 "$from/wireplumber.lua" \
        "$root/usr/share/wireplumber/bluetooth.lua.d/51-deskring-ofono.lua"
    install -m755 -t "$root/DEBIAN" "$from/postinst" "$from/postrm"
    # The versions of 24.04
    depends='s/>= 4\.18/>= 4.14/; s/>= 1\.7/>= 1.5/; s/>= 1\.4/>= 1.0/g; s/wireplumber,/wireplumber (<< 0.5), ofono,/'
fi
{
    sed "s/@VERSION@/$version/; /^Depends:/{$depends}" packaging/control
    echo "Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)"
} > "$root/DEBIAN/control"
(cd "$root" && find usr -type f -exec md5sum {} +) > "$root/DEBIAN/md5sums"
chmod 644 "$root/DEBIAN/control" "$root/DEBIAN/md5sums"
mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/deskring_${version}_all.deb"
