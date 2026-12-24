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
  "kind": ["app"],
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
- `update.tag_prefix` (github, optional): only releases tagged `<tag_prefix><version>` count, for a repo that publishes several add-ons (F4CTi0N's own add-ons in `addons/src/` use this).
- `icon` 512×512 PNG, `banner` 1920×1080 or 16:9 PNG/JPG (hero shelf art).

Install location: `~/.local/share/faction/apps/<id>/` (extracted), metadata in `~/.local/share/faction/apps.json`.
Version comparison: PEP 440-ish / semver.

## Add-on kinds: Apps and Customizations
`kind` is a list: `["app"]`, `["customization"]`, or `["app", "customization"]` (an app may bundle customizations).

- **App**: something you launch (tile in Apps).
- **Customization**: changes how the OS looks or behaves. Declared in `customizations`:
```json
"customizations": [
  { "type": "theme",       "path": "theme/" },            // colors, glass, fonts, sounds, wallpaper
  { "type": "home_row",    "path": "rows/anime.qml" },    // adds a row to Home (e.g. MyAnimeList "Continue watching")
  { "type": "provider",    "path": "providers/mal.py" },  // content provider: search/metadata/"watch on" links into apps
  { "type": "qml_override","target": "Home", "path": "qml/Home.qml" },
  { "type": "service",     "exec": "bin/daemon" },        // background helper in the user session
  { "type": "system",      "path": "system/" }            // files outside the sandbox (keymaps, udev, configs)
]
```
Customizations can interlink apps, e.g. a provider that maps a MyAnimeList entry to "watch in <app>" actions offered by other installed apps (apps declare `"handles": ["anime:watch", "video:url"]`).

### Risk levels and warnings
Computed by faction-pkg from what the add-on declares (never trusted from the author):
| Level | Triggers | What the user sees before install |
|-------|----------|-----------------------------------|
| **safe** | app only, theme, home_row | normal install prompt |
| **caution** | provider, service, network access from a customization | yellow notice: "This add-on runs code in the background and can change what you see." |
| **unsafe** | qml_override, system | red full-screen warning: "This can break F4CTi0N or change it in ways that stop it working. Updates to F4CTi0N may also break it." Requires holding Select for 2 s to confirm. Shown again when the add-on updates. |

Safety net: holding **Back + Home for 10 s** (or `faction.safe=1` in the boot menu) starts in **Safe Mode** with all customizations disabled; Settings → Add-ons can remove them. Customizations are disabled automatically if the shell crashes 3 times in a row after enabling one.

## Add-on index (the built-in catalog)
The OS repo has `addons/` with one folder per official/community add-on (manifest + assets, or a pointer to the add-on's own GitHub repo). CI builds `addons/index.json` and publishes it with each image build; the Store app (software center) reads it from
`https://raw.githubusercontent.com/<owner>/<repo>/main/addons/index.json`.
```json
{ "version": 1, "generated": "2026-12-19T00:00:00Z",
  "addons": [ { "id": "...", "name": "...", "kind": ["app"], "risk": "safe",
                "summary": "...", "icon": "https://...", "source": {"type":"github","repo":"alice/tubeviewer"},
                "categories": ["video"], "verified": true } ] }
```
- Users can add extra indexes (Settings → Add-ons → Sources) by URL or QR. Add-ons from outside the official index show "Unverified source".
- Submitting: PR to `addons/` with a `addon.json` (`{source, categories}`); CI validates the manifest and computes `risk`.
