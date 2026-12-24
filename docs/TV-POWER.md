# Keeping the TV and the laptop in step

The laptop is the source of truth for power. It only ever asks for a **discrete** On or Off, never a
toggle, so a missed signal can't leave the TV and the laptop opposite each other for good.

## What the user sees

1. **Power while awake** → the screen goes off (or real suspend, if chosen) and the TV is told Off.
2. **Any button while asleep** → the laptop wakes, the TV is told On, and **Welcome back** covers
   everything with one Continue button.
3. While Welcome back shows:
   - **OK** (or a click) → Continue. Whatever was open carries on.
   - **Power** → resends On and restarts the countdown. The laptop does *not* go back to sleep. This is
     for the TV that missed On because something blocked the remote.
   - Everything else is ignored, so nothing happens behind a TV that's still off.
   - **No OK** within `power.welcome_seconds` (default 30 s, choices 15/30/60/120) → back to sleep, TV
     told Off. A bumped controller or a TV that never came on doesn't leave the laptop running.
4. Settings › Power › *Welcome back after waking* turns it off (then a wake carries straight on, as before).

30 s is the default rather than 15 because plasma TVs can take 5-10 s to show a picture after power-on.

## Backend contract (`/usr/libexec/faction/tv-power`)

The shell runs, on every transition:

| Transition                 | Call                                  |
|----------------------------|---------------------------------------|
| Sleep (Power, idle, menu)  | `tv-power --send off --next on`       |
| Wake, Welcome back shown   | `tv-power --send on --next on`        |
| Power during Welcome back  | `tv-power --send on --next on`        |
| Continue                   | `tv-power --next off`                 |
| Wake, Welcome back off     | `tv-power --send on --next off`       |
| Welcome back timed out     | `tv-power --send off --next on`       |

- `--send` is for backends that can transmit by themselves (USB IR blaster through LIRC, HDMI-CEC).
- `--next` is for backends that program the remote, such as the onn remote's IR table over BLE: the
  remote's Power key should send that code on its next press.

`tv-power` runs every executable in `/etc/faction/tv-power.d/` and `/usr/libexec/faction/tv-power.d/`
with the same arguments (an `/etc` file overrides one of the same name), logs to the journal as
`faction-tv-power`, and writes the last request to `$XDG_RUNTIME_DIR/faction/tv-power`. With no backend
installed nothing is sent, and Welcome back still guards against accidental wakes.

A remote that sends its own IR (the onn remote) fires the stored code the instant Power is pressed,
before the laptop can change it, and it can't be told to send a code on demand (`--send` is a no-op for
it). Its backend reports what each Power press actually sent with `org.faction.Input.InjectAction`:
`tv_on` or `tv_off` (signal-only, not offered for remapping). The shell believes it:

| Shell state       | `tv_off`                               | `tv_on`                                  |
|-------------------|----------------------------------------|------------------------------------------|
| Asleep            | stay asleep, `--next on`               | wake, Welcome back                       |
| Welcome back      | sleep                                  | restart the countdown (TV was resent On) |
| Awake             | sleep (`--send off --next on`)         | `--next off`                             |

Example: after an idle screen-off the TV is still on and the remote still holds Off. The first Power
turns the TV off and the laptop stays asleep; the next Power sends On and wakes it.

The remote sleeps a few seconds after its last press, so a backend keeps the last `--next` and writes
it at the first moment the remote is awake (any notify or key), not only when asked.

## The onn remote backend (`faction-tvird`)

`tv-power.d/onn` passes `--next` to `faction-tvird` (system service, user `faction`, bus name
`org.faction.TvPower`, `SetNext(s)` / `Status()`). The daemon finds every paired remote with the IR
service `d343bfc0-…`, subscribes to its key-event characteristic, and keeps Power on LG discrete
On (NEC 04:C4) or Off (04:C5). Verified on Maven's onn remote (fw V3.19) and LG plasma, 2026-12-23.

- Writes only while the remote is connected, normally right after one of its presses; anything else
  waits for the next press. The whole table (Power only) is written each time; other keys stay Bluetooth.
- Never calls `Device1.Connect`/`Disconnect`. Stops before `faction-bt-shutdown` closes the chip and
  writes nothing once stopping. Re-finds the remote when bluetoothd restarts.
- What Power holds is kept in `/var/lib/faction-tvird/state.json`, so restarts don't lose it.
  Unknown (first run, still Google's toggle, re-paired, or Power seen arriving as a Bluetooth key):
  the press goes to the shell as a plain `power` and the table is rewritten straight away.
- Hold Power to restart still works: with Power on IR the remote sends no Bluetooth key, so the
  daemon forwards its presses to `faction-powerkeyd` through the FIFO `/run/faction-powerkey/remote`
  ("1" down, "0" up, "L" link lost). powerkeyd treats it like any held Power key (3 s clean restart,
  same Bluetooth-safe shutdown), but never counts it as ACPI triple taps, since BLE can deliver a
  quick press's down and up together.
- After a hold-restart the TV and laptop stay in step: the press already sent its code (Off while
  awake), the shell then asked for On next and that is written within about a second, before the
  3 s restart. So after boot the first Power turns the TV on; the laptop, awake, then sets Off next.

Debug: `journalctl -u faction-tvird -b`, `busctl call org.faction.TvPower /org/faction/TvPower org.faction.TvPower Status`,
`journalctl -t faction-tv-power -b`, `cat $XDG_RUNTIME_DIR/faction/tv-power`.

## Nobody watching

- **Nothing playing** for `power.idle_minutes` (default 30) → screen off, exactly like Power. The countdown
  starts when playback stops, not at the last button press. Never while a game is on screen.
- **Playing with no button pressed** for `power.still_hours` (default 3; 1/2/3/4/6 or Never) → everything
  playing is **paused first** (our own player, every MPRIS player such as the browser and the YouTube app,
  and the picture-in-picture video), so autoplay can't keep filling YouTube history. Then the shell comes
  in front and asks **Still watching?**
  - **OK** or **Play** → the app comes back in front and exactly what was paused plays again.
  - **Power** → sleep now.
  - **No answer in 60 s** → sleep (screen off and `tv-power --send off --next on`, as in the table above).
    The video stays paused; after waking, press Play.
- **Kodi** is seen through its JSON-RPC on `127.0.0.1:9090` (on by default: Settings › Services › Control ›
  *Allow remote control from applications on this system*). Under gamescope Kodi is an X11 app with no
  MPRIS, so this is the only way the shell knows it's playing. A Kodi movie keeps the screen on and gets
  paused by "Still watching?" like anything else. If that Kodi setting is off, Kodi looks idle.
- While the screen is off the power profile is set to `power-saver` (power-profiles-daemon or tuned-ppd,
  through `busctl`) and the previous profile comes back on wake. Skipped while a game is open.

The onn remote can't send IR by itself, so after an idle or "Still watching?" sleep the TV stays on,
showing black, until it turns itself off or someone presses Power (which then turns it off, see above).
