# F4CTi0N OS: handoff

_Updated 2026-12-21. Written so another AI tool or developer can take over with no other context. Secrets (passwords, the browser extension private key, device IPs) are intentionally not in the repo; ask the owner (GitHub: Tox-EyE-CeaZY)._

## Goal
An immutable, remote-first TV/media OS. It boots straight into a liquid-glass TV UI (Qt Quick/QML on PySide6) and handles Steam games, Jellyfin, YouTube, Pluto live TV, a controller-friendly browser, music/video from USB, an app store, and a one-shot switch to a full Desktop session. Display name "F4CTi0N OS". Code identifiers use `faction` (Python package `faction`, D-Bus `org.faction.*`, `faction-*` binaries and units, QML module `Faction`).

Repo: https://github.com/Tox-EyE-CeaZY/F4CTi0N-OS (`main` is the source of truth). OS image: `ghcr.io/tox-eye-ceazy/f4cti0n-os:stable` (the package must stay public so installed machines can pull updates).

## Target hardware
A 2015 MacBook Pro (i5) used as a TV box over HDMI. Its keyboard and trackpad are broken, so input is a remote or controller (onn Bluetooth remote, Apple/Siri Remote gen 1, Xbox/PS pads, phone remote). Wi-Fi is Broadcom BCM43602 (`brcmfmac`, un-blacklisted in the image). Lite tier (cage, no games) exists for old GPUs but isn't the focus.

## Architecture
- **Base:** Bazzite (Fedora Atomic) as a bootc container image, built from `image/Containerfile` plus `image/files`, `image/scripts`, `image/plymouth`, `image/iso`. `/usr` is read-only; updates are `bootc upgrade` staged until reboot.
- **Session:** greetd, then a gamescope TV session running the shell. Boot splash is plymouth with a handoff to the shell. TV is on VT 1. Desktop mode is one-shot and is cleared on every boot.
- **Shell** (`shell/faction_shell`, `shell/qml`): QML UI, user session. Pages: Home, Apps, Media, Games, Settings, Store, Live TV guide, mode switcher ("Input menu"), quick menu, OSK, Now Playing. Under gamescope, anything the shell launches must go through `Shell._via_gamescope` (tags STEAM_GAME plus focus) or its window is hidden behind the shell. Menus drawn over a running app use a second window, `AppOverlayWindow.qml` (tagged STEAM_OVERLAY).
- **Services** (`src/faction/*`, D-Bus `dbus-fast`; see `docs/IPC.md`):
  - `faction-system` (root): `org.faction.Console` (VT switching, Claude Remote Control on tty8), `org.faction.Updater`, accounts/profiles, power.
  - `inputd` (`src/faction/input`): uinput "Remote" device; maps IR/BT remotes and pads; learn mode; Siri Remote gen 1 via hidraw.
  - `paird` (`src/faction/pairing`): Bluetooth auto-pairing and phone-remote QR pairing (HTTPS on the LAN).
  - `mediad` (`src/faction/media`): USB automount (`/media`, shared mounts), media index.
  - Others: `games` (Steam/Heroic/Lutris/local ~/Games), `jellyfin`, `livetv` (Pluto), `pkg` (.faction packages, Flatpak, Store backend), `updater`, `powerkey.py` (hold Power to restart), `btguard.py` (root Bluetooth watchdog: unblocks rfkill, powers the adapter, restarts bluetoothd, power-cycles a dead controller's USB port, max 3 times per boot; `--shutdown` closes the controller before every restart via faction-bt-shutdown.service; logs as `faction.btguard`. A hung MBP chip needs a cold power-off + SMC reset).
- **Sound:** volume leveling (default on) and a 10-band EQ for all sound, as a PipeWire smart filter run by `faction-sound` (`src/faction/sound`, `docs/SOUND.md`). The Equalizer UI is an official add-on kept in `addons/src/equalizer`, released from this repo by tag prefix (`addons/README.md`).
- **Browser:** Chromium plus a TV overlay extension. The extension must not load from `/usr` (Chromium writes into it); `faction-browser` copies it to `~/.local/share/faction/browser-extension`. The signed CRX comes from the `browser-crx.yml` workflow.
- **Docs:** `docs/ARCHITECTURE.md`, `IPC.md`, `BUILD.md`, `REMOTE-API.md`, `PACKAGE-FORMAT.md`, `USERS.md`, `ADDONS.md`, `LIVETV.md`. `docs/HANDOFF.md` is an older, stale snapshot from 2026-12-19; this file supersedes it.

## Repo layout
`image/` OS image and ISO config · `shell/` QML + Python shell · `src/faction/` services · `sdk/` `faction-sdk` CLI · `addons/` official add-on index · `browser/` Chromium extension · `tests/` pytest (incl. `tests/iso/`) · `.github/workflows/` CI · `docs/`.

## Build, CI, release
- `tests.yml` runs on PRs (pytest, offscreen Qt). `build-image.yml` runs on push to main and daily: it tests, then builds and pushes the image to GHCR. That image is what installed machines update from.
- **ISOs are manual-only** (changed in PR 40): run Actions → "Release" or "Build installer ISOs" by dispatch. Do not rebuild ISOs on every change, and don't wait on ISO builds to merge. The owner will say when.
- ISOs: `interactive` (needs a keyboard or mouse once) and `autoinstall-ERASES-DISK`. Release assets are split in parts if over 2 GiB (see `docs/BUILD.md`). The install step "Deployment starting" takes 20+ minutes with a frozen bar; that is normal. The autoinstall ISO disables the anaconda Users module in `image/iso/auto.toml`.
- Releases so far: v0.1.0, v0.1.1.

### Update rule (owner's decision, 2026-12-24)
Anything that isn't a main system change ships as an **app update** (small signed bundle, restarts only Faction, no reboot); only main system changes (packages, units, udev, `/etc`, image scripts) ship as a **full OS update**. Details and the exact split: `AGENTS.md`. The `ships-as` check on each PR says which one it is. `build-image.yml` no longer runs on app-only pushes (the daily build still does); `app-bundle.yml` publishes app updates to the rolling `faction-app` release, signed with the `FACTION_APP_SIGNING_KEY` secret.

## Test and deploy
- Tests: `pip install pytest pytest-asyncio pytest-aiohttp cryptography dbus-fast evdev pyudev aiohttp qrcode pillow PySide6`, then `QT_QPA_PLATFORM=offscreen python -m pytest -q`.
- Shell without daemons: `cd shell && python -m faction_shell --mock --no-dbus --windowed --page home`. For true visuals in a container use `xvfb-run` with `QT_QPA_PLATFORM=xcb` and `grabWindow()` (offscreen grabs drop MultiEffect and layer items).
- Deploy to the MBP: merge to main. App updates: wait for "Faction app update", then Settings > Updates > Check now (Faction restarts by itself when idle). Full OS updates: wait for `build-image`, Check now (or `bootc upgrade` over SSH), then reboot. Cloud sessions can't reach the owner's LAN. The owner runs a Claude Code Remote Control session on the MBP and on their PC, and relays prompts and findings.
- Gotchas: Tailscale on a client machine hangs LAN pairing and SSH to the box (turn it off); don't run `gamescope-type` on the MBP (it crashed gamescope); scripts need exec bits; don't install Fedora `bluez` over Bazzite's `terra-bluez`.

## MBP recovery
- Boot to GRUB, edit the entry, add `plymouth.enable=0 systemd.mask=greetd.service systemd.debug_shell`, then Ctrl+Alt+F9 for a root shell.
- Changing a password from `init=/bin/bash` breaks the SELinux label on `/etc/shadow`; run `restorecon`.
- No Wi-Fi: `modprobe brcmfmac`.
- Rolling back: pick the previous boot entry or `bootc rollback`.
- Removing `inst.ks` from the ISO GRUB entry doesn't work (the kickstart supplies the container payload).

## Conventions
- Small focused PRs; PR bodies start with the project's attribution lines; owner asks to merge once CI is green.
- Don't store secrets. The browser extension key lives in a GitHub secret and the owner's own files.
- Greetd PAM needs `pam_permit` (setcred otherwise fails). Faction D-Bus device daemons are on the system bus; the shell is on the session bus.
- New remote buttons: see learn/hold logic in `inputd` (hold >= 0.8 s makes a long-press binding; bare IR scancodes can't hold).
- Overlay stacking uses `Nav.push/raise/guardFocus`, not fixed z values.

## Merged PRs (1–41)
- **Install/boot:** 1 autoinstall ISO fix · 2 slow-install warning · 3 greeter DRM master/plymouth · 4 gamescope X11 + cage fallback · 5 HDMI-only + pairing-first setup · 15 Desktop one-shot · 40 manual-only ISO CI.
- **Hardware/net:** 6 brcmfmac Wi-Fi · 21 Wi-Fi power save off + cert follows LAN IP · 35 time zone + auto time.
- **Accounts/login:** 7 profiles on Atomic · 8 "Accounts unavailable" fix · 9 greeter typing/errors · 10 PAM/SELinux/sign-in · 17 avatar ring · 30 picture avatars.
- **Remotes/input:** 11 Input menu + Terminal/Claude Code · 12 button sweep + hold-learn · 13 overlay stacking · 16 keep pairings · 23 Power tap = sleep · 28 volume keys + HUD · 33 Siri Remote gen 1 · 38 Back closes OSK.
- **UI polish:** 14 sounds/press animation · 18 bigger icons · 24 menus over apps · 27 banner + logos.
- **Apps:** 19 USB media · 20 Updater · 22 browser fixes · 25 games/controller · 26 YouTube · 29 Pluto TV · 31 Now Playing · 32 multi-app/recents · 34 browser kiosk/start page, no 60 s D-Bus stall · 36 hide Big Picture/Lutris · 37 Jellyfin · 39 App Store (Flathub, add-ons, repos) · 41 Pluto volume.

## Open issues and next steps
1. **Siri Remote touchpad:** swipes measure each run from where the finger last turned and hold off 80 ms after landing (the landing drag used to step the wrong way); step 0.18 of the pad, flick = 1 step, edge taps off (`touch.tap_edges`). Mouse mode = resampled, accelerated trackpad; the browser overlay's "Cursor mode" turns on system mouse mode through the native host (drawn cursor only as fallback). `journalctl -u faction-inputd | grep "Siri Remote touch"` shows link timing. Unconfirmed on hardware. Gen 2/3 aren't decoded.
2. **YouTube gray screen (~30 s before the page shows):** cause still unknown; PR 51 covers it with a splash. Run `faction-launch-probe` on the MBP: if the network times it prints are fast, the delay is in Chromium (GPU/rendering), so try flag changes in `faction-youtube`; if DNS or IPv6 is slow, fix the network side. The shell logs every launch's start-to-window time (`journalctl -b -g 'launch .*window on screen'`).
   App launch speed (2026-12-23): launches have their own worker in the shell (`providers._launch_pool`), the gamescope window watch polls every 0.1 s at first, `faction-pkg run` skips the full CLI imports, the browser/YouTube launchers start one python3 instead of several and detect Flatpaks by directory, and `faction-prewarm` (started by the shell 90 s after boot, then every 45 min) reads recent apps' files into the page cache with back-off.
   Preload (2026-12-26, `src/faction/preload.py`): the shell runs `preload.tick()` 30 s and 3 min after the first frame, then every 10 min. Steam (`steam.preload`, on) starts `-silent` in its own user scope at CPU/IO weight 10, back to 100 after 2 min; skipped unless a remembered sign-in exists. Android (`android.preload`, off) boots via `faction.games.preload()`: hidden (`App.hidden`: not in recents, focus list or `reload_blocker`), frozen once ready, shown on open; closed on low memory and before a shell reload. Marker `$XDG_RUNTIME_DIR/faction/android-preloaded` mutes waydroid-launch toasts.
3. **gamescope crash on key reroute** (seen 2026-12-21): find the cause in the gamescope journal; avoid `gamescope-type`.
4. **xdg-desktop-portal not starting in TV mode:** `graphical-session.target` isn't reached; start or bind it from the TV session.
5. **Updater status 60 s timeout:** the status call to `org.faction.Updater` exceeds the D-Bus timeout; make it non-blocking.
6. **Untested on hardware:** Store and Kodi (real Flathub install, d-pad under gamescope), Jellyfin, Pluto playback (mpv on stitched HLS, remote keys), browser Now Playing via MPRIS, time zone picker, sounds volume (0.45), Steam double volume step, `AppOverlayWindow` over gamescope, Waydroid apk installs, power-restore toggle.
7. Earlier unexplained first-boot reboot (~1 min) and Browser tile lag were open; recheck.
8. Deferred: Bluetooth wake from suspend, HDMI-CEC (no CEC on the MBP), onn remote Assistant key (needs a BLE voice listener).
