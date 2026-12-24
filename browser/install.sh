#!/bin/bash
# Install the browser workstream into an image root.  Used by image/Containerfile:
#   RUN /src/browser/install.sh /        (or DESTDIR=/tmp/root ./install.sh)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${1:-${DESTDIR:-/}}"

install -d "$DEST/usr/share/faction/browser" "$DEST/usr/libexec/faction" "$DEST/usr/bin" \
           "$DEST/etc/chromium/native-messaging-hosts" "$DEST/etc/chromium/policies/managed" \
           "$DEST/usr/share/applications" "$DEST/usr/share/icons/hicolor/128x128/apps"
rm -rf "$DEST/usr/share/faction/browser/extension"
cp -r "$SRC/extension" "$DEST/usr/share/faction/browser/extension"
# YouTube app (faction-youtube): its own small extension, separate from the browser's overlay.
install -d "$DEST/usr/share/faction/youtube"
rm -rf "$DEST/usr/share/faction/youtube/extension"
cp -r "$SRC/youtube/extension" "$DEST/usr/share/faction/youtube/extension"
install -m 0644 "$SRC/youtube/longpress.js" "$DEST/usr/share/faction/youtube/longpress.js"
install -m 0644 "$SRC/youtube/codec.js" "$DEST/usr/share/faction/youtube/codec.js"
install -m 0644 "$SRC/youtube/splash.html" "$DEST/usr/share/faction/youtube/splash.html"
install -m 0755 "$SRC/youtube/bin/faction-youtube" "$DEST/usr/bin/"
install -m 0755 "$SRC/youtube/bin/faction-devtools-relay" "$DEST/usr/bin/"
install -m 0755 "$SRC/bin/faction-browser" "$SRC/bin/faction-browser-chrome-setup" "$SRC/bin/faction-paramount" "$DEST/usr/bin/"
install -m 0755 "$SRC/native-host/faction-browser-host" "$SRC/native-host/faction-browser-host-flatpak" "$DEST/usr/libexec/faction/"
install -m 0644 "$SRC/native-host/org.faction.browser.json" "$DEST/etc/chromium/native-messaging-hosts/"
install -m 0644 "$SRC/policies/faction.json" "$DEST/etc/chromium/policies/managed/faction.json"
install -m 0644 "$SRC/data/faction-browser.desktop" "$DEST/usr/share/applications/"
install -m 0644 "$SRC/data/faction-browser.png" "$DEST/usr/share/icons/hicolor/128x128/apps/"
