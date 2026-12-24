# faction.updater — see docs/ARCHITECTURE.md §5

## Faction app updates (no new image, no reboot)

Faction's own code (this Python package, the shell, the SDK, `/usr/bin/faction-*`,
`/usr/libexec/faction/*`, browser/YouTube launchers) also ships on its own, as a small bundle on
the rolling `faction-app` GitHub release (`.github/workflows/app-bundle.yml`, built by
`image/scripts/app_bundle.py`). Devices install it with `/usr/libexec/faction-app/faction-app`
(part of the image, never of a bundle) and merge it over `/usr` with systemd-sysext. Applying
restarts Faction's services and the shell only; Bluetooth services restart only when their own
code changed.

- Trust: the manifest is signed (Ed25519) in CI with the `FACTION_APP_SIGNING_KEY` Actions secret;
  devices check it against `/usr/lib/faction-app/signing.pub` from the image and refuse anything
  else. The manifest pins the bundle's size and SHA-256. Without the secret, CI publishes nothing.
- Never interrupts: applies only with no app open, no picture-in-picture and nothing playing
  (MPRIS); otherwise it waits (timer: up to 10 min) and then applies at the next restart.
- Fits check: a bundle runs only on an image with the same base fingerprint (everything the image
  build adds that isn't app code: units, udev, D-Bus/polkit policy, `/etc`, image scripts) and a
  lower commit count. Change a base file and the change waits for the next OS image.
- Rollback: a new bundle is "trying" until the shell has stayed up 45 s and the restarted services
  are still running. Otherwise it is marked bad and the previous version comes back by itself. A
  restart before that check counts as a failure (`faction-app-select.service`, every boot).
- Order: Check now and the 6-hourly timer try the app update first, then the OS image.
- Debug: `faction-app status`, `journalctl -u faction-app-select -u faction-app-confirm
  -u faction-app-update -u faction-update-system`, `systemd-sysext status`. Back to the image's
  own code: `sudo /usr/libexec/faction-app/faction-app revert`.
