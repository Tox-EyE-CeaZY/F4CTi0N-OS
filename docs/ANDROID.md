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
