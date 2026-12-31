#!/bin/sh
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# The command "meetbox" and the MeetBox icon on the desktop and in the app menu. Run once as the desktop user. Undo: scripts/install-launcher.sh remove
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"; A="$HOME/.local/share/applications"; D="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ "$1" = remove ]; then rm -f "$HOME/.local/bin/meetbox" "$A/meetbox.desktop" "$D/meetbox.desktop"; echo "Removed."; exit 0; fi
mkdir -p "$HOME/.local/bin" "$A" "$D"; ln -sfn "$DIR/scripts/meetbox" "$HOME/.local/bin/meetbox"
cat > "$A/meetbox.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=MeetBox
Comment=Start MeetBox and open its page
Exec="$DIR/scripts/meetbox" start
Icon=$DIR/static/logo.svg
Terminal=false
Categories=Office;
Actions=off;

[Desktop Action off]
Name=Turn off (free the memory)
Exec="$DIR/scripts/meetbox" off
EOF
cp "$A/meetbox.desktop" "$D/meetbox.desktop"; chmod +x "$D/meetbox.desktop"
[ -n "$DBUS_SESSION_BUS_ADDRESS" ] || export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"
gio set "$D/meetbox.desktop" metadata::trusted true 2>/dev/null || echo "Right-click the icon once and choose Allow Launching."
echo "Installed: the command meetbox and the MeetBox icon."
