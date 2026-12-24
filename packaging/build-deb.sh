#!/bin/sh
# Builds dist/phonedesk_VERSION_all.deb:  packaging/build-deb.sh 1.0.0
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
depends=
if [ -n "$old" ]; then
    from=packaging/$old
    install -Dm644 "$from/ofono.conf" "$root/usr/lib/systemd/system/ofono.service.d/phonedesk.conf"
    install -Dm644 "$from/dbus.conf" "$root/usr/share/dbus-1/system.d/phonedesk-ofono.conf"
    install -Dm644 "$from/wireplumber.lua" \
        "$root/usr/share/wireplumber/bluetooth.lua.d/51-phonedesk-ofono.lua"
    install -m755 -t "$root/DEBIAN" "$from/postinst" "$from/postrm"
    # The versions of 24.04
    depends='s/>= 4\.20/>= 4.14/; s/>= 1\.8/>= 1.5/; s/>= 1\.6/>= 1.0/g; s/wireplumber,/wireplumber (<< 0.5), ofono,/'
fi
{
    sed "s/@VERSION@/$version/; /^Depends:/{$depends}" packaging/control
    echo "Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)"
} > "$root/DEBIAN/control"
(cd "$root" && find usr -type f -exec md5sum {} +) > "$root/DEBIAN/md5sums"
chmod 644 "$root/DEBIAN/control" "$root/DEBIAN/md5sums"
mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/phonedesk_${version}_all.deb"
