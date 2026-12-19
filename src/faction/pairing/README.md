# faction.pairing — faction-paird

Bluetooth auto-pairing daemon. Contract: `docs/IPC.md` (org.faction.Pairing), `docs/ARCHITECTURE.md` §8.

| File | What |
|------|------|
| `classify.py` | Device kind from BlueZ Icon / Class of Device / BLE Appearance / name / UUIDs |
| `proximity.py` | RSSI median window, "near" test (default ≥ −60 dBm, 3 samples in 4 s) |
| `inputs.py` | "Is there a usable input?" from `/proc/bus/input/devices` (ignores virtual, IR receivers, internal laptop keyboards) |
| `bluez.py` | asyncio BlueZ client (system bus) + `KeyboardDisplay` agent |
| `manager.py` | Policy/state machine: seek, settle 1.5 s, pair nearest, block failures 30 s, duty-cycle scan after 3 min |
| `service.py` | org.faction.Pairing D-Bus interface |
| `daemon.py` | `python3 -m faction.pairing` entry; polls inputs every 2 s, listens to org.faction.Input for IR use |
| `data/faction-paird.service` | proposed systemd **system** unit (for image/), runs as `faction` |

Behaviour
- No usable input for 5 s → `StartSeeking("boot")` (first time) or `("lost")`. Any usable input appearing stops boot/lost seeking.
- IR: an IR receiver is not "input" until inputd reports a key press from it. Then seeking stops. `State().ir` tells the shell to also say "or press a button on your IR remote".
- Auto-pairs only gamepad/remote/keyboard/mouse that are in pairing mode and near. Never audio/phones/computers (they can still be paired by `Pair(address)` from Settings).
- Keyboards: passkey shown via `PasskeyRequested(address, name, code)` signal (addition to IPC.md).
- `pairing.rssi_threshold`, `pairing.auto`, `pairing.count_internal` settings.
- Runs once per machine as system user `faction` on the **system bus** (docs/USERS.md §4). Pairings are device-wide and survive profile switches. D-Bus binding: `dbus-fast`.
- Image needs: D-Bus policy for group `faction` to own `org.faction.Pairing` and call `org.bluez` (Agent registration + Pair/Connect/RemoveDevice), and a polkit rule if BlueZ is built with polkit checks.
