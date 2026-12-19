# faction.remote — phone remote + local remote API

Device-level system service (docs/USERS.md §4): user `faction`, **system bus**, survives profile
switches. Run: `python3 -m faction.remote [--no-dbus] [-v]`. Unit: `faction-remote.service` (system).
Deps (Fedora RPMs): python3-aiohttp, python3-dbus-fast, python3-qrcode, python3-pillow, python3-cryptography.
State: `/var/lib/faction/remote/` (`clients.json`, `cert.pem`, `key.pem`; override `FACTION_REMOTE_DIR`).

- `:7380` HTTPS/WSS for phones. QR → `https://<ip>:7380/?t=<token>`. First connect trades the
  token for a long-lived key kept on the phone (only its SHA-256 is stored). Token rotates on
  every `PairingInfo()` and expires after 15 min. Self-signed cert → one-time phone warning.
- `:7381` loopback HTTP/WS: `/api` (REMOTE-API.md), `/pairing.json[?rotate=1]`, `/qr.png`.
  Browser pages are refused unless their Origin is localhost, a chrome-extension, or an
  installed web app (`/var/lib/faction/apps.json`).
- `:7379` plain HTTP first-time Wi-Fi setup: `http://10.42.0.1:7379/setup`. No token. Served only
  while `Network.State().hotspot` is set and only to 10.42.0.0/24. Lists `Network.Scan()`, posts
  `Network.Connect(ssid, password, hidden)`; the page shows "Connecting… check the TV" first.
- D-Bus `org.faction.Remote` (system bus): `PairingInfo() s`, `Clients() s`, `ForgetClient(s) b`,
  `SetOSK(b open, s value, s hint, s mode)` where mode = text|search|url|email|number|password|pin;
  signals `ClientConnected(s)`, `ClientDisconnected(s)`, `InstallRequested(s url, s client)`.
- Keyboard sync: a TV keyboard opens (shell/greeter → `SetOSK`, or a local `/api` client sends
  `{"t":"osk","open":true,"hint":..,"mode":..}`) → every phone gets `{"t":"osk",...}` and shows a
  matching keyboard (numeric for pin, masked for password; secret values are never echoed).
  Phone text goes to the local `/api` client that owns the OSK (browser overlay inserts it
  directly) or, with no owner, to `Input.InjectText` → uinput → whoever is active.
- Profiles: phones get `{"t":"profiles","active":user,"profiles":[{user,name,avatar,accent,has_pin,guest}]}`
  on connect and on `Accounts.ActiveChanged/ProfilesChanged`; `{"t":"switch_profile","user":..}`
  → `Accounts.RequestSwitch`. The PIN is typed on the phone when the greeter opens its PIN field
  with `SetOSK(..., mode="pin")`.
- Install by phone: `{"t":"install","url":..}` accepts owner/repo, GitHub links, release assets,
  `faction://install?src=`, https package files; emits `InstallRequested`. The phone can scan an
  app QR (BarcodeDetector, Android Chrome) and `https://<tv>:7380/install?url=owner/repo` links work.
- Optional inputd methods used when present: `InjectKey(s)`, `InjectButton(s)`, `InjectScroll(ii)`.
  Fallbacks: keys → control chars via InjectText / arrow actions, click → select/menu,
  scroll → repeated up/down actions. Scroll dy uses wheel sign (positive = up). InjectText is ASCII-only;
  non-ASCII typing needs the browser overlay to own the OSK.
