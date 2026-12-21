# Profiles & multi-user (Xbox-style)

Every profile is a **real Linux user**. Isolation comes from the OS rather than from each app:
own home, own browser history/cookies, own Steam/YouTube/Netflix/Jellyfin sign-ins, own Flatpak data, own settings.
This is the Xbox model (profiles fully separate), not the tvOS one (shared app sign-ins).

## 1. Accounts
- Profile users: normal accounts `uid ≥ 1000`, member of groups `faction input video audio render`. Login name is generated (`p1`, `p2`, …); the display name, avatar, accent color and optional PIN live in `~/.config/faction/profile.json` and a public copy in `/var/lib/faction/profiles/<user>.json` (for the picker).
- `faction-greeter` system user runs the profile picker. `faction` system user runs device daemons.
- Guest profile: ephemeral user, home on tmpfs, wiped at sign-out.
- Create/remove/edit profiles: `org.faction.Accounts` (system bus, below), backed by `useradd`/`userdel` through a root helper. No keyboard needed: name via OSK or phone, avatar from a built-in set.
- **Passkey (Xbox-style), optional per profile.** 6 inputs, entered with whatever is in your hand:
  - controller: any of A B X Y, LB RB, d-pad ↑↓←→ (shown as glyphs as you press them), like an Xbox passkey;
  - remote: d-pad + select on an on-screen number pad, or number keys if the remote has them;
  - phone: number pad on the phone remote.
  Stored as a salted hash of the normalized sequence (`a b x y lb rb up down left right 0-9`) in `/var/lib/faction/profiles/<user>.pin` (root:faction 0640), checked by the greeter via PAM (`pam_exec` → `faction-pin-check`). A profile can require it "always", "only when switching from another profile", or never. 5 wrong tries → 30 s cooldown.
- **Controllers and remotes sign you in.** Every input device has a stable `device_id` from inputd. Linking:
  - first time a controller is used on the picker or in setup, "Link this controller to <name>?" (one press);
  - on the picker, pressing Guide/Home on a linked controller selects that profile (passkey if required);
  - a new, unlinked controller connecting while someone is signed in shows a small toast: "Who's this? <avatars> / Guest", like Xbox. Choosing someone else offers a profile switch.
  - Remotes are usually shared, so they are not linked by default (setting per device).
- **Creating profiles (no keyboard needed):** first boot runs a short setup: language → network (if not wired) → "Who's watching?" → name (OSK, or type on phone via the QR remote) → avatar + accent color → optional passkey → optional "sign in to your services now" (Jellyfin, Steam, YouTube opens in the browser) → Home. "Add profile" tile is always on the picker; Guest is one tap.
- Parental flag per profile (M3): content rating limits, app allow-list.

## 2. What is per-profile vs shared
| Per profile (in `$HOME`) | Shared (device-wide) |
|---|---|
| Browser profile (`~/.config/chromium`, history, cookies, passwords, extensions state) | Installed OS, drivers, Flatpak **apps** (system install) |
| Flatpak app **data** (`~/.var/app/…`) | Installed F4CTi0N apps: `/var/lib/faction/apps/<id>/` (install once, everyone sees it) |
| F4CTi0N app data: `~/.local/share/faction/appdata/<id>/` (`$FACTION_APP_DATA` passed to apps) | Steam game files: shared library `/var/lib/faction/steam-library` (setgid `faction`), each profile adds it as a library folder |
| Steam account, saves, settings (`~/.local/share/Steam`) | USB media index, Wi-Fi/Bluetooth pairings, remotes/learned buttons |
| Jellyfin server login + user, Continue Watching | Phone-remote pairing tokens (device trust), updates |
| Pins/home row layout, settings, theme, accent | Downloads? **no** — per profile `~/Downloads/{Videos,Music,Images,Files,Apps}` |
| Waydroid: Android user per profile (M2: `pm create-user`, switched on sign-in) | Waydroid container + installed APKs |

Rule for every component: **sign-ins and history go in `$HOME`; installs go in the shared location.** Never write user data under `/var/lib/faction`.

## 3. Sessions, greeter, switching
```
boot → plymouth ──▶ greetd
  ├─ exactly one profile, no PIN, auto sign-in on  → initial_session as that user → TV shell (no picker)
  └─ otherwise → faction-greeter (picker) ──greetd IPC──▶ session for chosen user → TV shell
switch profile (Home long-press → Switch profile, or Guide button on a controller tied to another profile)
  → shell writes target to $XDG_RUNTIME_DIR/../faction-switch-to (via org.faction.Accounts.RequestSwitch)
  → current TV session exits cleanly (apps closed, Steam shut down)
  → greeter starts, sees the pending target, signs it in immediately (PIN prompt if set)
```
- The greeter is the same QML codebase as the shell (`faction-shell --greeter`), same compositor, same background, so switching looks like one continuous animation (profile avatar zooms into Home). Target: switch < 3 s.
- Only one profile is active at a time (one screen, one seat). Background profile sessions are not kept running (keeps old hardware fast).
- Controllers/remotes can be **linked to a profile** (Settings → Profile → Linked controllers). Pressing Guide on a linked controller from the picker signs in that profile; on Home it offers "Switch to <name>?".

## 4. Device daemons move to the system bus
Because they must keep working across profile switches, these run once per machine as the `faction` system user and use the **system bus** (policy in `/usr/share/dbus-1/system.d/org.faction.conf`, allow group `faction`):
`org.faction.Input`, `org.faction.Pairing`, `org.faction.Media`, `org.faction.Remote`, `org.faction.Updater`, `org.faction.Accounts`, and the install side of `org.faction.Packages`.
Per-profile (session bus, run inside the TV session): `org.faction.Shell`, Jellyfin/games libs, browser, app launching (`org.faction.Packages.Launch` is forwarded to the session by the shell).

`org.faction.Media` indexes USB volumes device-wide; Downloads sorting runs per profile (small user service `faction-downloads`).

## 5. org.faction.Accounts (system bus)
- `ListProfiles() -> s` JSON `[{user, name, avatar, accent, has_pin, guest, linked_devices:[id]}]`
- `CreateProfile(json: s) -> s` user · `UpdateProfile(user: s, json: s)` · `DeleteProfile(user: s)` (asks shell to confirm)
- `SetAvatarImage(user: s, path: s) -> s` copies a picture from the profile's home or a USB drive to `/var/lib/faction/profiles/avatars/` (512 px PNG) and returns the new `avatar` (a `file://` URL)
- `SetPin(user: s, pin: s)` / `ClearPin(user: s)`
- `LinkDevice(user: s, device_id: s)` / `UnlinkDevice(...)`
- `RequestSwitch(user: s)` — "" = show picker
- `ActiveProfile() -> s`
- Signals: `ProfilesChanged()`, `ActiveChanged(user: s)`

## 6. Per-component impact
- **Shell:** greeter mode (`--greeter`, talks greetd IPC via `$GREETD_SOCK`), profile picker, create-profile flow, switcher in quick menu, avatar in top bar, everything reads per-user settings.
- **Browser:** profile = Linux user, so separate history is automatic. Launcher must use `~/.config/chromium` (default) and never a shared `--user-data-dir`. Guest runs a normal (non-incognito) profile: the guest home is on tmpfs and wiped at sign-out, so history never persists while downloads and add-on prompts still work.
- **Packages:** app files install to `/var/lib/faction/apps/` (system service, group `faction`), per-user state in `apps.json` under `~/.local/share/faction/` only for pins/data. Launch sets `FACTION_APP_DATA=~/.local/share/faction/appdata/<id>`. Flatpaks install `--system`.
- **Jellyfin/games:** config per `$HOME` (already). Steam: add shared library folder on first run; Steam sign-in per profile.
- **Phone remote:** device-level service; phones pair to the TV, not to a profile. Phone UI shows the active profile and can switch profiles (PIN entered on phone). Typed text goes to whoever is active.
- **Input/pairing:** device-level; add "link to profile" metadata.
