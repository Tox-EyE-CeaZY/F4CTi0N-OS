"""faction-inputd: every remote, IR receiver, controller and keyboard normalized to F4CTi0N actions.

Layout:
  events.py    hardware-free event/device model (code *names*, not numbers)
  classify.py  device kind detection (remote / ir / gamepad / keyboard / mouse / other)
  profiles.py  built-in + user remote profiles, matching, learned bindings
  mapper.py    per-device state machine: keys, scancodes, holds, sticks, hats, touch
  emitter.py   the "F4CTi0N Remote" uinput device (python3-evdev)
  core.py      device registry, profile modes, learn mode, signals (no I/O)
  evdev_source.py  real devices: discovery, hotplug, grabbing, reading
  siri.py      Apple TV (Siri) Remote gen 1 BLE protocol decoder + BlueZ bridge
  service.py   org.faction.Input D-Bus interface (dbus-next)
  daemon.py    wiring; `python3 -m faction.input`
"""
