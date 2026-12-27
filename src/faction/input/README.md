# faction-inputd (`python3 -m faction.input`)

Every remote, IR receiver, game controller and keyboard becomes F4CTi0N actions, re-emitted as standard
keys on the uinput device **"F4CTi0N Remote"** (docs/REMOTE-API.md), plus `org.faction.Input` on the system bus.

## Supported out of the box
| Device | How | Profile |
|---|---|---|
| Apple Remote (IR, Mac mini 2010) | kernel `hid-appleir` → evdev; ring re-mapped to d-pad; hold Menu = Home, hold Play = quick menu | `apple-ir` |
| Apple TV Siri Remote gen 1 (touch surface) | userspace BLE bridge `siri.py` (0xAF handshake, decodes buttons + touch); swipe = d-pad steps, pointer mode = trackpad | `apple-siri-remote` |
| onn Google TV remote | Bluetooth HID; d-pad/back/home/assistant/volume/power; app buttons via learn mode | `onn-remote` |
| Xbox controllers (USB, BT, dongle) | xpad / xpadneo / xone; A select, B back, Guide home, Start menu, View keyboard | `xbox` |
| DualShock 4 / DualSense | hid-playstation | `playstation` |
| Any rc-core IR remote / CEC / HID media remote | standard KEY_* names, or learn mode by scancode | `generic-remote` |
| Keyboards | observed only (never grabbed, never re-emitted) | `generic-keyboard` |

## Modes (`SetProfile`)
`dpad` (default) · `pointer` (left stick / touch surface = mouse, right stick = scroll, select = click) ·
`keyboard` (= dpad) · `gamepad` / `passthrough` (pads ungrabbed and not re-emitted so games get them; Guide still sends Home) ·
`android` (as gamepad; Back = Android's KEY_BACK, volume keys stay the shell's) · `android_app` (an Android app opened from its own
Faction tile: as `android`, and Home is Faction's only, so the app isn't sent to Android's launcher behind Faction).

## Mouse mode (any app, any screen)
Action `mouse_mode` toggles it (defaults: hold Play/Pause on the Siri Remote, hold Back on the onn remote,
right-stick click on controllers; any button can be learned for it). While on, every device runs in `pointer`
(d-pad steps / accelerates the cursor, touch surface = trackpad, left stick = mouse, right stick = scroll,
OK / A = left click) and controllers are grabbed even in `gamepad` mode. `SetProfile` keeps it on; the shell
calls `EndMouseMode()` when the app in front changes or a menu opens over it. In the browser, Menu also
toggles it and Back turns it off (as before). Signal `MouseModeChanged(on, source, hint)` drives the toast.

## Learn mode ("program any remote")
`StartLearn(action, device_id or "")` → next button from that device (or any) is bound; IR uses the raw
scancode so remotes without a kernel keymap work. Saved to `/var/lib/faction/remotes/<device id>.json`
(device-wide, USERS.md). `ResetDevice` drops it. 20 s timeout. Actions may be `launch:<app id>` for app buttons.

## Mode switcher and remapping
- `Action("mode_switch", device_id)` = open the F4CTi0N / Steam / Desktop switcher; `switch:tv|steam|desktop` jump directly;
  `quick_menu`, `launch:<app id>`, `none` also exist. These are signal-only (no key reaches the focused app), on the system
  bus, so they work while Steam or the desktop has focus. Whoever owns the session (integration thread) listens and acts.
- While a text console (tty2.., or Claude Code Remote Control on tty8) is on screen, `mode_switch`, `quick_menu` and
  `switch:tv` are sent as `Action("console_return", device_id)` instead; faction-system (org.faction.Console) then
  switches back to the TV's VT (greetd `[terminal] vt`). The switcher's Terminal and Claude Code tiles call
  `org.faction.Console.ShowTerminal(2)` / `StartClaudeRemote()`.
- Defaults: onn **Input** button (KEY_TV / SWITCHVIDEOMODE / AUX / VIDEO / SCREEN, name unconfirmed until tested on a real remote),
  hold Guide on a gamepad, hold the TV button on the Siri Remote.
- Remap UI: `ListActions()` (catalog incl. system actions; UI adds `launch:<id>` per app), `Bindings(device_id)`,
  `StartLearn(any action, device_id)`; pressing an unbound button raises `Unbound(device_id, code)` so the shell can offer to program it.
  Any button on any device can be bound to any action, or to `none`.

## Integration needed (files outside this workstream)
- RPM deps: `python3-evdev python3-pyudev python3-dbus-fast` (pyudev optional; fallback is a 2 s /dev/input rescan).
- System unit `faction-inputd.service`: `User=faction`, `SupplementaryGroups=input`, `ExecStart=/usr/bin/python3 -m faction.input`,
  `StateDirectory=faction/remotes`, `Restart=always`, `WantedBy=multi-user.target`, `After=systemd-udevd.service`, `Before=greetd.service`.
- udev: `KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"`;
  IR receivers decode every protocol so learn works: `ACTION=="add", SUBSYSTEM=="rc", RUN+="/usr/bin/ir-keytable -s %k -p all"`.
- D-Bus system policy `org.faction.conf`: user `faction` may own `org.faction.Input`; group `faction` may call it.
- `common/paths.py` could gain `LEARNED_REMOTES = STATE / "remotes"` (inputd uses that path, overridable with `FACTION_REMOTES_DIR`).
- Settings keys read (optional): `input.pointer_speed` (px/s, 1400), `input.scroll_speed` (12).
