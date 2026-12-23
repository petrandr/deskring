#!/bin/sh
# Adds PhoneDesk to this user's app grid. Undo with: ./install.sh --remove
set -e
here=$(dirname "$(readlink -f "$0")")
id=local.phonedesk.PhoneDesk
share=${XDG_DATA_HOME:-$HOME/.local/share}
entry=$share/applications/$id.desktop
audio=${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber/wireplumber.conf.d/51-phonedesk.conf
icon=$share/icons/hicolor/scalable/apps/$id.svg
if [ "$1" = --remove ]; then
    rm -f "$entry" "$icon" "$audio" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$id.desktop"
    exit
fi
mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
cp "$here/data/icon.svg" "$icon"
cat > "$entry" <<EOF
[Desktop Entry]
Type=Application
Name=PhoneDesk
Comment=Take and make phone calls from the desktop
Exec="$here/phonedesk.sh" %u
Icon=$id
Categories=Network;Telephony;
MimeType=x-scheme-handler/tel;
StartupWMClass=$id
EOF
update-desktop-database "$share/applications" 2>/dev/null || true

# Calls use the built-in microphone. Taking it from a Bluetooth headset would need
# a second voice link next to the phone's, which one adapter may not carry: on
# Intel's 8087:0a2b both went silent ("corrupted SCO packet" in the kernel log).
mic=$(cd "$here" && /usr/bin/python3 -m phonedesk.pipewire)
if [ -n "$mic" ]; then
    mkdir -p "$(dirname "$audio")"
    cat > "$audio" <<EOF
monitor.bluez.rules = [
  {
    matches = [
      { api.bluez5.profile = "headset-audio-gateway", factory.name = "api.bluez5.sco.sink" }
    ]
    actions = { update-props = { target.object = "$mic" } }
  }
]
EOF
    echo "Calls will use the microphone $mic."
    echo "Log out and in, or run: systemctl --user restart wireplumber"
fi
echo "Installed. Open PhoneDesk from the app grid."
