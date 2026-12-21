# F4CTi0N OS: handoff notes
_As of 2026-12-19 ~3:45 PM CT. Written to be picked up from another account._

## What it is
An installable TV/media OS based on Fedora Atomic (Bazzite bootc image). It boots straight into a liquid-glass TV interface built in Qt Quick/QML (PySide6). There's an optional SteamOS-style switch to a full desktop (KDE by default, GNOME image variant, Xfce/Cinnamon/Budgie as advanced options).

- **Repo:** https://github.com/Tox-EyE-CeaZY/F4CTi0N-OS (public)
- **Images:** ghcr.io/tox-eye-ceazy/f4cti0n-os:stable and ghcr.io/tox-eye-ceazy/f4cti0n-os-gnome:stable
- **Naming:** the display name is "F4CTi0N OS". Code identifiers use `faction` (Python package `faction`, D-Bus `org.faction.*`, `faction-*` binaries and units, `.faction` packages, QML module `Faction`).
- **Source of truth:** the GitHub repo, `main` branch. Everything that exists is in it. The project-files folders (`/mnt/project-files/faction/` etc.) were only a scratch area for the parallel threads, which used the old codename `faction`; ignore them from here on and edit the repo directly with `faction` names. (If you ever need to re-import code written under `faction` names, `tools/rebrand.py`-style sed `faction→faction`, `F4CTi0N→F4CTi0N`, QML module `F4CTi0N→Faction` is all it takes.)

## Hardware tiers
- **Full tier:** Vulkan GPU, roughly 2013 and newer. Includes gamescope, Steam and Waydroid. The target device is a 2015 MacBook Pro i5, which has a broken keyboard and trackpad (both ignored for input detection) and no IR receiver.
- **Lite tier:** older GPUs, e.g. the 2010 Mac mini's NVIDIA 320M. Runs on cage, media only, no live blur, no games or Android. The Mac mini has Apple IR.
- The tier is detected at every boot.

## Status
**Done and integrated (~308 tests pass; none run on real hardware yet):**
- **Core:** the image, session and tiers, the desktop switch, and the DE picker.
- **Updater:** OS, Flatpak and add-ons update from GitHub releases on a schedule. A "What's new" changelog shows after updates and can be turned off.
- **CI:** builds the KDE and GNOME images, ISOs and releases, runs tests, and produces a signed Chrome extension.
- **Profiles:** Xbox-style profiles are real Linux users, with an optional 6-button or digit passkey and controller sign-in. Each user has separate sign-ins, app data and browser history.
- **First-time setup:** Wi-Fi (on the TV, or through a phone hotspot with a QR code), then the first user (name, avatar, optional passkey). If no input device is found the Bluetooth auto-pairing starts by itself.
- **Boot animation:** spinning wings merge into the logo, with a seamless handoff to the shell.
- **Shell:** home, apps, media, games, settings, quick menu, OSK, pairing overlay, QR/phone remote, install prompts by risk, Safe Mode, the mode switcher (F4CTi0N/Steam/Desktop), and a "Customize buttons" remap screen.
- **Input daemon:** creates a uinput "Remote" device. Maps the Apple IR remote, the onn remote (with real captured BT codes), and Xbox/PS controllers. Learn mode can bind any button to any action, and pointer and game modes are included.
- **Bluetooth auto-pairing:** searches when no input is connected and pairs the nearest controller or remote by RSSI, Mac-style.
- **Media:** USB automount, a SQLite index of video, audio and images, package discovery at USB drive roots, and auto-sorting of Downloads into Videos/Music/Images/Files/Apps.
- **Packages and SDK:** handles .faction packages, .zip bundles (auto-detected), flatpak, apk (Waydroid), GitHub links and store: ids. Add-ons are Apps and/or Customizations. Customizations always warn before install, and Safe Mode exists. The official index lives in the repo's `addons/` folder. The `faction-sdk` CLI is included, with examples (web app, native app, YouTube TV, VLC, MyAnimeList tracker).
- **Phone remote:** QR pairing gives a d-pad, touchpad, a keyboard synced to every OSK, profile switching, and install from GitHub.
- **Browser:** Chromium with a TV overlay extension (spatial navigation, cursor, OSK, menu panel). Downloads are sorted, and app files prompt to install. Optional Chrome Flatpak for Widevine. The signed CRX is on the `browser-extension` release.
- **Jellyfin:** server discovery, Quick Connect sign-in, home rows, and mpv playback with resume and progress reporting.
- **Games:** detects Steam, Flatpak, Heroic and Lutris games. Any app can be added. Covers and icons come from Steam, then SteamGridDB, with a generated fallback. In gamescope, Guide shows only "Back to Faction" or "Quit".

**In progress / next steps (as of 4:20 PM CT):**
1. Both OS images (KDE and GNOME) build green in CI and the GHCR packages are public.
2. Release `v0.1.0` exists. The first ISO build failed because the ISO tool (bootc-image-builder) doesn't recognise Bazzite's os-release. Fixed with an os-release shim in `build-iso.yml`; the ISO jobs were re-run onto the release (Actions → "Build installer ISOs"). If they fail again, read the log; likely next suspects are runner disk space or `anaconda-iso` flags. To re-run: Actions → "Build installer ISOs" → Run workflow with tag `v0.1.0`.
3. Already in `main` and shipping with the next image build: lid switch ignored, session prefers HDMI over the built-in panel, `mbpfan` fan control, screen-off "sleep" (default) where any button wakes it, "power on after power loss" toggle for smart plugs (`org.faction.Power`/`faction-power-restore`, untested), and a TV notice for dirty/read-only NTFS drives.
4. The ISO is installer-only (interactive + no-input autoinstall). The user declined a live ISO.
5. Boot it (a VM first, then the 2015 MacBook Pro) and work through the "Known gaps" below.

**Deferred on purpose:** Bluetooth wake from real suspend (Steam Deck-style). Default stays screen-off idle because Linux suspend on a 2015 MacBook is flaky; try it later on the real machine. HDMI-CEC to switch the TV on/off with sleep/wake (the MacBook's HDMI has no CEC; needs a USB CEC adapter such as Pulse-Eight, or a TV that wakes on signal). Ask which TV brand.

**Recent additions:**
- onn remote: real BT codes were captured. Input (0x1BB) opens the mode switcher, Settings (0x9F) opens the quick menu, YouTube/Netflix are 0x77/0x78, and 0x79/0x7A are unbound with a "program this button?" prompt. These are bound by raw usage.
- Mode switcher overlay (F4CTi0N/Steam/Desktop) and the "Customize buttons" screen.
- Settings → Power: sleep mode, a screen-off timer that skips video and games, and the smart-plug toggle.

## Known gaps / to verify on hardware
- Apple TV (Siri) Remote gen 1: inputd reads and unlocks its hidraw node (BlueZ HoG gives it no input device). Hardware-untested. Gen 2/3 is planned.
- onn remote: VolUp, VolDown and Assistant sent nothing on Windows or Android. Assistant likely uses Google's ATV voice GATT service and needs a custom BLE listener (planned). Confirm the remote's BT name with `bluetoothctl info`. The YouTube and Netflix app ids are guesses.
- Mode switcher and Steam launch through gamescope: untested.
- Chrome Flatpak policy path is unverified. YouTube TV user-agent mode is experimental.
- Waydroid apk installs from the system service are untested.
- Shell stubs: Jellyfin sign-in UI, navigation sounds, translations, loading Customizations.
- Phone remote: shows a one-time certificate warning, and QR scanning on the phone works in Android Chrome only.
- All Python services use `dbus-fast` (the `faction.common.bus` helper chooses the system or session bus per component; device daemons are on the system bus, see docs/USERS.md §4).
- Nothing has run as a real booted system yet: services, units, polkit/D-Bus policies, greetd/PAM passkey flow and the plymouth handoff are only unit-tested. Expect first-boot bugs.

## Build, run, test
```bash
git clone https://github.com/Tox-EyE-CeaZY/F4CTi0N-OS && cd F4CTi0N-OS
pip install pytest pytest-asyncio pytest-aiohttp cryptography dbus-fast evdev pyudev aiohttp qrcode pillow PySide6
sudo apt-get install -y libegl1 libgl1 libxkbcommon0 libfontconfig1 dbus nodejs   # headless Qt + browser JS tests
QT_QPA_PLATFORM=offscreen python -m pytest -q          # ~290 tests, ~40 s

# See the shell without any daemons (mock data), e.g. in a window:
cd shell && python -m faction_shell --mock --no-dbus --windowed --size 1920x1080 [--greeter | --setup | --page home|apps|media|games|settings|switcher|remap]
# Headless screenshot: add  --screenshot out.png --screenshot-delay 5000   with QT_QPA_PLATFORM=offscreen

# Build the OS image locally (needs podman; large download):
sudo podman build -f image/Containerfile -t localhost/faction:dev .
sudo bootc switch --transport containers-storage localhost/faction:dev   # on an existing Bazzite/Fedora Atomic box
```
CI (`.github/workflows/`): `build-image.yml` (push to main + daily: tests, then builds/pushes KDE and GNOME images to GHCR), `release.yml` (manual: **Actions → Release → version**, creates a GitHub Release and builds both ISOs onto it via `build-iso.yml`), `tests.yml` (PRs), `browser-crx.yml` (signed Chrome extension), `addons-index.yml` (builds `addons/index.json`). The GHCR packages must be public so installed machines can pull updates.

**Installing:** download an ISO from Releases, write it to USB. `…-interactive.iso` is a normal installer; `…-autoinstall-ERASES-DISK.iso` needs no keyboard/mouse (erases the largest internal disk after a 30 s countdown; made for the MacBook with the broken keyboard). Mac: hold Option at the chime and pick EFI Boot. See docs/BUILD.md.

**CI history / gotchas found so far:** don't install Fedora's `bluez` over Bazzite's `terra-bluez`; scripts need exec bits (the shared mount drops them: `chmod +x`); dracut in a container can fail on `/root`, so the initramfs rebuild is non-fatal; the `BROWSER_EXTENSION_KEY` secret works with or without PEM header lines.

## Secrets
- **Browser extension signing key:** kept outside the repo (project files `secrets/`; `.gitignore` excludes `secrets/`). Never commit it. It is already set as the GitHub Actions secret `BROWSER_EXTENSION_KEY`; keep a copy of the .pem somewhere safe, because losing it changes the extension ID.
- Extension ID: mokjfccjecogefgboilnhdkgbcpimamh

## Later to-dos
- **Research:** how the onn Google TV remote stores and sends its IR codes (TV power/volume). Capture its Bluetooth traffic while an Android TV box programs it (btmon/HCI snoop, Android "Bluetooth HCI snoop log"), look for the vendor GATT service used for IR learning/presets, and check whether the host can set a TV code set and trigger a transmit. Same question for the Siri Remote (gen 2/3 IR). Outcome decides whether the TV can be powered through the remote instead of a USB IR/CEC adapter.
- TV power control on sleep/wake: either a USB CEC adapter (Pulse-Eight, libcec) or a USB IR transmitter + LIRC (old LG plasma ignores CEC but takes its IR codes; need discrete on/off codes). The 2015 MacBook HDMI has no CEC. The onn/Siri remotes' built-in IR can't be driven from the host (private BLE protocol).
- A UI SDK so apps match the F4CTi0N look and feel (glass components, themes, remote helpers).
- An ATV voice/Assistant BLE listener, HDMI-CEC remotes, and Siri Remote gen 2/3.
- Better DRM paths for streaming services.
- Real suspend with wake-from-Bluetooth on the MacBook (deferred).
- AirPlay audio out to an AirPort Express: PipeWire RAOP sink, with video delayed by the reported sink latency for lip sync. Games will lag, so warn there.

## Decisions log
Fedora Atomic base · Qt Quick UI · Waydroid optional · Chromium + TV overlay · two hardware tiers · public GitHub repo with CI-built updates · Apps vs Customizations add-ons · Xbox-style profiles · KDE default desktop · tvOS + Google TV look with a touch of PlayStation.

## Key docs in the repo
docs/ARCHITECTURE.md, IPC.md, PACKAGE-FORMAT.md, REMOTE-API.md, USERS.md, ADDONS.md, sdk/README.md, and the per-component READMEs (input, media, browser).
