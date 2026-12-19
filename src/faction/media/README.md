# faction.media — faction-mediad

Implements `org.faction.Media` (docs/IPC.md). Run: `python3 -m faction.media`.

| File | Does |
|------|------|
| `volumes.py` | UDisks2 (system bus): automounts filesystems on USB/removable drives (no password: polkit allows the active local session), tracks mount/unmount incl. manual ones. `FACTION_MEDIA_ROOTS=/a:/b` adds plain dirs as volumes (dev boxes). |
| `index.py` | SQLite index at `~/.local/share/faction/media.db`. Incremental scans (size+mtime), skips hidden/OS dirs, no symlink following, depth 12, 200k files cap. Duration/title via `ffprobe` when present. |
| `packages.py` | Installable files at USB roots and in Downloads: `.faction .flatpak .flatpakref .apk`, and `.zip` only if it contains `faction.json` or a package within depth 3 (reads the zip directory only). |
| `downloads.py` | Sorts files directly in `~/Downloads` into `Videos Music Images Files Apps`. Ignores `.crdownload/.part/...`, waits until a file is unchanged for 2 s, never overwrites (`name (1).ext`). Zips without an app go to Files. |
| `inotify.py` | ctypes inotify watcher (no extra dep), polling fallback. |
| `core.py` | Glue + video thumbnails (`ffmpegthumbnailer` or `ffmpeg`) in `~/.cache/faction/thumbs/`. Scans run on one worker thread. |
| `service.py` | D-Bus wrapper. Adds one method beyond IPC.md: `Eject(volume_id) -> b`. |

Behaviour notes
- `~/Downloads` is also exposed as volume id `downloads` (non-removable), so sorted music/videos/images show up in Media.
- Index rows survive unplugging; `Query` only returns items of volumes mounted now.
- `PackageFound` fires once per path per daemon run for USB plugs and new downloads. Packages already in Downloads at startup are listed by `ListPackages` but not re-prompted.
- Settings read: `downloads.auto_sort` (default true), `media.automount` (default true, not yet in common DEFAULTS).

Runtime deps (Fedora): `python3-dbus-next`, `udisks2`, optional `ffmpeg-free`/`ffmpegthumbnailer`.

Suggested unit (`image/files/usr/lib/systemd/user/faction-mediad.service`, owned by integration):
```ini
[Unit]
Description=F4CTi0N media daemon
PartOf=faction-tv.target
[Service]
Type=dbus
BusName=org.faction.Media
ExecStart=/usr/bin/python3 -m faction.media
Nice=10
IOSchedulingClass=idle
Restart=on-failure
[Install]
WantedBy=faction-tv.target
```
