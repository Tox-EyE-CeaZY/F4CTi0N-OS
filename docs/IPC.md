# IPC contract (D-Bus session bus)

All services: bus name `org.faction.<Name>`, object `/org/faction/<Name>`, interface `org.faction.<Name>`.
Complex values are passed as **JSON strings** (`s`) to keep bindings trivial across Python/QML/JS.
Implementations use `dbus-next` (asyncio). The shell uses `QtDBus`.

## org.faction.Input  (faction-inputd)
Methods
- `ListDevices() -> s` JSON `[{id, name, kind: remote|gamepad|keyboard|mouse|ir|phone, bus: bt|usb|ir|virtual, battery?:int}]`
- `StartLearn(action: s, device_id: s) -> b` — next key from device (or any if "") is bound to action. Emits `Learned`.
- `CancelLearn()`
- `ResetDevice(device_id: s)` — drop custom bindings.
- `SetProfile(profile: s)` — `dpad|pointer|gamepad|keyboard|passthrough` (shell sets this on app focus).
- `InjectAction(action: s)` / `InjectText(text: s)` / `InjectPointer(dx: i, dy: i)` — used by phone remote & OSK.
Signals
- `Action(action: s, device_id: s)` — every normalized action (shell can use these, but primarily reads uinput keys).
- `DevicesChanged(devices_json: s)`
- `Learned(action: s, device_id: s, code: s)`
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

## org.faction.Media  (faction-mediad)
Methods
- `ListVolumes() -> s` JSON `[{id, label, mount, size, removable}]`
- `Query(kind: s, volume_id: s, offset: i, limit: i) -> s` — kind `video|audio|image|all`; JSON `[{path, title, kind, size, mtime, duration?, thumb?}]`
- `Rescan(volume_id: s)`
- `ListPackages() -> s` — installable packages discovered on USB roots + Downloads `[{path, source: usb|downloads, kind}]`
Signals
- `VolumeAdded(volume_json: s)`, `VolumeRemoved(volume_id: s)`
- `ScanFinished(volume_id: s, counts_json: s)`
- `PackageFound(path: s, source: s)` — shell shows install prompt
- `DownloadSorted(src: s, dest: s, category: s)`

## org.faction.Packages  (faction-pkg service)
Methods
- `Inspect(path_or_url: s) -> s` — manifest JSON + `{installable: bool, reason?: s}` (resolves `.zip` bundles, GitHub URLs)
- `Install(path_or_url: s) -> s` job id; `Remove(app_id: s)`; `List() -> s`
- `CheckUpdates() -> s`, `UpdateAll() -> s`
- `Launch(app_id: s) -> b`
Signals
- `JobProgress(job: s, percent: i, message: s)`, `JobFinished(job: s, ok: b, message: s)`
- `AppsChanged()`

## org.faction.Remote  (faction-remote)
Methods
- `PairingInfo() -> s` JSON `{url, token, qr_png_base64}` (token rotates when the QR is reopened)
- `Clients() -> s`
Signals
- `ClientConnected(name: s)`, `ClientDisconnected(name: s)`
- `InstallRequested(url: s, client: s)` — phone asked to install a GitHub app; shell confirms on TV.

## org.faction.Updater
Methods
- `Status() -> s` JSON `{os:{current, staged?, checking}, flatpak:{pending}, apps:{pending}}`
- `CheckNow()`, `RebootToApply()`, `Rollback()`
Signals
- `UpdateReady(kind: s, version: s)`

## org.faction.Shell  (faction-shell)
Methods
- `Notify(title: s, body: s, icon: s)`
- `ShowOSK(context: s)` / `HideOSK()`
- `Prompt(json: s) -> s` — generic confirm dialog (used by daemons for install/pair prompts)
- `SwitchToDesktop()`
