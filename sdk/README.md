# F4CTi0N SDK

Build add-ons (Apps and Customizations) for the TV OS. Format: `docs/PACKAGE-FORMAT.md`,
kinds and warnings: `docs/ADDONS.md`, remote input: `docs/REMOTE-API.md`.

```
sdk/bin/faction-sdk init my-app --type web --github you/my-app   # web | native | flatpak | android | customization
sdk/bin/faction-sdk validate my-app
sdk/bin/faction-sdk build my-app                 # → my-app/dist/<id>-<version>.faction (+ .sha256)
sdk/bin/faction-sdk install my-app               # on a device: build + install
```
`--github` adds an `update` source and `.github/workflows/release.yml`: tag `v1.2.3`, push, and
every device with your add-on updates itself. To list it in the software center, open a PR
adding `addons/entries/<id>.json` to the OS repo (`addons/README.md`).

Single files also install: `.zip` bundles (we find the `faction.json` or package inside),
`.flatpak`, `.flatpakref`, `.apk`, from Downloads, USB drive roots, or a phone QR code.

## Remotes in your app
Every remote, controller and phone arrives as normal keys (arrows, Enter, Esc, media keys).
- Web: `lib/faction-remote.js` → `LumenRemote.onAction(cb)`, `LumenRemote.spatialNav()` (d-pad focus
  over `[data-focusable]`), `LumenRemote.connect()` (WebSocket: touchpad swipes, send actions/text).
- Python/native: `lib/faction_remote.py` → key maps, `set_profile("pointer")`, `show_keyboard()`, `subscribe()`.
- Manifest `"input": ["pointer"]` switches the touchpad/stick to a mouse while your app is focused.

## Examples
| Folder | Shows |
|--------|-------|
| `examples/hello-web` | web app + spatial navigation |
| `examples/hello-native` | PySide6/QML native app |
| `examples/youtube-tv` | URL web app with a TV user agent (verify on device) |
| `examples/vlc` | Flathub app wrapped as an add-on |
| `examples/anime-tracker` | App + Customizations: MyAnimeList sync hook, "Continue your anime" provider row, theme |

Schema for editors: `schema/faction.schema.json`.
