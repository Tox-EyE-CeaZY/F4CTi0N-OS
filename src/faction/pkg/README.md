# faction.pkg

App manager for F4CTi0N. Contract: `docs/PACKAGE-FORMAT.md`, D-Bus `org.faction.Packages` in `docs/IPC.md`.

| Module | Job |
|---|---|
| `manifest.py` | `faction.json` parse/validate, version compare (mirrors `sdk/schema/faction.schema.json`) |
| `detect.py` | classify files, scan `.zip` bundles (depth ≤ 3), zip-slip/zip-bomb guards, folder/USB scan |
| `sources.py` | local file / https URL / GitHub repo / `faction://install?src=` → file; GitHub Releases + `latest.json`; ETag cache, sha256 check |
| `installer.py` | install `.faction`, `.zip`, `.flatpak`, `.flatpakref`, `.apk` (Waydroid); atomic swap; remove |
| `registry.py` | `~/.local/share/faction/apps.json` |
| `updates.py` | add-on update check/apply, `updates.interval_hours`, skips running apps |
| `launch.py` | run web (Chromium `--app` + TV overlay), native, flatpak, android; sets inputd profile; app env |
| `service.py` | D-Bus service + periodic update loop |
| `nativehost.py` | Chromium native-messaging host for "downloaded file is an app → install?" |
| `cli.py` | `faction-pkg` |

Run: `python3 -m faction.pkg --help`. Tests: `pytest tests/pkg`.

Env given to every app: `FACTION_APP_ID`, `FACTION_APP_DIR`, `FACTION_APP_DATA` (persistent, survives updates),
`FACTION_REMOTE_API` (`ws://127.0.0.1:7381/api`), `FACTION_INPUT_PROFILE`, `FACTION_TIER`.

Integration notes (owned elsewhere):
- `/usr/bin/faction-pkg` → `exec python3 -m faction.pkg "$@"`.
- `faction-pkg.service` (user, `Type=dbus`, `BusName=org.faction.Packages`, `ExecStart=/usr/bin/faction-pkg serve`, `PartOf=faction-tv.target`).
- `faction-update` timer may call `faction-pkg update --all --if-due` instead of relying on the service loop.
- Tier is read from `$FACTION_TIER`, `$XDG_RUNTIME_DIR/faction/tier` or `/etc/faction/tier` (session should write the runtime file).
- Native-messaging host manifest `org.faction.pkg` → wrapper that runs `faction-pkg native-host`; extension id in `allowed_origins`.
