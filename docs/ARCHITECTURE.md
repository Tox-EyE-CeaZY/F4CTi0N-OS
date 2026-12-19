# F4CTi0N OS — Architecture

Working name: **F4CTi0N**. Installable, immutable, Linux-based TV/media OS for PCs and old Macs.
Everything here is the contract that parallel workstreams build against. Change it by PR, not silently.

## 1. Goals (from the spec)

- Boots fast, straight into a TV interface. No desktop flash, no login.
- Remote-first: Apple TV touch remote, onn Google TV remote, Apple IR remote, any HID/IR remote via "learn" mode, game controllers, phone-as-remote via QR.
- Media: Jellyfin, local media, USB auto-discovery, web players (YouTube etc.), full controller-usable browser.
- Games: Steam via gamescope, auto-detected games, anything pinnable from Apps.
- Android TV apps via Waydroid (optional, full tier only).
- Community apps: own package format + SDK, `.zip` auto-detection, Flatpak, GitHub-sourced updates.
- Auto-everything: network, Bluetooth, controller pairing (proximity-based), drivers.
- SteamOS-style "Switch to Desktop" with zero cost while in TV mode.
- Modern look: liquid glass; tvOS + Google TV with a touch of PlayStation.

## 2. Hardware tiers (decided at every boot, automatically)

| Tier | Detection | Compositor | Features |
|------|-----------|-----------|----------|
| **full** | Vulkan device present (`vulkaninfo --summary` succeeds with a non-llvmpipe GPU) | `gamescope` (embedded, `-e`) | Everything: games, Steam, Waydroid, real-time blur glass |
| **lite** | No usable Vulkan (e.g. 2010 Mac mini, NVIDIA 320M on nouveau) | `cage` (wlroots kiosk) | Media, Jellyfin, browser, apps, IR/BT remotes. No gamescope/Steam/Waydroid. Glass = static tint, no live blur |

Override: kernel arg `faction.tier=full|lite` or `/etc/faction/tier`.

Reference devices:
- **Final target:** 2015 MacBook Pro 13" i5 (Iris 6100 → full tier, Broadcom BCM4350 Wi-Fi/BT, no IR, broken keyboard/trackpad → first boot must be 100% controller/remote/phone driven).
- **Lite test:** 2010 Mac mini (Macmini4,1, 64-bit EFI, NVIDIA 320M, Apple IR receiver via kernel `appleir`).

## 3. Base OS

- **Bazzite** (`ghcr.io/ublue-os/bazzite:stable`) as the bootc base. It already ships: gamescope, Steam, Waydroid, KDE Plasma (our desktop mode), xpadneo/xone (Xbox), Broadcom `wl`, Mesa, ostree rollback, Flatpak.
- Our layer (`image/Containerfile`) adds: F4CTi0N code, PySide6/Qt 6, cage, greetd, mpv, Chromium, ir-keytable/v4l-utils, our systemd units, udev rules, and strips/disables services that slow boot.
- Image published to `ghcr.io/<owner>/faction:stable` by CI. Installed machines track that tag.
- Installer ISO built in CI with `bootc-image-builder` (anaconda-iso). The installer must be completable with a controller (kickstart: auto-partition whole disk after a single confirm). Unattended variant also provided.

### Boot path (target: power → TV home < 10 s on SSD)

```
firmware → systemd-boot/grub (timeout 0) → kernel (quiet, splash) → plymouth (F4CTi0N logo)
→ greetd (autologin user "tv") → faction-session → [gamescope|cage] → faction-shell
```
- `faction-session` picks tier, starts the compositor + shell. Shell is a single process; daemons are `systemd --user` services started in parallel and are not on the critical path (shell renders home immediately, fills rows as daemons answer).
- Disabled at boot: anything not needed (e.g. `NetworkManager-wait-online`, `ModemManager`, cups, abrt, KDE services). Measured with `systemd-analyze critical-chain` in CI QEMU smoke test.

## 4. Sessions & desktop mode

- `/usr/bin/faction-session` is the greetd command. Loop:
  1. read `/var/lib/faction/next-session` (`tv` default, or `desktop`) and clear it (one-shot, like SteamOS).
  2. `tv` → `faction-session-tv` (gamescope/cage + shell). `desktop` → `startplasma-wayland`.
  3. On exit, loop.
- "Switch to Desktop" in Settings writes `desktop` and quits the TV session → **nothing of TV mode keeps running**. Desktop has a "Return to TV" icon that writes `tv` and logs out.
- Daemons are bound to `faction-tv.target` (user) and stop with the TV session.
- **Desktop choice.** The first "Switch to Desktop" asks which desktop to use (Settings can change it later). `org.faction.Desktop` (`session/desktop.py`): **KDE Plasma** (default, recommended: best paired with gamescope/Steam), **GNOME** (full image variant `…-gnome`, switched via `bootc switch` + reboot), or Xfce/Cinnamon/Budgie (layered with rpm-ostree, marked advanced). CI builds both the KDE and GNOME images.

## 5. Components

All Python code lives in one package `src/faction/` (Python 3, Fedora RPM deps only). Shell is PySide6 + QML.

| Component | Path | Runs as | Purpose |
|-----------|------|---------|---------|
| `faction-shell` | `shell/` | TV session process | The UI. Home, apps, media, games, settings, pairing, notifications, OSK |
| `faction-inputd` | `src/faction/input` | system service (user `faction`) | Reads all input devices (evdev), IR (rc-core/`appleir`), maps to F4CTi0N actions, emits a virtual uinput "F4CTi0N Remote", learn mode, remote API for apps |
| `faction-paird` | `src/faction/pairing` | system service | BlueZ auto-pairing: if no usable input device, scan BT (+IR listen), auto-pair nearest gamepad/remote by RSSI |
| `faction-mediad` | `src/faction/media` | system service (+ per-profile Downloads sorter) | USB auto-mount watch, media index (SQLite), package discovery on USB roots, Downloads auto-sort |
| `faction-pkg` | `src/faction/pkg` | CLI + user service | Install/remove/update apps: `.faction` packages, `.zip` bundles (auto-detect), Flatpak, `.apk` → Waydroid, GitHub install |
| `faction-remote` | `src/faction/remote` | system service | Phone remote web app (QR pairing), keyboard, touchpad, GitHub-install-by-phone; also local WebSocket remote API |
| `faction-updater` | `src/faction/updater` | user timer + root helper | OS (`bootc upgrade`), Flatpak, add-on updates on a schedule |
| Jellyfin | `src/faction/jellyfin` | lib used by shell | Server discovery, auth, "Continue watching"/"Next up" rows; playback via Jellyfin Media Player Flatpak or mpv |
| Games | `src/faction/games` | lib used by shell | Steam library scan (VDF/ACF), `.desktop` apps scan, launch through gamescope |
| Browser overlay | `browser/extension` | Chromium extension | Spatial nav, controller cursor, OSK, TV CSS, download → install prompt (native messaging to `faction-pkg`) |
| SDK | `sdk/` | dev tool | `faction-sdk init/build/validate`, manifest schema, example apps |

## 6. IPC

One rule: **D-Bus** (device daemons on the system bus, per-profile parts on the session bus; docs/USERS.md §4), well-known names `org.faction.<Component>`, object path `/org/faction/<Component>`. Full method/signal list in `docs/IPC.md`. Shell talks only D-Bus; daemons never import shell code. Third-party apps use either D-Bus or the WebSocket remote API (`docs/REMOTE-API.md`).

Shared paths (`src/faction/common/paths.py` is the single source):
- Config: `~/.config/faction/` (`settings.json`, `remotes/*.json`, `jellyfin.json`)
- State/data: `~/.local/share/faction/` (`media.db`, `apps/<id>/`, `pins.json`)
- System config: `/etc/faction/`, read-only defaults `/usr/share/faction/`
- Runtime: `$XDG_RUNTIME_DIR/faction/`
- Downloads: `~/Downloads/{Videos,Music,Images,Files,Apps}`

## 6b. Profiles (Xbox-style)

Each profile is a real Linux user: separate browser history, app/game sign-ins, Steam account, Jellyfin login, settings. Apps/games install once and are shared. Profile picker + fast switching via greetd. Full contract: **docs/USERS.md**.

## 6c. Boot animation & seamless handoff

Plymouth theme `faction`: two wings spinning (three-dot-menu-morph style) that merge into the F4CTi0N logo when boot finishes. Exact geometry and timing: **image/plymouth/SPEC.md**. Plymouth → greetd → shell/greeter. Plymouth quits with `--retain-splash`; the shell's first frame is the same logo on the same background and animates into Home (or the profile picker), so there is no black flash or text between boot and TV. Compositor and shell start on the same DRM device plymouth used.

## 7. Input model

Every device is normalized to **F4CTi0N actions**: `up down left right select back home menu play_pause next prev vol_up vol_down mute power search keyboard`, plus `pointer(dx,dy)`, `scroll(dx,dy)`, `swipe(dir)`, `text(str)`.

- inputd re-emits actions as standard Linux keys on a uinput device (`KEY_UP… KEY_ENTER, KEY_ESC, KEY_HOMEPAGE, KEY_PLAYPAUSE…`) so **any** app (Chromium, mpv, Kodi, Jellyfin MP) works with any remote without knowing about F4CTi0N. That is the "tell other apps how to use remotes" layer #1.
- Layer #2: apps declare `input` in their manifest (`dpad`, `pointer`, `gamepad`, `keyboard`); inputd switches the active profile when the app is focused (e.g. touchpad → pointer for browser, → d-pad for the shell).
- Layer #3: rich API (D-Bus `org.faction.Input` / WebSocket) for apps that want raw actions, touch swipes, or OSK.
- Learn mode ("program a remote"): shell asks inputd to capture the next keycode/scancode from any device and bind it to an action; stored in `~/.config/faction/remotes/<device-id>.json`. Built-in profiles ship in `/usr/share/faction/remotes/` (Apple TV Siri Remote, Apple IR remote, onn remote, Xbox, DualShock/DualSense, generic CEC/IR).
- Gamepads: A=select, B=back, Guide=home, Start=menu, sticks/dpad=nav, triggers=page.
- HDMI-CEC (TV remote over HDMI) where hardware supports it (`cec-ctl`) — bonus, not required on Macs.

## 8. Auto-pairing

paird state machine:
```
idle ──(no usable input device for 5 s at boot / last device lost)──▶ seeking
seeking: BT discovery on (LE+BR/EDR) + IR listen (if rc device exists) + show "Pairing" overlay
  for each discovered device: classify (gamepad / remote / keyboard / mouse) by class-of-device,
  appearance, name patterns; candidate if RSSI ≥ −60 dBm (≈ within 1–2 m) or user selects it
  → pair, trust, connect → inputd sees it → idle
```
Also runs on demand from Settings → Remotes & Controllers. Never auto-pairs audio devices or phones.

## 9. Apps & packages (`docs/PACKAGE-FORMAT.md`)

- `.faction` = zip with `faction.json` manifest at root. `.zip` = scanned for a `faction.json` anywhere inside (or a `.faction`, `.flatpak`, `.flatpakref`, `.apk`). Single-file installers = `.faction`, `.flatpak`, `.flatpakref`, `.apk`.
- Manifest declares id, name, version, type (`web` | `native` | `flatpak` | `android`), entry, icon/banner, input modes, and `update` source (`{"type":"github","repo":"owner/name"}` or `{"type":"url","url":"…/latest.json"}`).
- Discovery sources: `~/Downloads` (browser downloads), USB drive roots, QR/phone GitHub install. Each → shell shows "Install <App>?" prompt. Never installs silently.
- Installed into `~/.local/share/faction/apps/<id>/`, launched via `faction-pkg run <id>`.

## 10. Updates

- **OS:** CI pushes `ghcr.io/<owner>/faction:stable`. `faction-update.timer` (every 6 h + 5 min after boot) runs `bootc upgrade` (download + stage only). Applied on next reboot; shell shows "Update ready". Rollback: `bootc rollback` (exposed in Settings and in boot menu).
- **Flatpaks:** `flatpak update -y --noninteractive` on the same timer.
- **Add-ons:** `faction-pkg update --all` checks each manifest's `update` source (GitHub Releases API: newest release asset matching `*.faction`).
- Metered/active playback: updates defer while media is playing.
- **Changelogs.** CI writes `/usr/share/faction/changelog.json` into every image: `[{version, date, items:[{type: new|improved|fixed, text}]}]` (from `CHANGELOG.md` "Unreleased"/version sections plus commit subjects since the previous image; `ci:`/`test:`/`chore:` commits are skipped). When an update is staged, the updater copies the staged deployment's changelog to `/var/lib/faction/staged-changelog.json`, so "Update ready" can show what's coming. After rebooting into a new version, the shell shows a **What's new** card once per profile (last seen version in `~/.local/state/faction/seen-version`). Add-on updates show the GitHub release notes (stored as `changelog` in the app registry). Setting `updates.show_changelog` (default on, per profile) turns the pop-ups off; changelogs stay available in Settings → System → Updates.

## 11. UI design language

- 1080p logical canvas, scaled to output (720p–4K). 10-foot rules: min 28 px text, focus always visible, everything reachable by d-pad.
- **Glass:** surfaces = blurred backdrop (Qt `MultiEffect` blur) + 8–14% white tint + 1 px inner highlight + soft shadow. Focused item: scales 1.08, lifts with parallax tilt (tvOS) and glow ring (PlayStation). Lite tier: same visuals minus live blur.
- **Home:** top hero "shelf" (tvOS) with full-bleed artwork of focused item; below, horizontal rows (Google TV): Continue Watching, Apps, Games, Jellyfin, USB Media, Recommended. Top bar: profile, search, notifications, clock, settings.
- **PlayStation touch:** control-center style quick menu on Home-long-press (volume, BT, sleep, desktop switch), subtle ambient particle wave background.
- Sound: soft navigation ticks (toggleable).

## 12. Repo layout

```
docs/                 ARCHITECTURE, IPC, PACKAGE-FORMAT, REMOTE-API, BUILD
image/                Containerfile, build scripts, rootfs overlay (systemd units, udev, greetd)
shell/                faction-shell: main.py + qml/
src/faction/            Python package: common, session, input, pairing, media, pkg, remote, updater, jellyfin, games
browser/extension/    Chromium TV overlay extension + native messaging host manifest
sdk/                  faction-sdk CLI, JSON schema, example apps
tests/                pytest unit tests (no hardware needed: fake evdev/D-Bus)
.github/workflows/    image build+push, ISO build, release, tests
```

## 13. Milestones

1. **M1 (this release):** image + ISO, session/tiers, shell (home, apps, media, settings, pairing), inputd, paird, mediad, Jellyfin rows, browser + overlay, phone remote, package installer, updater, CI.
2. **M2:** Steam/gamescope deep integration (mode flipping, game detection polish, per-game settings), Waydroid setup wizard + Android apps in the Apps row.
3. **M3:** Community app store index, profiles, CEC, more remote profiles, theming.

## 14. Known risks

- Apple TV Siri Remote touchpad over Bluetooth on Linux: buttons work as HID; touch surface support is partial and kernel-version dependent. inputd treats touch as best-effort and falls back to clicks.
- Widevine/DRM: Chromium has no Widevine by default; Netflix-class DRM needs Google Chrome (Flatpak, optional install in Settings). Browser overlay extension works in both.
- 2010 Mac mini: nouveau on 320M is slow; lite tier avoids blur shaders and caps animations.
- MacBook Pro 2015 Broadcom: handled by Bazzite's `wl` driver; verify on hardware.
