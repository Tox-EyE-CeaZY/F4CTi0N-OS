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
- `android-apps launch <package>` opens an app in a running Android.
- Tiles use each app's Android TV banner (its own wide tile, `android:banner`) when it has one.
  `android-apps list` reads it from the installed APK (manifest, then resources.arsc, then the bitmap in
  base.apk or a density split APK) into `~/.local/state/faction/android-banners/`. Apps without a
  bitmap banner (phone apps, vector banners) keep their icon. Apps preinstalled in the Android image
  (not updated through Play) aren't under /data/app, so they keep their icon too.
