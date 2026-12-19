# F4CTi0N app package format

## Files F4CTi0N recognizes as installable
| File | Handling |
|------|----------|
| `*.faction` | Native F4CTi0N package (zip with `faction.json` at root) |
| `*.zip` | Bundle: searched (depth ≤ 3) for `faction.json`, then any `*.faction`, `*.flatpak`, `*.flatpakref`, `*.apk`. First match wins; several → user picks |
| `*.flatpak` / `*.flatpakref` | `flatpak install --user` |
| `*.apk` | Waydroid (`waydroid app install`) — full tier only |
| `faction://install?src=<url>` / GitHub repo URL | Resolve latest GitHub release asset `*.faction` (else `*.zip`) |

Sources scanned: `~/Downloads` (incl. browser downloads), root of every USB volume, phone/QR install.
F4CTi0N never installs without an on-screen confirmation.

## faction.json
```json
{
  "id": "io.github.alice.tubeviewer",
  "name": "Tube Viewer",
  "version": "1.2.0",
  "type": "web",
  "entry": "https://www.youtube.com/tv",
  "icon": "icon.png",
  "banner": "banner.png",
  "description": "Lean-back YouTube",
  "category": "video",
  "input": ["dpad", "keyboard"],
  "permissions": ["network"],
  "update": { "type": "github", "repo": "alice/tubeviewer", "asset": "*.faction" },
  "min_faction": "1.0"
}
```
- `id`: reverse-DNS, `[a-z0-9._-]`.
- `type`:
  - `web` — `entry` is a URL or a local `index.html`; opened in a Chromium app window (`--app=`) with the TV overlay.
  - `native` — `entry` is an executable path inside the package; run under the compositor.
  - `flatpak` — `entry` is a Flatpak ref (`com.example.App`), `remote`/`flatpakref` optional.
  - `android` — `entry` is an APK inside the package.
- `input`: modes the app wants; first is default. `dpad|pointer|gamepad|keyboard|passthrough`.
- `update`: `github` (Releases API, newest non-prerelease, first asset matching `asset` glob) or `url` (`latest.json` → `{version, url, sha256}`).
- `icon` 512×512 PNG, `banner` 1920×1080 or 16:9 PNG/JPG (hero shelf art).

Install location: `~/.local/share/faction/apps/<id>/` (extracted), metadata in `~/.local/share/faction/apps.json`.
Version comparison: PEP 440-ish / semver.
