#!/bin/sh
# Puts the app's files under a folder, for every kind of package:  packaging/files.sh ROOT
set -eu
root=$(readlink -f "${1:?usage: packaging/files.sh ROOT}")
cd "$(dirname "$(readlink -f "$0")")/.."
id=io.github.petrandr.Deskring
app=$root/usr/share/deskring
for folder in deskring deskring/ui deskring/phone deskring/audio; do
    install -Dm644 -t "$app/$folder" "$folder"/*.py
done
install -Dm644 -t "$app/data" data/icon.svg data/style.css
install -Dm644 -t "$app/data/sounds" data/sounds/*.oga
install -Dm755 -t "$app" deskring.sh
install -dm755 "$root/usr/bin"
ln -s ../share/deskring/deskring.sh "$root/usr/bin/deskring"
install -Dm644 -t "$root/usr/share/applications" "data/$id.desktop"
install -Dm644 data/icon.svg "$root/usr/share/icons/hicolor/scalable/apps/$id.svg"
