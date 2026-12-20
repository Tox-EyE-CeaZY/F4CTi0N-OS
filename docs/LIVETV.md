# Live TV (Pluto TV)

Built-in app **Pluto TV** (`faction.pluto`, pinned by default) opens the live guide
(`shell/qml/Faction/LiveGuide.qml`). Data and playback: `src/faction/livetv/`.

## Data source
Pluto TV's own anonymous web-player endpoints (no account, nothing scraped from pages):

| Step | Endpoint |
|------|----------|
| Session | `GET boot.pluto.tv/v4/start` (web client params, stable `clientID` per profile) -> `sessionToken` (JWT), `servers.stitcher`, `stitcherParams` |
| Channels | `GET service-channels.clusters.pluto.tv/v2/guide/channels` (Bearer JWT) |
| Categories | `GET …/v2/guide/categories` |
| Guide | `GET …/v2/guide/timelines?start=&channelIds=(≤100)&duration=360` |
| Stream | `{stitcher}/v2/stitch/hls/channel/<id>/master.m3u8?{stitcherParams}&jwt=…&masterJWTPassthrough=true` |

Streams come from Pluto's stitcher with Pluto's ads in them; F4CTi0N does not remove ads.
`isClientDNT=true` keeps the JWT short enough for ffmpeg's 4096-char URL limit (mpv).
Pluto picks channels by the viewer's IP region.

## Caching (per profile)
- `~/.local/share/faction/livetv/guide.json`: 6 h window from the current half hour, refetched after
  30 min or when less than 2 h remain. Offline: the saved guide is shown with a note.
- `device.json` (clientID), `recent.json` (last 12 channels watched; they lead the Home row).
- The Home "On now · Pluto TV" row appears only after the guide was opened once, so a profile that
  never uses Pluto never talks to it.

## Playback
`livetv.player_argv(channel, channel_ids)` writes `$XDG_RUNTIME_DIR/faction/livetv/channels.m3u`
(0600, it holds the JWT) with the guide's current channel list and an `input.conf`; mpv starts on the
chosen channel (launched through `Shell.runPlayer`, so gamescope tags and focuses it).
In mpv: Up/Down, PgUp/PgDn, CH+/CH-, Prev/Next change channel; OK shows the channel name; Back quits
to the guide. Guide Menu button: Watch, Open Pluto TV in the browser (pluto.tv/live-tv, fallback), Refresh.
