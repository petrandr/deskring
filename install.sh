#!/bin/sh
# Adds this copy of the source to the user's apps as Deskring Dev, next to an installed
# Deskring. Undo with: ./install.sh --remove
set -eu
here=$(dirname "$(readlink -f "$0")")
stable=io.github.petrandr.Deskring
id=$stable.Devel
share=${XDG_DATA_HOME:-$HOME/.local/share}
config=${XDG_CONFIG_HOME:-$HOME/.config}
apps=$share/applications
icons=$share/icons/hicolor/scalable/apps

# Earlier, this script added the source as Deskring itself, hiding an installed one.
if grep -qs '/deskring.sh"' "$apps/$stable.desktop"; then
    rm -f "${apps:?}/${stable:?}.desktop" "${icons:?}/${stable:?}.svg"
fi
if [ "${1:-}" = --remove ]; then
    rm -f "${apps:?}/${id:?}.desktop" "${icons:?}/${id:?}.svg"
    if [ ! -e /usr/share/deskring ]; then  # an installed Deskring uses it too
        rm -f "${config:?}/wireplumber/wireplumber.conf.d/51-deskring.conf" \
            "${config:?}/wireplumber/bluetooth.lua.d/51-deskring.lua"
    fi
    update-desktop-database "$apps" 2>/dev/null || true
    echo "Removed. Its settings are still in $config/deskring-dev and $share/deskring-dev."
    exit
fi
mkdir -p "$apps"
rm -f "${icons:?}/${id:?}.svg"  # from an earlier version of this script
# The icon by its path: GNOME may not see a new one in the icon folders until the next login.
cat > "$apps/$id.desktop" <<END
[Desktop Entry]
Type=Application
Name=Deskring Dev
Comment=Deskring from the source, for developing it
Exec="$here/deskring.sh"
Icon=$here/data/icon-dev.svg
Categories=Network;Telephony;
StartupWMClass=$id
END
update-desktop-database "$apps" 2>/dev/null || true

mic=$(cd "$here" && /usr/bin/python3 -m deskring.audio.pipewire "$config")
if [ -n "$mic" ]; then
    echo "Calls will use the microphone $mic."
    echo "Log out and in, or run: systemctl --user restart wireplumber"
fi
echo "Installed. Open Deskring Dev from your apps. To load changes, quit it and open it again."
