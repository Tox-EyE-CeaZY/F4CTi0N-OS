#!/usr/bin/bash
# System configuration: autologin TV user, fast boot, services.
set -euxo pipefail

chmod +x /usr/bin/faction-* /usr/libexec/faction/* 2>/dev/null || true

# TV user is created on first boot (sysusers), autologin through greetd.
systemctl disable sddm.service gdm.service 2>/dev/null || true
systemctl enable greetd.service
systemctl set-default graphical.target

# Boot speed: drop things a TV does not need on the critical path.
for s in NetworkManager-wait-online.service ModemManager.service cups.service cups.socket \
         abrtd.service abrt-journal-core.service abrt-oops.service \
         livesys.service livesys-late.service; do
  systemctl disable "$s" 2>/dev/null || true
  systemctl mask "$s" 2>/dev/null || true
done

systemctl enable bluetooth.service faction-update-system.timer faction-firstboot.service \
  faction-inputd.service faction-paird.service faction-mediad.service faction-remote.service faction-pkgd.service
systemctl --global enable faction-tv.target

# Silent boot
mkdir -p /usr/lib/bootc/kargs.d
cat > /usr/lib/bootc/kargs.d/10-faction.toml <<'K'
kargs = ["quiet", "splash", "loglevel=3", "rd.udev.log_level=3", "vt.global_cursor_default=0", "systemd.show_status=auto"]
K
plymouth-set-default-theme faction 2>/dev/null || plymouth-set-default-theme spinner

# Make the faction package importable system-wide.
site=$(python3 -c 'import sysconfig;print(sysconfig.get_paths()["purelib"])')
echo /usr/lib/faction/python > "$site/faction.pth"
python3 -m compileall -q /usr/lib/faction/python /usr/share/faction/shell || true

# Phone remote on the LAN
firewall-offline-cmd --add-service=faction-remote || true
