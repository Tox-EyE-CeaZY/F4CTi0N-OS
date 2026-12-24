# IPC contract (D-Bus)

All services: bus name `org.faction.<Name>`, object `/org/faction/<Name>`, interface `org.faction.<Name>`.
Complex values are passed as **JSON strings** (`s`) to keep bindings trivial across Python/QML/JS.
Implementations use **`dbus-fast`** (asyncio; API mirrors dbus-next: `dbus_fast.aio.MessageBus`,
`dbus_fast.service.ServiceInterface, method, signal`). The shell uses `QtDBus`.

**Which bus** (see docs/USERS.md §4): device-level services run once per machine as the `faction`
system user on the **system bus**: Input, Pairing, Media, Remote, Updater, Accounts, Packages (install side).
Per-profile services run in the TV session on the **session bus**: Shell, Downloads sorter, app launching.
`common/bus.py` picks the bus per component; services must not hardcode it.

## org.faction.Input  (faction-inputd)
Methods
- `ListDevices() -> s` JSON `[{id, name, kind: remote|gamepad|keyboard|mouse|ir|phone, bus: bt|usb|ir|virtual, battery?:int}]`
- `StartLearn(action: s, device_id: s) -> b` — next key from device (or any if "") is bound to action. Emits `Learned`. A tap binds the button's normal press; holding it ≥ 0.8 s binds its long press only (stored as `"hold": {code: {"ms": 700, "action": …}}`), and `Learned` reports the code as `hold:<code>`.
- `StartLearnSkipping(action: s, device_id: s, skip_codes_json: s) -> b` — `StartLearn` for the one-sweep "Set up all buttons" flow: a tap on a button in the JSON list binds nothing and emits `LearnSkipped`.
- `CancelLearn()`
- `ResetDevice(device_id: s)` — drop custom bindings.
- `SetProfile(profile: s)` — `dpad|pointer|gamepad|keyboard|passthrough` (shell sets this on app focus).
- `SetTouchPointer(on: b)` / `TouchPointer() -> b` — touch surfaces (Siri Remote) move the mouse instead of stepping arrows; other devices keep their mode. The shell turns it on while the browser is in front.
- `SetMouseMode(on: b)` / `ToggleMouseMode()` / `MouseMode() -> b` — mouse mode in any app and in Faction: d-pad, sticks and touch surfaces move the cursor, OK clicks; controllers are taken back from a game while it is on. The action `mouse_mode` (default: hold Play/Pause on the Siri Remote, hold Back on the onn remote, right-stick click on controllers) toggles it. The shell turns it off when the app in front changes or a menu opens over it.
- `InjectAction(action: s)` / `InjectText(text: s)` / `InjectPointer(dx: i, dy: i)` — used by phone remote & OSK.
Signals
- `Action(action: s, device_id: s)` — every normalized action (shell can use these, but primarily reads uinput keys).
- `DevicesChanged(devices_json: s)`
- `Learned(action: s, device_id: s, code: s)` — code is `hold:<code>` for a long-press binding
- `LearnSkipped(action: s, device_id: s, code: s)`
- `MouseModeChanged(on: b, source: s, hint: s)` — source is the device id, `api` or `auto`; hint names that device's toggle button ("hold Play/Pause", "" if none).
- `NoInputDevices()` / `InputDeviceAvailable()`

## org.faction.Pairing  (faction-paird)
Methods
- `StartSeeking(reason: s)` — `boot|user|lost`
- `StopSeeking()`
- `Pair(address: s) -> b`, `Forget(address: s)`
- `State() -> s` JSON `{state: idle|seeking|pairing, candidates:[{address,name,kind,rssi}]}`
Signals
- `StateChanged(state_json: s)`
- `Paired(address: s, name: s, kind: s)`
- `PairFailed(address: s, reason: s)`
- `PasskeyRequested(address: s, name: s, code: s)` — keyboards: shell shows the code to type

## org.faction.Media  (faction-mediad)
Methods
- `ListVolumes() -> s` JSON `[{id, label, mount, size, removable}]`
- `Search(term: s) -> s` returns up to 100 mounted media titles matching the literal term, in Query format.
- `Query(kind: s, volume_id: s, offset: i, limit: i) -> s` — kind `video|audio|image|all`; JSON `[{path, title, kind, size, mtime, duration?, thumb?}]`
- `Rescan(volume_id: s)`
- `Eject(volume_id: s) -> b` — unmount + power off (safe removal)
- `ListPackages() -> s` — installable packages discovered on USB roots + Downloads `[{path, source: usb|downloads, kind}]`
Signals
- `VolumeAdded(volume_json: s)`, `VolumeRemoved(volume_id: s)`
- `VolumeProblem(problem_json: s)` — `{kind: ntfs_dirty|read_only|mount_failed, title, body, volume_id, label, fstype}`; the shell shows `title`/`body` as a TV notice
- `ScanFinished(volume_id: s, counts_json: s)`
- `PackageFound(path: s, source: s)` — shell shows install prompt
- `DownloadSorted(src: s, dest: s, category: s)`

## org.faction.Downloads  (per profile, session bus)
Sorts the profile's ~/Downloads into Videos/Music/Images/Files/Apps.
Signals: `DownloadSorted(src: s, dest: s, category: s)`, `PackageFound(path: s, source: s)` (source = "downloads").
The device-level `org.faction.Media` only reports USB packages (source = "usb").

## org.faction.Packages  (faction-pkg service)
Methods
- `Inspect(path_or_url: s) -> s` — manifest JSON + `{installable: bool, reason?: s}` (resolves `.zip` bundles, GitHub URLs)
- `Install(path_or_url: s) -> s` job id; `Remove(app_id: s)`; `List() -> s`
- `CheckUpdates() -> s`, `UpdateAll() -> s`
- Per-app updates (Store "Updates" tab, tile glyph, hold-OK menu; `faction.pkg.pending`):
  `PendingUpdates() -> s` cached `{checked, apps: [{id, name, kind: flatpak|addon, current, latest, icon}]}` (no network);
  `CheckAllUpdates() -> s` job; `CheckAppUpdate(app_id: s) -> s` job (finishes with `{id, update, latest?, error?}`);
  `UpdateApp(app_id: s, name: s) -> s` job. Signal `UpdatesChanged(state: s)` (same JSON as PendingUpdates).
  Steam games aren't here: the shell reads Steam's appmanifests (`faction.games.steam.manifest_update`) and
  checks one game on demand against api.steamcmd.net (`steam.check_update`); Steam itself downloads the update.
- `Launch(app_id: s) -> b` — on the system service always False; the shell runs `faction-pkg run <id>` in the profile session
- `StoreBrowse(query: s) -> s` — software center (Flathub): empty query = curated list, else search; `[{id,name,summary,icon,installed,category?}]` or `{error}`
- `StoreInstall(app_id: s, name: s) -> s` job id — system-wide Flatpak from Flathub, registered so it shows in Apps
- `Jobs() -> s` JSON `[{job, kind, id, name, icon, store?, percent, message}]` — installs queued or running now (the shell's Apps "installing" cards; re-read after a shell restart)
- `StoreAddons() -> s` — Faction add-ons in store shape (install/update with `Install("store:<id>")`)
- `StoreSources() -> s` — `[{kind: flatpak|addons, name, url, builtin}]`; `StoreAddSource(url: s) -> s` job (`.flatpakrepo` or add-on index `.json`); `StoreRemoveSource(kind: s, key: s) -> s` job
- `Catalog() -> s`, `RefreshCatalog() -> s` job — add-on index (docs/ADDONS.md)
- `Install` also accepts JSON `{src, choice?, accept_risk?}`. `JobFinished(job, false, msg)` may carry JSON
  `{needs_choice:[…]}` or `{needs_confirmation:{risk, warnings, official}}`; the shell shows the warning, then retries with `accept_risk: true`.
Signals
- `JobProgress(job: s, percent: i, message: s)`, `JobFinished(job: s, ok: b, message: s)`
- `AppsChanged()`, `AddonsUpdated(json: s)`

## org.faction.Remote  (faction-remote)
Methods
- `PairingInfo() -> s` JSON `{url, token, qr_png_base64}` (token rotates when the QR is reopened)
- `Clients() -> s`
- `ForgetClient(client_id: s) -> b` — revoke a paired phone
- `SetOSK(open: b, value: s, hint: s, mode: s) -> ` — shell/browser report OSK state; phones mirror it (mode: text|number|password|url|email)
Signals
- `ClientConnected(name: s)`, `ClientDisconnected(name: s)`
- `InstallRequested(url: s, client: s)` — phone asked to install a GitHub app; shell confirms on TV.

## org.faction.Updater  (faction-system, root)
Methods
- `Status() -> s` JSON `{os:{current, staged?, rollback?, checking}}` (`checking` is also true while the 6-hourly timer runs)
- `Changelog(which: s) -> s` — `current|staged|all`; JSON per ARCHITECTURE §10
- `AppChangelog(app_id: s) -> s`
- `CheckNow() -> b` — starts `bootc upgrade` (download + stage) and returns at once; false if a check is already running. Ends with `UpdateReady` or `CheckFinished`.
- `RebootToApply()`, `Rollback() -> b`
Signals
- `UpdateReady(kind: s, version: s)` — something new was staged
- `CheckFinished(ok: b, message: s)` — nothing new (`ok`), or why the check failed

## org.faction.Accounts  (system bus)
See docs/USERS.md §5.

## org.faction.Shell  (faction-shell)
Methods
- `Notify(title: s, body: s, icon: s)`
- `ShowOSK(context: s)` / `HideOSK()`
- `Prompt(json: s) -> s` — generic confirm dialog (used by daemons for install/pair prompts)
- `SwitchToDesktop()`
- `OpenApp(id: s) -> b` — open a built-in tile as if pressed; only `faction.paramount` (after its Chrome install).
  False when another app or a menu is on screen.
- Signal `OSKChanged(open: b, value: s, hint: s)` (the shell also calls `org.faction.Remote.SetOSK` so phones mirror it)
- `Prompt` shape: `{kind:"install", title, body, accept, cancel, path}` → `{accepted, choice[, duplicate]}`; deduped per path.
