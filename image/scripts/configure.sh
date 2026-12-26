#!/usr/bin/bash
# System configuration: autologin TV user, fast boot, services.
set -euxo pipefail

chmod +x /usr/bin/faction-* /usr/libexec/faction/* /usr/libexec/faction-app/faction-app 2>/dev/null || true

# Profiles are created by first-time setup; greetd runs the greeter/auto sign-in.
systemctl disable sddm.service gdm.service 2>/dev/null || true
systemctl enable -f greetd.service
systemctl set-default graphical.target

# Boot speed: drop things a TV does not need on the critical path.
for s in NetworkManager-wait-online.service ModemManager.service cups.service cups.socket \
         abrtd.service abrt-journal-core.service abrt-oops.service \
         livesys.service livesys-late.service; do
  systemctl disable "$s" 2>/dev/null || true
  systemctl mask "$s" 2>/dev/null || true
done

systemctl enable bluetooth.service faction-update-system.timer faction-firstboot.service \
  faction-power-restore.service faction-system.service faction-inputd.service faction-paird.service faction-mediad.service faction-remote.service faction-pkgd.service faction-tvird.service \
  faction-powerkeyd.service faction-btguard.service faction-bt-shutdown.service
# Faction app updates: bundles merge over /usr with systemd-sysext (faction-app).
systemctl enable systemd-sysext.service faction-app-select.service faction-app-confirm.service
systemctl enable mbpfan.service 2>/dev/null || true   # fan control on Macs (if packaged)
systemctl --global enable faction-downloads.service faction-update-apps.timer

# Wi-Fi on Broadcom FullMAC chips (e.g. BCM43602 in 2013-2015 MacBook Pros). The base ships
# broadcom-wl, whose modprobe config blacklists brcmfmac, and Bazzite then blacklists wl by
# default, so nothing binds the card and first-time setup has no Wi-Fi. brcmfmac never claims
# the wl-only chips (BCM4360/4352), so un-blacklisting it is safe for them.
for f in /usr/lib/modprobe.d/*.conf /etc/modprobe.d/*.conf; do
  [ -f "$f" ] && grep -qE '^[[:space:]]*blacklist[[:space:]]+brcmfmac\b' "$f" || continue
  echo "un-blacklisting brcmfmac in $f"
  sed -i -E '/^[[:space:]]*blacklist[[:space:]]+brcmfmac([[:space:]]|$)/d' "$f"
done
if grep -rqsE '^[[:space:]]*blacklist[[:space:]]+brcmfmac\b' /usr/lib/modprobe.d /etc/modprobe.d; then
  echo "ERROR: brcmfmac is still blacklisted" >&2; exit 1
fi

# Bluetooth LE privacy off: a gen-1 Siri Remote can't reconnect to a host that connects from a
# rotating private address (every wake ends in HCI 0x3E). BlueZ's default is off; enforce it in
# case the base image turned it on.
if [ -f /etc/bluetooth/main.conf ] && grep -qE '^[[:space:]]*Privacy[[:space:]]*=' /etc/bluetooth/main.conf; then
  sed -i -E 's/^[[:space:]]*Privacy[[:space:]]*=.*/Privacy = off/' /etc/bluetooth/main.conf
fi
# Remotes reconnect faster: keep page scan fast for classic-BT pads, and power the adapter on
# by itself whenever it (re)appears (after a reset or bluetoothd restart by faction-btguard).
if [ -f /etc/bluetooth/main.conf ]; then
  sed -i -E 's/^[#[:space:]]*FastConnectable[[:space:]]*=.*/FastConnectable = true/' /etc/bluetooth/main.conf
  sed -i -E 's/^[#[:space:]]*AutoEnable[[:space:]]*=.*/AutoEnable = true/' /etc/bluetooth/main.conf
  grep -qE '^FastConnectable = true' /etc/bluetooth/main.conf ||
    sed -i -E '0,/^\[General\]/s//[General]\nFastConnectable = true/' /etc/bluetooth/main.conf
  grep -qE '^AutoEnable = true' /etc/bluetooth/main.conf ||
    sed -i -E '0,/^\[Policy\]/s//[Policy]\nAutoEnable = true/' /etc/bluetooth/main.conf
  # Xbox Series pads (045e:0b13, BLE) answer pairing with NoInputNoOutput and no MITM, and BlueZ's
  # default rejects that bond (AuthenticationRejected; seen on the MacBook 2026-12-25). "always"
  # accepts the controller's Just Works bond, so pads pair from the TV with no PIN or prompt.
  sed -i -E 's/^[#[:space:]]*JustWorksRepairing[[:space:]]*=.*/JustWorksRepairing = always/' /etc/bluetooth/main.conf
  grep -qE '^JustWorksRepairing = always' /etc/bluetooth/main.conf ||
    sed -i -E '0,/^\[General\]/s//[General]\nJustWorksRepairing = always/' /etc/bluetooth/main.conf
fi

# Silent boot
mkdir -p /usr/lib/bootc/kargs.d
cat > /usr/lib/bootc/kargs.d/10-faction.toml <<'K'
kargs = ["quiet", "splash", "loglevel=0", "rd.udev.log_level=3", "vt.global_cursor_default=0", "systemd.show_status=auto", "consoleblank=0"]
K
plymouth-set-default-theme faction
rm -f /usr/share/plymouth/themes/faction/preview-final.png
# Seamless handoff: systemd must not quit plymouth when greetd starts. greetd deactivates it
# (drop-in) so the compositor can take DRM master; the shell then asks root to quit it
# (faction-plymouth-handoff -> .path unit). A failsafe quits it after 45 s regardless.
systemctl mask plymouth-quit.service plymouth-quit-wait.service
systemctl enable faction-plymouth-failsafe.timer faction-plymouth-handoff.path

# Rebuild the initramfs so the boot animation starts as early as possible (same recipe
# as Universal Blue). If dracut fails the image still boots, just with the stock splash.
KVER=$(ls /usr/lib/modules | sort -V | tail -n1)
export DRACUT_NO_XATTR=1
if ! (cd / && dracut --no-hostonly --kver "$KVER" --reproducible --zstd --add ostree \
      -f "/tmp/initramfs.img" && install -m 0600 /tmp/initramfs.img "/usr/lib/modules/$KVER/initramfs.img"); then
  echo "WARNING: dracut failed; keeping the stock initramfs (no boot animation)" >&2
fi
rm -f /tmp/initramfs.img

# Make the faction package importable system-wide.
site=$(python3 -c 'import sysconfig;print(sysconfig.get_path("purelib", vars={"base": "/usr", "platbase": "/usr"}))')
mkdir -p "$site"
echo /usr/lib/faction/python > "$site/faction.pth"
python3 -m compileall -q /usr/lib/faction/python /usr/share/faction/shell || true

# The greeter runs confined (xdm_t) and must read/clear /run/faction/switch-to; a plain
# var_run_t label there is denied. Label the directory as the display manager's runtime dir.
FC='/run/faction(/.*)?'
if ! semanage fcontext -a -t xdm_var_run_t "$FC" 2>/dev/null; then
  echo "$FC    system_u:object_r:xdm_var_run_t:s0" >> /etc/selinux/targeted/contexts/files/file_contexts.local
fi
if command -v matchpathcon >/dev/null; then
  matchpathcon /run/faction/switch-to | grep -q xdm_var_run_t || { echo "ERROR: /run/faction label not applied" >&2; exit 1; }
fi

# Phone remote on the LAN
firewall-offline-cmd --add-service=faction-remote || true
