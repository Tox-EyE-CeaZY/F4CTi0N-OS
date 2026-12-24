# Sound: volume leveling and equalizer

Everything the TV plays (apps, browser, Steam, Android, mpv) passes through one PipeWire filter
before the output. Code: `src/faction/sound/` (`graph.py` = the filter, `__init__.py` = start /
update / stop), CLI `faction-sound`, UI in Settings › Display & Sound and the Equalizer add-on
(`addons/src/equalizer`).

```
apps -> [faction.sound.in]  preamp -> 10-band EQ -> slow leveler -> fast catch -> limiter  -> output
```

- **Smart filter:** `filter.smart = true`, so WirePlumber (0.5+) puts it in front of whatever output
  is in use. The default output, its volume and the volume keys are unchanged. If the filter dies,
  apps link straight to the output again: worst case is no leveling, never no sound.
- **Slow leveler:** EBU R128 short-term loudness (3 s) → `lufs2gain` → clamped gain. Normal:
  target -18 LUFS, +10/-12 dB. Night: -20 LUFS, +12/-15 dB.
- **Fast catch:** momentary loudness (0.4 s) after the slow stage, only turns down when sound is
  over target +3 LU (Night: +0). Caps the burst when an ad or explosion follows a quiet part.
- **Limiter:** FFmpeg `alimiter` at -1 dBFS (PipeWire's FFmpeg filter plugin, shipped by Bazzite in
  `pipewire-libs-extra`); if it fails to load, a hard ceiling (`clamp`) instead.
- Only PipeWire's own plugins (builtin, ebur128, ffmpeg): no packages, units or `/etc` files, so
  the whole feature ships as an **app update**.

## Running it
- The shell runs `faction-sound apply` after its first frame and whenever a `sound.*` setting
  changes. `apply` writes `$XDG_RUNTIME_DIR/faction/sound-filter.conf` and runs
  `pipewire -c` on it as the transient user unit `faction-sound.service` (`PartOf=faction-tv.target`,
  so Desktop mode has none). Leveling off + EQ off/flat = the unit is stopped.
- The graph's shape never changes; modes and EQ are control values set live with
  `pw-cli set-param faction.sound.in Props …` (no gap in the sound).
- Settings (per profile, `settings.json`): `sound.leveling` = `normal|night|off` (default normal),
  `sound.eq` = `{enabled, preset, gains[10]}` (dB, -12..12, at 31 Hz … 16 kHz).

## Debugging
`faction-sound status` · `systemctl --user status faction-sound` · `journalctl --user -u faction-sound`
· `wpctl status` (Filters: faction.sound.in/out) · `pw-dump faction.sound.in` (live values) ·
`faction-sound leveling off` to hear the difference.
