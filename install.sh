#!/bin/sh
# Adds this copy of PhoneDesk to the user's app grid, without the .deb package. Undo with: ./install.sh --remove
set -e
here=$(dirname "$(readlink -f "$0")")
id=local.phonedesk.PhoneDesk
share=${XDG_DATA_HOME:-$HOME/.local/share}
entry=$share/applications/$id.desktop
wireplumber=${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber
icon=$share/icons/hicolor/scalable/apps/$id.svg
if [ "$1" = --remove ]; then
    rm -f "$entry" "$icon" "$wireplumber/wireplumber.conf.d/51-phonedesk.conf" \
        "$wireplumber/bluetooth.lua.d/51-phonedesk.lua" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$id.desktop"
    exit
fi
mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
cp "$here/data/icon.svg" "$icon"
sed "s|^Exec=.*|Exec=\"$here/phonedesk.sh\" %u|" "$here/data/$id.desktop" > "$entry"
update-desktop-database "$share/applications" 2>/dev/null || true

mic=$(cd "$here" && /usr/bin/python3 -m phonedesk.pipewire "${XDG_CONFIG_HOME:-$HOME/.config}")
if [ -n "$mic" ]; then
    echo "Calls will use the microphone $mic."
    echo "Log out and in, or run: systemctl --user restart wireplumber"
fi
echo "Installed. Open PhoneDesk from the app grid."
