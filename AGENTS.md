# Working on F4CTi0N OS

Read `HANDOFF.md` first. The rules below apply to every change, whoever makes it.

## Update rule (owner's decision)

Anything that isn't a main system change ships as an **app update**. Only main system changes
ship as a **full OS update**.

- **App update**: Faction's own code, the paths in `APP_PREFIXES` of `image/scripts/app_bundle.py`:
  `src/faction/`, `shell/`, `sdk/`, `image/files/usr/bin/faction-*`,
  `image/files/usr/libexec/faction/`, `image/files/usr/share/faction/`, and what `browser/install.sh`
  puts under those (browser and YouTube extensions, launchers). CI publishes a small signed bundle in
  a few minutes; TVs install it and restart only Faction, never while something is open or playing.
- **Full OS update**: everything else the image build adds ("base"): packages, kernel,
  `image/Containerfile`, `image/scripts/`, systemd units, udev rules, D-Bus and polkit policy,
  anything under `/etc` (including browser policies), tmpfiles/sysusers, Plymouth. These need a new
  image (about 15 minutes in CI) and a restart.
- Put new work on the app side whenever it can live there: a feature in an existing service, a
  launcher script, a QML page. Add a base file only when the system itself must change.
- Every PR gets a "Ships as" result from the `ships-as` job in `tests.yml` (notice or warning, with the
  base files in the job summary). Say in the PR description which one it is.
- Never start the ISO workflows unless the owner asks.

How it works: `src/faction/updater/README.md` ("Faction app updates").
