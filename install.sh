#!/bin/sh
# Adds this copy of Deskring to the user's app grid, without the .deb package. Undo with: ./install.sh --remove
set -e
here=$(dirname "$(readlink -f "$0")")
id=io.github.petrandr.Deskring
share=${XDG_DATA_HOME:-$HOME/.local/share}
entry=$share/applications/$id.desktop
wireplumber=${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber
icon=$share/icons/hicolor/scalable/apps/$id.svg
if [ "$1" = --remove ]; then
    rm -f "$entry" "$icon" "$wireplumber/wireplumber.conf.d/51-deskring.conf" \
        "$wireplumber/bluetooth.lua.d/51-deskring.lua" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$id.desktop"
    exit
fi
mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
# From when it was called PhoneDesk, before 1.2.0
former=local.phonedesk.PhoneDesk
rm -f "$share/applications/$former.desktop" "$share/icons/hicolor/scalable/apps/$former.svg"
for rule in wireplumber.conf.d/51-%s.conf bluetooth.lua.d/51-%s.lua; do
    from=$wireplumber/$(printf "$rule" phonedesk)
    to=$wireplumber/$(printf "$rule" deskring)
    if [ -e "$from" ] && [ ! -e "$to" ]; then mv "$from" "$to"; fi
done
cp "$here/data/icon.svg" "$icon"
sed "s|^Exec=.*|Exec=\"$here/deskring.sh\" %u|" "$here/data/$id.desktop" > "$entry"
update-desktop-database "$share/applications" 2>/dev/null || true

mic=$(cd "$here" && /usr/bin/python3 -m deskring.pipewire "${XDG_CONFIG_HOME:-$HOME/.config}")
if [ -n "$mic" ]; then
    echo "Calls will use the microphone $mic."
    echo "Log out and in, or run: systemctl --user restart wireplumber"
fi
echo "Installed. Open Deskring from the app grid."
