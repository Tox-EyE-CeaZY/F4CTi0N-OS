# Android apps

Android runs in Waydroid (full tier only). There are two flavors:

| Flavor | Image | Google | Notes |
|---|---|---|---|
| Android TV (default choice) | [WayDroid-ATV](https://github.com/WayDroid-ATV/waydroid-androidtv-builds) Android TV 16, GAPPS | Play Store after registering the device at google.com/android/uncertified | Third party. Widevine L3 and Arm translation (libhoudini) built in. |
| Tablet Android | Stock Waydroid (ota.waydro.id), VANILLA | none | Phone/tablet UI. |

- The first press of the Android tile asks which one, with a notice that the Android TV image comes
  from an independent developer and can't be verified, and that a spare Google account is safest.
  Installs made before Android TV existed (tablet) are offered the switch once.
- Settings > System > Android switches either way. Images are downloaded again (about 1 GB).
- Each profile's Android apps and data are kept per flavor (`~/.local/share/waydroid-<flavor>` while
  parked), so switching back brings them back. Android apps installed as F4CTi0N packages live in
  one flavor; reinstall them in the other.
- The image is downloaded from the author's own server only. Never mirror or bundle it.
- No faked device certification. Apps that require a Google-certified device (Netflix and similar)
  may not install or play. Widevine L3 means streaming apps play at about 720p at most.

Root side: `waydroid-setup [tv|tablet]` (`faction-waydroid.service`, `faction-waydroid-flavor@.service`),
config in `/etc/faction/waydroid.conf`, installed flavor in `/var/lib/waydroid/faction-flavor`.
User side: `waydroid-launch` swaps the profile's data when the flavor changed.

## Android apps in Apps

Each installed Android app is its own tile in Apps (and can be pinned to Home), so Android's own home
screen is never needed. Pressing one starts Android with that app in front, or, when Android is
already open behind Faction, brings its window back and switches it to that app. Home from an app
opened this way goes straight back to Faction; the Android Apps tile keeps Android's two-step Home
(Android's home screen first).

- The list comes from `/usr/libexec/faction/android-apps list`, which asks Waydroid's platform
  service over binder (as the TV user; `waydroid app list` refuses there). It includes TV-only apps
  (LEANBACK_LAUNCHER), which Waydroid's own desktop files leave out. `waydroid-launch` runs it once
  Android is ready (20 s later) and every 10 minutes while it runs; it writes
  `~/.local/state/faction/android-apps.json` only when something changed.
- Waydroid's desktop files (`~/.local/share/applications/waydroid.*.desktop`) are read too, so phone
  apps installed while Android runs show up at once. Icons: `~/.local/share/waydroid/data/icons`.
- Android's own parts (settings, launcher, Google services) are left out. Apps installed as
  F4CTi0N packages keep their package tile only.
- An app opened from its own tile behaves as its own app, not as part of "Android":
  - Home goes to Faction only. inputd runs in `android_app` mode there, so the key no longer reaches
    Android too (it used to send Android to its launcher behind Faction, and coming back showed
    Android's home screen before the app).
  - Back on the app's first screen (or the app closing or crashing) returns to Faction's Home
    instead of showing Android's launcher. The shell sees it in `faction-android-top` (written by
    waydroid-setup) once the app itself has been on screen, and the app leaves open apps.
  - Android's home screen never flashes by on the way in. Android already open: Faction's Opening
    screen stays up while Android, still behind Faction, switches to the app, and its window comes
    forward once the app is in front (`faction-android-top`), at most 12 s later. Android not running:
    `waydroid-launch` keeps the window hidden through the boot the same way
    (`FACTION_ANDROID_HIDE_BOOT=0` shows the boot instead).
  - `android.apps_own = false` in the profile's settings goes back to the old behavior.
  - Android still runs as one engine: pausing on Home pauses all of it, and Android itself may close
    apps in the background when memory is low. Real per-app windows (Waydroid's multi-window mode)
    can't be told apart by gamescope (every Android window gets the same app id from the container's
    cgroup), so they would need an extra compositor in the image; not done.
- `android-apps launch <package>` opens an app in a running Android.
- Tiles use each app's Android TV banner (its own wide tile, `android:banner`) when it has one.
  `android-apps list` reads it from the installed APK (manifest, then resources.arsc, then the bitmap in
  base.apk or a density split APK) into `~/.local/state/faction/android-banners/`. Apps without a
  bitmap banner (phone apps, vector banners) keep their icon. Apps preinstalled in the Android image
  (not updated through Play) aren't under /data/app, so they keep their icon too.

## Android picks on Home (Watch Next and app rows)

Android TV apps publish what to watch to Android's TV provider: Watch Next (in progress, next
episode, new, watchlist) and their own preview rows ("Recommended streams", "Trending"...). Faction
shows them on Home: Watch Next joins Continue Watching (after Jellyfin's), the watchlist gets a row,
and up to 6 app rows follow the live rows. Settings > Apps > Android on Home turns it off, keeps
Watch Next out, or hides single rows. Google TV's own server-side picks ("For you") aren't in the
provider, so they can't be shown.

- `android-recs watch` runs as root from `waydroid-setup` once Android is ready
  (`FACTION_ANDROID_RECS=0` in /etc/faction/waydroid.conf turns it off). Every 2 minutes while
  Waydroid reports RUNNING, and right after a thaw, it reads the provider with `content query`
  through `lxc-attach` (never `waydroid shell`, which would thaw a paused Android).
- The copy goes to `/var/lib/waydroid/faction-recs/<uid>.json` (root:<profile group>, 0640), only for
  the profile whose Android it is. Pictures given as content:// links are copied out to `art-<uid>/`.
- Opening: the shell runs `android-recs open <id> <package>` (Android running) or
  `waydroid-launch app open <package> <id>` (cold). The id goes over `faction-recs/open-<uid>`, a FIFO
  owned by the profile; root opens only intents it read itself, and only into the app that published
  them (`am start`). An entry without a link opens its app.

## Slimmed Android

Once Android is ready, `waydroid-setup` switches off the parts of Android that Faction doesn't use,
listed in `/usr/share/faction/waydroid/slim.conf` (`<flavor> <package>`): Google Assistant / voice
search (about 200 MB, always running), the Chromecast receiver (phones can't reach it behind
Waydroid's NAT) and the Google TV phone-remote service. It uses `pm disable-user`, so nothing is
uninstalled. What it switched off is recorded in `/var/lib/waydroid/faction-slimmed`. A package whose
line is removed is switched back on at the next start, and so is everything when
`FACTION_ANDROID_SLIM=0` is set in `/etc/faction/waydroid.conf`. Play Store and Play services are never
listed. Android's own launcher stays installed (Android needs a home app) but is never shown for
apps opened from their tiles.
