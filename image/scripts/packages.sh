#!/usr/bin/bash
# Packages layered on top of Bazzite. Fedora-repo only, so the image stays reproducible.
set -euxo pipefail

# Bazzite already ships its own BlueZ build (terra-bluez); don't pull Fedora's.
dnf5 -y install --setopt=install_weak_deps=False --skip-unavailable \
  greetd cage wlr-randr \
  python3-pyside6 qt6-qtmultimedia qt6-qtwebsockets qt6-qtsvg qt6-qt5compat \
  python3-dbus-fast python3-evdev python3-pyudev python3-aiohttp python3-qrcode python3-pillow python3-xlib python3-cryptography \
  mpv chromium xprop xwininfo \
  v4l-utils ir-keytable \
  udisks2 udisks2-btrfs ntfs-3g ntfsprogs exfatprogs dosfstools \
  plymouth-plugin-script \
  vulkan-tools pciutils mbpfan wlopm umu-launcher \
  brcmfmac-firmware

dnf5 clean all
