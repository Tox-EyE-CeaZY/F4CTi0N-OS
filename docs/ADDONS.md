# Add-ons: Apps and Customizations

An **add-on** is anything installable from the software center, a `.faction`/`.zip` file, a GitHub
repo, or a phone QR code. There are two kinds, and one add-on can bundle both:

| Kind | What it does | Manifest |
|------|--------------|----------|
| **App** | Something you open from the Apps row: web, native, Flatpak or Android | `type` + `entry` |
| **Customization** | Changes how the OS works or looks | `customizations: [...]` |
| **App + Customization** | e.g. an anime tracker app that also syncs to MyAnimeList and adds a Home row | both |

## Customization types
| `type` | Runs | Risk | Use for |
|--------|------|------|---------|
| `theme` | nothing (data) | low | colors, accent, glass tint/blur, wallpaper, font: `theme/theme.json` |
| `provider` | executable, on demand (8 s limit) | medium | extra Home rows and search results (`rows`, `search <q>` → JSON) |
| `hook` | executable per event (10 s limit) | medium | react to `boot`, `profile.signed_in`, `app.launched`, `app.exited`, `media.started`, `media.progress`, `media.finished`, `usb.added`, `download.finished` |
| `shell-plugin` | QML inside the TV shell | high | new UI in a slot: `home.row`, `home.hero`, `settings.page`, `quickmenu.tile`, `overlay`, `player.overlay` |
| `service` | executable, always on during the TV session (nice 10) | high | background integrations |

Provider output: `{"rows":[{"title","items":[{"title","subtitle"?,"image"?,"action"}]}]}`,
action = `{"type":"url","url"}` | `{"type":"app","id","args"?}` | `{"type":"media","url"}`.
Hook input (stdin): `{"event","data","time"}`. Every executable gets `FACTION_APP_ID`,
`FACTION_APP_DATA` (per profile), `FACTION_REMOTE_API`.

## Warnings (never silent)
Risk is computed by the OS from the package (`src/faction/pkg/risk.py`); the manifest can only
add warnings (`"warnings": [...]`), never lower the level.
- Any customization → warning that it changes the system from stock, plus how to undo it (Safe Mode).
- `shell-plugin`/`service` → **high**: can break Home/menus or slow the system.
- `native` apps → medium (unsandboxed). Web/Flatpak/Android apps → low.
- Not in the official index (or official id but downloaded from a different repo) → "not from the official list".
- Updates may not raise risk: an update that adds riskier parts is held as `needs_review`
  until the user confirms it.
Install contract: anything not low-risk-and-official needs `accept_risk: true`, which callers
send only after showing the warnings (`org.faction.Packages.Install` JSON arg).

## Safe Mode (undo a broken customization)
All customizations are skipped when any of these is true:
- kernel arg `faction.safe=1` (boot menu entry), or the session sees **Back held during startup**
  and writes `$XDG_RUNTIME_DIR/faction/safe-mode`;
- the shell crashed 3 times in a row (session calls `custom.shell_started()`, shell calls
  `custom.shell_healthy()` after ~30 s on Home);
- `faction-pkg safe-mode on`.
Settings → Customizations lists each one with an on/off switch (per profile) and Remove.

## Per profile vs shared
Add-on files are installed once for the device (`/var/lib/faction/apps/<id>`). Enabled/disabled
state, app data and sign-ins are per profile (`~/.config/faction/customizations.json`,
`~/.local/share/faction/appdata/<id>`).

## Official index (software center)
`addons/index.json` in the OS repo, built by CI from `addons/entries/*.json` (one file per
add-on, submitted by PR). See `addons/README.md`. Devices fetch it every 6 h; extra community
indexes can be added in settings (`store.indexes`), and are labelled unofficial.
Install from the store: `faction-pkg install store:<id>` (resolves to the add-on's GitHub repo).
