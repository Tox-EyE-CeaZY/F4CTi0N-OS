# Changelog

User-facing notes shown in "What's new" after an update. Add lines under **Unreleased** as
`- new: …`, `- improved: …`, `- fixed: …`. CI stamps them with the build version.

## Unreleased
- fixed: Holding OK on YouTube now opens the video options menu (the TV UI never saw the key being held). Off by default for now (setting youtube.longpress = on).
- fixed: A remote button that got stuck (its release was lost) no longer blocks that button for every other remote; it is let go automatically.
- improved: The Siri Remote touch surface moves the cursor smoothly instead of in small jumps, and slow, fine moves are no longer lost.
- improved: YouTube shows a splash screen while it loads instead of a blank gray window.
- fixed: Bluetooth now repairs itself. If it gets switched off, blocked, or the Bluetooth chip stops answering, Faction turns it back on, restarts Bluetooth, and re-plugs the chip if needed, so your remote can reconnect.
- fixed: A paired remote that fell asleep no longer brings up "Looking for remotes" over what you are watching. Press any button and it reconnects. Remotes that connect are also picked up more reliably.
- fixed: Switch to Desktop now asks which desktop you want the first time (KDE Plasma recommended, GNOME, or advanced others). Change it later in Settings → Desktop environment.
- fixed: The Store uses Flatpak staging without FUSE so Kodi and other shared runtime installs can finish under the package service.
- improved: The App Store uses four centered app cards per row, with centered tabs and search.
- fixed: Prevented a browser overlay update loop that could leave the page unresponsive.
- improved: Browser, Jellyfin and YouTube settings now live under Settings → Apps.
- new: In Browser, Menu switches the remote to a native pointer for site permission prompts. Search toggles the toolbar in pointer mode. Back returns to directional navigation.
- new: Browser settings offer Google Chrome for protected playback. The phone remote shows browser controls while Browser is open.
- new: Add a website to Faction Apps from the browser controls.
- fixed: The browser start page uses less GPU work, and Back leaves the page instead of blurring an idle search field.
- fixed: Browser navigation keeps remote swipes, arrows and OK in directional mode. Hold OK to switch to the on-screen cursor.
- fixed: In Updates, press Right from Check now to reach Restart to update. Down skips to Update apps.
- new: Double-tap Home to see the last captured view of each open app. Artwork appears when a preview is unavailable.
- fixed: Chromium starts from a local TV page even if the extension has not loaded. On supported connection errors, press OK to reload.
- improved: Select a failed Store install to read the error at your own pace and retry. Downloads no longer show a fixed 15%.
- fixed: Kodi and other Store apps can recover missing Apps entries without downloading again. Faction checks for installed icons when refreshing Apps.
- improved: Apps fits five tiles per row. Search has a wider field and larger results, with short rows centered on both screens.
- new: Search apps, games, local media and Jellyfin together from the Search tab or your remote’s Search button.
- improved: Home explains when you’re offline, have no pins or need to retry loading apps.
- fixed: Updates shows when a check failed or system status is unavailable.
- improved: Wide app icons keep their proportions. Cards remain visible with software rendering.
- new: Turn off built-in YouTube hardware acceleration in Display & Sound if you see a gray screen.
- improved: Controller and touchpad routing now follow the same foreground app when switching windows.
- fixed: The YouTube logo now has its original wide shape on app tiles.
- improved: Apple TV remote touch surface: short swipes move one step, click or tap the top, bottom, left or right edge for that arrow, and in the browser it turns into a trackpad with tap to click.
- fixed: Pluto TV no longer shows a second volume bar (mpv's own "Volume: 110%" text and bar) next to Faction's when you change the volume.
- new: Double-tap Home to see what's open, like Apple TV. Pick one to jump back to it, or press Down to close it. Also in the quick menu as "Open apps".
- fixed: Apps stay open in the background. Opening Browser or YouTube when it's already open brings it back right away instead of doing nothing or waiting for it to close, and starting a game no longer closes the other apps.
- fixed: After leaving Steam, the remote moves around Faction again. Steam's own menu was quietly keeping the remote.
- fixed: Closing Steam from the open-apps list asks Steam to shut down and, if it freezes on "Shutting down Steam", finishes the job. Faction also clears a Steam that froze while exiting by itself.
- new: Hold Power for 3 seconds to restart. It works even if everything else has frozen; keep holding (or press it again) to force it. A tap still puts the TV to sleep.
- new: A Jellyfin app in Apps (pinned to Home) and Settings › Jellyfin. Find servers on your network or type an address, then sign in with a Quick Connect code (no typing) or a user name and password. Sign out or switch servers any time; once signed in the app takes you to your library on Home.
- new: Pluto TV with a live TV guide. Open Pluto TV from Home to browse hundreds of free channels by category and see what's on now and next; press OK to watch. While watching, Up/Down or the channel buttons change channel and Back returns to the guide. After you open it once, Home gets an "On now" row.
- fixed: The Apple TV (Siri) Remote now works: buttons, swipes, and its touch surface as a pointer in the browser.
- fixed: Coming back from Desktop mode no longer leaves the remote dead, the screen flashing or the controller dropping. Leaving the desktop now closes everything it started (like Steam) before TV mode opens.
- new: In Desktop mode, the remote's Input button and holding Home open a menu: Back to F4CTi0N, Steam Big Picture, or stay on the desktop.
- new: Use your own picture as your profile avatar. Pictures in Downloads and Pictures show up after the built-in avatars in Pick your look.
- fixed: The remote's volume buttons now work everywhere in TV mode (home, apps, videos, games), not just in the Desktop and the music player.
- new: A volume indicator slides in at the top right when you change the volume or mute, on top of whatever is playing.
- improved: The quick menu (hold Home) now darkens what's behind it, so its buttons are easy to read over bright apps and videos.
- fixed: Settings › Updates › Check now works. It used to fail with "Updater unavailable"; it now downloads the newest system update and tells you when it is ready, that you are up to date, or why it could not check.
- new: Navigation sounds: a soft tick as you move between buttons, a blip on OK and a lower one on Back. Turn them off in Settings › Display & Sound.
- improved: Apps, tiles and menu buttons now dip and spring back when you press OK, so every press visibly lands.
- fixed: Phones and SSH no longer hang forever when connecting over Wi-Fi (Wi-Fi power saving is off, so the TV always answers).
- fixed: The phone remote's certificate now matches the TV's current network address, so phones only see the usual one-time warning.
- fixed: A menu opened on top of another one (like the quick menu over button setup) now always shows on top and gets the remote, instead of opening hidden underneath.
- new: The Input menu has Terminal (a text console) and Claude Code (Remote Control, installed on first use). Press Input on any console to get back to the TV.
- new: "Set up all buttons" walks through every remote button in one go: press each one when asked, hold it to make it a long press, or tap one you already set to skip.
- new: Hold a button for about a second while programming it to use it only when held; its normal press stays the same.
- fixed: After programming a button, the button list stays where you were instead of jumping back to the top.
- improved: The automatic installer warns that copying the system from USB can take 20-40+ minutes with no visible progress.
- fixed: The automatic installer no longer stops at "Root password" and "User creation"; your first profile is still made in first-time setup.
- new: First F4CTi0N OS preview: TV home, profiles, remotes and controllers, phone remote, Jellyfin, USB media, browser, add-ons.
- fixed: A remote whose first connection hiccuped after pairing is no longer forgotten, and Bluetooth stays on at boot so paired remotes reconnect.
- new: Paramount+ app. The first launch installs Google Chrome from Flathub (it includes the Widevine DRM that Paramount+ needs), then it opens Paramount+ full screen. Your Browser engine setting stays as it is.

