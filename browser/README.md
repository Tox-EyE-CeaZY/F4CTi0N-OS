# F4CTi0N browser

A full Chromium with a TV overlay extension, so every site works with a remote, a controller, or the phone remote.
Nothing about Chromium is cut down: tabs, downloads, sign-ins and extensions all still work.

## Pieces

| Path | What it is |
|------|-----------|
| `extension/` | MV3 extension "F4CTi0N OS" (ID `mokjfccjecogefgboilnhdkgbcpimamh`, fixed by `key` in the manifest) |
| `extension/content/overlay.js` | Spatial navigation, focus ring, cursor mode, on-screen keyboard, TV menu, toasts, install prompt |
| `extension/lib/` | DOM-free logic (spatial scoring, OSK model, key routing, download categories), unit-tested with Node |
| `extension/background.js` | Download sorting, install prompts, tabs/zoom/window commands, OSK relay, phone keyboard socket |
| `extension/newtab/` | TV new-tab page: clock, search, "Watch" tiles, frequently visited |
| `native-host/faction-browser-host` | Native messaging host `org.faction.browser` → D-Bus `org.faction.Packages` / `org.faction.Shell` |
| `bin/faction-browser` | Launcher (`faction-browser [URL]`, `faction-browser --app URL` for web apps). Starts in fullscreen with access to the native toolbar |
| `bin/faction-paramount` | Paramount+ app: installs Chrome on first use, opens the service full screen |
| `bin/faction-browser-chrome-setup` | Optional Google Chrome Flatpak for Widevine DRM sites |
| `policies/faction.json` | Chromium managed policy (no download prompt, Downloads folder, autoplay) |
| `install.sh` | Puts all of the above into an image root |

## Controls

| Remote / controller | In a page |
|---|---|
| D-pad / arrows | Move focus to the nearest thing in that direction. If nothing's there, scroll. |
| Select (Enter, A) | Activate. On a text field: open the on-screen keyboard. |
| Hold Select (½ s), or Y | Cursor mode: arrows / left stick move a pointer, Select clicks, pushing an edge scrolls. Back leaves it. |
| Back (Esc, B) | Close keyboard/menu → stop editing → leave cursor mode → page's own Escape → history back → on a tab's first page, close the tab (the browser, if it's the last tab) |
| Home | Back to F4CTi0N; the browser keeps running and its tile brings it back |
| Menu (KEY_COMPOSE, Start) | TV menu: back/forward/reload, address bar, cursor mode, zoom, toolbar, new/close tab, tabs, recent downloads, exit |
| Search key | TV menu with the address bar and keyboard open |
| Right stick | Scroll |

Sites already built for remotes (`youtube.com/tv`, Plex TV) get keys untouched (`passthrough` setting).
Fullscreen video gets keys untouched, so players' own seek/volume keys work.
A real pointer (inputd `pointer` profile, touchpad) works too; the focus ring hides until the next d-pad press.

The phone remote: while the overlay's keyboard is open, the extension tells faction-remote
(`ws://127.0.0.1:7381/api`, `{"t":"osk",...}`) and phone typing comes straight into the field.

## YouTube app

`faction-youtube` (the YouTube tile) runs YouTube's own TV interface, `youtube.com/tv`, as its own full-screen app.
The remote drives it the way YouTube on a TV is driven: arrows, OK, Back (= Escape), and YouTube's Exit closes the app.

- **Why it's not just a browser tab:** youtube.com/tv only serves TV/console clients and sends anything else to
  youtube.com with a "get the YouTube app" nag. It checks the User-Agent *and* Chromium's client hints
  (`Sec-CH-UA*`, `navigator.userAgentData`), which still say "Chromium / Linux" under `--user-agent`.
- **builtin engine** (default): a separate Chromium instance with its own profile folder
  (`~/.local/share/faction/youtube`, so `--user-agent` isn't swallowed by an open browser window), a Cobalt-format TV
  user agent, `--kiosk`, scale 1, and `youtube/extension/`: DNR rule for the client-hint headers (all request types,
  including navigations), a MAIN-world script for `navigator.userAgentData`, and Exit → close window.
- **VacuumTube** (`flatpak install flathub rocks.shy.VacuumTube`, MIT, open source): used automatically when installed.
  It keeps its TV identity up to date and skips ads/sponsors.
- The extension is **off by default** (`youtube.extension` = `on` enables it): on the MacBook test machine it left
  pages flat gray. Without it, YouTube's Exit doesn't close the app; use Home.
- Settings: `youtube.engine` = `auto|builtin|vacuumtube`; `youtube.user_agent` overrides the UA if YouTube stops
  accepting the default (e.g. `Mozilla/5.0 (PS4; Leanback Shell) Cobalt/25.lts.40.1035033; compatible;`).
- **Picture-in-picture on Home** (`youtube.pip`, on by default; builtin engine only): Chromium runs under
  `faction-devtools-relay`, which relays `--remote-debugging-pipe` to `$XDG_RUNTIME_DIR/faction/youtube-devtools.sock`
  (mode 0600, no network port). On Home the shell (`shell/faction_shell/pip.py`) reads the page's frames with
  `Page.startScreencast` and draws them in a corner; YouTube itself keeps playing behind the shell. Gamescope can only
  show one app, and a small overlay window is scaled to full screen, so the shell has to draw the picture itself.
- Sign-in: YouTube shows a code; enter it at youtube.com/activate on a phone.

## Downloads

- Saved straight into `~/Downloads/{Videos,Music,Images,Files,Apps}` (`lib/categorize.js`).
- `.faction`, `.flatpak`, `.flatpakref`, `.apk` and `.zip` are inspected by `org.faction.Packages.Inspect`.
  If installable, the page shows "Install <name>?"; Install starts `org.faction.Packages.Install` and progress shows as toasts.
  On pages the extension can't draw on (chrome://), it falls back to `org.faction.Shell.Prompt`.
- The host only accepts files inside `~/Downloads` (symlinks resolved).
- It writes `$XDG_RUNTIME_DIR/faction/browser-claims/<sha1(path)>` so the downloads sorter/mediad can skip a second prompt.

## Engines

- **Chromium** (default, Fedora RPM): extension loaded with `--load-extension` from a per-profile copy
  (`~/.local/share/faction/browser-extension`, refreshed when the image's copy changes), because Chromium writes the
  indexed network rules into the extension folder and `/usr` is read-only. Newer Chromium ignores that switch unless
  the `DisableLoadExtensionCommandLineSwitch` feature is turned off, so the launcher turns it off.
- **Google Chrome Flatpak** (optional, for Widevine): `faction-browser-chrome-setup`. Branded Chrome dropped `--load-extension`
  in v137, so the extension is force-installed by policy from a signed CRX that CI publishes
  (`/usr/share/faction/browser/chrome-update-url`). The policy is `/etc/opt/chrome/policies/managed/faction.json`
  in the image: the Flatpak has host-etc access and its launcher links those files into the sandbox
  (per-user policy folders are ignored). Each CRX build gets version `<major>.<minor>.<run number>` so Chrome updates it. The native host runs on the host through `flatpak-spawn --host`.

Profiles: each F4CTi0N profile is a Linux user, so the launcher uses the default `~/.config/chromium` and never a
shared `--user-data-dir`. Guest runs in normal mode because its home is wiped at sign-out
and incognito would switch the overlay off. `FACTION_BROWSER_INCOGNITO=1` forces incognito.

## Streaming and TV browser controls

- **Paramount+** has its own tile (`bin/faction-paramount`). If Chrome is missing, the first
  launch installs it in the background through the package service (`faction-pkg store-install`,
  like the Store: the TV user can't write the system Flatpak installation) and runs
  `faction-browser-chrome-setup --keep-engine`. Chrome brings Google's Widevine CDM; Widevine is
  never shipped in the image. When it's done the setup asks the shell to open the tile
  (`org.faction.Shell.OpenApp`), or says it's ready if another app is on screen; on failure the
  toast gives the real error (`~/.local/state/faction/paramount-setup.log`). It opens
  paramountplus.com with `faction-browser --engine chrome --app`. The remote drives it like
  Browser: Menu toggles the pointer, the Siri touch surface is a trackpad, Back is browser Back.
  Hardware decoding is off for it by default (`paramount.hardware_decode` = `on` turns it back on).
- For protected video, install **Google Chrome** from the Faction Store, select it in
  **Settings → Apps → Browser**, then close and reopen Browser. Check `chrome://components`
  for Widevine Content Decryption Module and `chrome://media-internals` for the failed
  playback session. Paramount+ error 3304 alone does not identify the failing component.
- Press **Menu** (Start on a generic gamepad) to turn on the native pointer in the
  gamescope TV session. Move with arrows, a stick or the Siri touchpad and press **OK**
  to click, including on browser permission prompts. With the pointer on, **Search**
  switches between fullscreen and the native toolbar. **Back** returns to directional
  navigation.
- In directional mode, **Search** opens the browser controls when the overlay is loaded.
  Choose **Add to Apps** on a web page to save a Faction shortcut. If a site exposes a
  PWA install action, it is available through the native browser toolbar. A Faction
  shortcut uses the browser engine selected in Settings and keeps the website’s
  usual browser identity and permissions.
- The paired phone remote shows **Address**, **Toolbar** and **Next control** while
  Browser is in front. Address focuses the browser’s native address field and opens
  the phone keyboard.

## Tests

```
pytest tests/browser                      # host + static checks + Node unit tests (+ YouTube app)
pytest tests/browser/test_overlay_chromium.py   # real Chromium, needs `pip install playwright && playwright install chromium`
```
