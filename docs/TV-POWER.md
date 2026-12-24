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

A backend that learns about Power presses some other way (for example the onn remote's IR-key notify
characteristic, when Power is in IR mode and sends no Bluetooth key) must turn them into the Input
action `power`, so the shell sees them like any other Power press.

Debug: `journalctl -t faction-tv-power -b`, `cat $XDG_RUNTIME_DIR/faction/tv-power`.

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

Without a `--send` backend the TV can't be turned off by the laptop alone (the onn remote only sends IR
when a button is pressed); it shows black until it turns itself off or someone presses Power.
