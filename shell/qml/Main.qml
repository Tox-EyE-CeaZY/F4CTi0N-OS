import QtQuick
import QtQuick.Window
import Faction

Window {
    id: win
    visible: true
    title: "Faction"
    color: "#060810"
    width: Launch.windowed ? Launch.width : Screen.width
    height: Launch.windowed ? Launch.height : Screen.height
    visibility: Launch.windowed ? Window.Windowed : Window.FullScreen
    property alias backdrop: bg
    property string screenshotPath: ""
    onScreenshotPathChanged: if (screenshotPath) (Launch.page.indexOf("overapp") >= 0 ? appOverlay.stage : stage).grabToImage(function (r) { r.saveToFile(win.screenshotPath); Qt.quit() }, Qt.size(1920, 1080))

    Binding { target: Theme; property: "lite"; value: Shell.lite }
    Binding { target: Theme; property: "reduceMotion"; value: Shell.reduceMotion }
    Binding { target: Theme; property: "accent"; value: Profiles.me.accent || "#7c5cff" }
    Component.onCompleted: Nav.window = win

    // screen-off idle mode: nothing renders behind a black cover, cursor hidden
    Rectangle {
        anchors.fill: parent; z: 1000; color: "black"; visible: Power.screenOff
        MouseArea { anchors.fill: parent; enabled: Power.screenOff; cursorShape: Qt.BlankCursor; hoverEnabled: true; acceptedButtons: Qt.AllButtons }
    }

    // 1080p logical stage, scaled to the output
    Item {
        id: stage
        visible: !Power.screenOff
        width: 1920; height: 1080
        anchors.centerIn: parent
        scale: Math.min(win.width / 1920, win.height / 1080)

        Background { id: bg; anchors.fill: parent; tintArt: "transparent" }

        FocusScope {
            id: root
            anchors.fill: parent
            focus: true

            Loader {
                id: content
                anchors.fill: parent
                focus: true
                sourceComponent: Shell.greeter || Launch.setup ? greeterComp : mainComp
                onLoaded: item.forceActiveFocus()
            }
            Component { id: mainComp; MainView { revealed: boot.done || boot.phase === "fly" } }
            // YouTube picture-in-picture after Home (under the overlays, over every page)
            PipWindow { id: pipWindow; lifted: quick.open; liftedBottom: quick.barTop; liftedRight: quick.barSide; liftedZ: quick.z + 1 }
            Component { id: greeterComp; GreeterView { setup: !!Launch.setup; preselect: Launch.preselect || "" } }

            // ---- overlays ----
            PairingOverlay { id: pairing }
            QrScreen { id: qr }
            NotificationsScreen { id: notifScreen }
            QuickMenu { id: quick }
            ModeSwitcher { id: modeSwitcher }
            Recents { id: recents }
            RemapScreen { id: remap }
            WhatsNew { id: whatsNew }
            ImageViewer { id: viewer }
            LiveGuide { id: liveGuide }
            StorePage { id: storePage }
            NowPlaying { id: nowPlaying }
            GameOverlay { id: gameOverlay }
            PromptDialog { id: prompt }
            WelcomeBack { id: welcomeBack }     // after a wake, until OK (Power.welcoming)
            StillWatching { id: stillWatching }  // long playback, no button: paused, asks (Power.askingStillWatching)
            ContextMenu {
                id: confirm
                onChosen: (id, t) => {
                    if (id === "desktop") Shell.requestDesktop(false)
                    else if (id.indexOf("de:") === 0) Shell.chooseDesktop(id.substring(3), t && t.thenSwitch)
                    else if (id === "rollback") Updates.rollback()
                    else if (id === "installNow") Shell.installUpdateNow(true)
                    else if (id === "forget") Devices.forget(t.id)
                    else if (id === "reset") Devices.resetDevice(t.id)
                    else if (id === "remap") remap.start(t.id)
                    else if (id === "sweep") remap.startSweep(t.id)
                    else if (id === "link") Profiles.link(Profiles.me.user, t.id)
                    else if (id === "unlink") Profiles.unlink(Profiles.me.user, t.id)
                }
            }
            Overlay {
                id: wizardOverlay
                property string mode: "add"
                dim: true
                closeOnBack: false
                Rectangle { anchors.fill: parent; color: Qt.rgba(0.02, 0.03, 0.07, 0.85) }
                Loader {
                    id: wizLoader
                    anchors.fill: parent
                    active: wizardOverlay.open
                    sourceComponent: ProfileWizard {
                        mode: wizardOverlay.mode
                        user: Profiles.me.user || ""
                        onFinished: (u, pk) => {
                            wizardOverlay.hide()
                            if (wizardOverlay.mode === "add") switchNew.popup({user: u}, [{id: "switch", label: "Switch to the new profile", icon: "user"}, {id: "stay", label: "Stay"}], "Profile created")
                        }
                        onCancelled: wizardOverlay.hide()
                    }
                    onLoaded: item.forceActiveFocus()
                }
                function start(m) { mode = m; show(); Qt.callLater(function () { if (wizLoader.item) wizLoader.item.forceActiveFocus() }) }
            }
            ContextMenu { id: switchNew; onChosen: (id, t) => { if (id === "switch") Profiles.switchTo(t.user) } }
            Overlay {
                id: linkOverlay
                property bool captureHome: true
                Glass {
                    anchors.centerIn: parent; width: 1000; height: 360
                    Column { anchors.centerIn: parent; spacing: 20
                        Icon { name: "gamepad"; size: 90; anchors.horizontalCenter: parent.horizontalCenter }
                        Text { text: "Press the Guide button on the controller to link"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold; anchors.horizontalCenter: parent.horizontalCenter }
                        Text { text: "On the profile picker, that controller will sign you in."; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small; anchors.horizontalCenter: parent.horizontalCenter } }
                }
                Connections {
                    target: Shell
                    function onRemoteAction(action, device) {
                        if (linkOverlay.open && action === "home" && device) {
                            Profiles.link(Profiles.me.user, device); linkOverlay.hide(); Shell.toast("Controller linked", "It now signs in " + (Profiles.me.name || "you"), "gamepad")
                        }
                    }
                }
            }
            Keyboard { id: osk }
            LaunchingOverlay { id: launchingOverlay }
            Toasts { id: toasts }
            VolumeHud { id: volumeHud }

            // safe-mode countdown hint
            Glass {
                visible: keys.safeArmed
                anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 60 }
                width: 900; height: 110; z: 998
                Text { anchors.centerIn: parent; text: "Keep holding Back + Home for Safe Mode… " + keys.safeLeft
                       color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body }
            }

            // ---- global keys: Home (tap = Home, hold = quick menu), Back+Home 10 s = Safe Mode ----
            QtObject {
                id: keys
                property bool homeDown: false
                property bool backDown: false
                property bool safeArmed: false
                property int safeLeft: 10
            }
            Timer { id: homeHold; interval: 600; onTriggered: { if (keys.homeDown && !keys.backDown && !Shell.greeter) { keys.homeDown = false; quick.show() } } }
            Timer { id: safeTimer; interval: 1000; repeat: true
                    onTriggered: { keys.safeLeft--; if (keys.safeLeft <= 7) keys.safeArmed = true
                                   if (keys.safeLeft <= 0) { stop(); keys.safeArmed = false; Shell.enterSafeMode() } } }
            function checkSafe() {
                if (keys.homeDown && keys.backDown) { keys.safeLeft = 10; safeTimer.restart() }
                else { safeTimer.stop(); keys.safeArmed = false }
            }
            // keyboard / remote media keys (the remote's D-Bus action does the same; Player acts once)
            function mediaKey(k) {
                if (k === Qt.Key_MediaTogglePlayPause || k === Qt.Key_MediaPlay) Player.toggle()
                else if (k === Qt.Key_MediaPause) Player.setPaused(true)
                else if (k === Qt.Key_MediaNext) Player.next()
                else if (k === Qt.Key_MediaPrevious) Player.prev()
                else if (k === Qt.Key_MediaStop) Player.stop()
                else return false
                return true
            }
            function homeTap() {
                var top = Nav.top()
                if (top && top.captureHome) return
                while (Nav.top()) Nav.top().hide()
                if (Osk.open) Osk.hide()
                if (content.item && content.item.goHome) content.item.goHome()
            }
            Keys.onPressed: (e) => {
                if (Theme.isHome(e.key) && e.key !== Qt.Key_Home) {
                    if (!e.isAutoRepeat) { keys.homeDown = true; homeHold.restart(); checkSafe() }
                    e.accepted = true
                } else if (Theme.isBack(e.key) && !e.isAutoRepeat) {
                    keys.backDown = true; checkSafe()
                    // the keyboard lost focus to something else: Back still closes it (Backspace there is a delete)
                    if (Osk.open && e.key !== Qt.Key_Backspace) { Osk.hide(); e.accepted = true }
                } else if (e.key === Qt.Key_Search) {
                    if (!Nav.top() && !Osk.open && content.item && content.item.goTab) {
                        content.item.goTab("search", true)
                        e.accepted = true
                    }
                } else if (!e.isAutoRepeat && Player.active && root.mediaKey(e.key)) {
                    e.accepted = true
                }
            }
            Keys.onReleased: (e) => {
                if (Theme.isHome(e.key) && e.key !== Qt.Key_Home && !e.isAutoRepeat) {
                    if (keys.homeDown && homeHold.running) { homeHold.stop(); root.homeTap() }
                    keys.homeDown = false; checkSafe(); e.accepted = true
                } else if (Theme.isBack(e.key) && !e.isAutoRepeat) { keys.backDown = false; checkSafe() }
            }
        }

        // a panel buried under the top overlay must never take the remote
        Connections {
            target: win
            function onActiveFocusItemChanged() { Nav.guardFocus() }
        }

        BootSplash {
            id: boot
            anchors.fill: parent
            useSystemAssets: false
            onHandoff: Shell.plymouthHandoff()
            onRevealed: if (!Shell.greeter && !Launch.setup && !(Launch.screenshot && Launch.page && Launch.page !== "boot")) Qt.callLater(whatsNew.maybeShow)
        }
        Timer { interval: 2500; running: true; onTriggered: boot.ready = true }   // never wait forever
    }

    // menus opened while an app is showing are drawn over the app, not in the shell
    AppOverlayWindow { id: appOverlay }

    Connections {
        target: Shell
        function onToast(t, b, i) { toasts.push(t, b, i) }
        function onNavigate(p) {
            if (p === "livetv") liveGuide.show()
            else if (p === "store") storePage.show()
            else if (p === "storeupdates") { storePage.show(); Qt.callLater(function () { Store.setMode("updates") }) }
            else if (p === "jellyfin") { if (content.item && content.item.goTab) { content.item.goTab("settings", false); content.item.pageItem.openCategory("jellyfin") } }
            else if (content.item && content.item.goTab) content.item.goTab(p, true) }
        function onShowImage(it) { viewer.view(it) }
        function onGameOverlay(acts, overApp) { if (overApp) appOverlay.showSidebar(acts); else gameOverlay.popup(acts) }
        function onAppOverlayClose() { appOverlay.closeAll() }
        function onAppOverlayDismiss() { appOverlay.closeAll(true) }
        function onRecentsRequested() {
            if (Shell.greeter) return
            if (gameOverlay.open) { gameOverlay.chosen = true; gameOverlay.hide() }   // the game stays behind
            recents.popup()
        }
        function onToastOverApp(t, b, i) { appOverlay.showToast(t, b, i) }
        function onVolumeHud(overApp) {
            if (overApp) { volumeHud.shown = false; appOverlay.showVolume() }
            else { appOverlay.hideVolume(); volumeHud.poke() }
        }
        function onHomeChanged() { if (Shell.home.length) boot.ready = true }
    }
    // picking a song opens the player (music plays in Faction, not in a separate window)
    Connections {
        target: Shell
        function onInstallPrompt(text, game) {
            confirm.popup(null, [{id: "installNow", label: game ? "Close the game and install" : "Close and install",
                                  icon: "download", danger: game}, {id: "cancel", label: "Cancel"}], text)
        }
        function onDesktopPicker(opts, thenSwitch) {
            var acts = opts.map(o => ({id: "de:" + o.id, icon: "desktop",
                label: o.name + (o.recommended ? " (recommended)" : "") + (o.current ? " \u2713" : "") + (o.method === "layer" ? " \u2022 advanced" : "")}))
            acts.push({id: "cancel", label: "Cancel"})
            confirm.popup({thenSwitch: thenSwitch}, acts, "Which desktop do you want?")
        }
    }
    Connections { target: Player; function onOpenRequested() { if (!Shell.greeter) nowPlaying.show() } }
    Connections {
        target: Modes
        function onOpenRequested(overApp) { if (Shell.greeter) return; if (overApp) appOverlay.showSwitcher(); else modeSwitcher.popup() }
        function onQuickMenuRequested(overApp) { if (Shell.greeter) return; if (overApp) appOverlay.showQuick(); else quick.show() }
    }
    // an unassigned button was pressed: offer to program it (at most once a minute per device, only on the TV home)
    property var _unboundAt: ({})
    Connections {
        target: Devices
        function onUnbound(id, code, name) {
            var now = Date.now()
            if (Shell.greeter || Modes.current !== "tv" || Nav.top() || now - (win._unboundAt[id] || 0) < 60000) return
            win._unboundAt[id] = now
            confirm.popup({id: id}, [{id: "remap", label: "Program this button", icon: "remote"},
                                     {id: "sweep", label: "Set up all buttons", icon: "remote"}, {id: "cancel", label: "Not now"}],
                          name + ": that button isn't assigned")
        }
    }
    Connections { target: Profiles; function onProfilesChanged() { if (Shell.greeter) boot.ready = true }
                                    function onSwitchRequested(u) { Qt.quit() } }
    Connections {
        target: Nav
        function onRequest(what, arg) {
            switch (what) {
            case "qr": qr.show(); break
            case "notifications": notifScreen.show(); break
            case "nowPlaying": if (Player.active) nowPlaying.show(); break
            case "pairing": pairing.reason = "user"; pairing.show(); break
            case "quick": quick.show(); break
            case "livetv": liveGuide.show(); break
            case "store": storePage.openSearch(arg || ""); break
            case "settings": if (content.item && content.item.goTab) { content.item.goTab("settings", false); content.item.pageItem.openCategory(arg || "network") } break
            case "addProfile": wizardOverlay.start("add"); break
            case "editProfile": wizardOverlay.start("edit"); break
            case "setPasskey": wizardOverlay.start("passkey"); break
            case "linkController": linkOverlay.show(); break
            case "confirmDesktop": confirm.popup(null, [{id: "desktop", label: "Switch to Desktop", icon: "desktop"}, {id: "cancel", label: "Cancel"}], "Switch to Desktop? TV mode closes until you come back."); break
            case "confirmRollback": confirm.popup(null, [{id: "rollback", label: "Roll back on next restart", icon: "restart", danger: true}, {id: "cancel", label: "Cancel"}], "Go back to the previous version?"); break
            case "deviceMenu": {
                var linked = (Profiles.me.linked_devices || []).indexOf(arg.id) >= 0
                var acts = []
                if (arg.kind === "gamepad") acts.push(linked ? {id: "unlink", label: "Unlink from me", icon: "user"} : {id: "link", label: "Link to me (signs me in)", icon: "user"})
                acts.push({id: "remap", label: "Customize buttons", icon: "remote"})
                if (arg.kind !== "phone") acts.push({id: "sweep", label: "Set up all buttons", icon: "remote"})
                acts.push({id: "reset", label: "Reset buttons", icon: "refresh"})
                acts.push({id: "forget", label: "Forget", icon: "trash", danger: true})
                confirm.popup(arg, acts, arg.name); break
            }
            case "jellyfinSignIn": Shell.toast("Jellyfin", "Open the Jellyfin app (Apps) after setup to sign in", "media"); break
            }
        }
    }

    // dev helpers: --page opens something straight away; --screenshot skips the boot animation
    Timer {
        interval: 50; running: true
        onTriggered: {
            if (Launch.screenshot && Launch.page !== "boot") boot.finishNow()
            var p = Launch.page
            if (!p || p === "boot") return
            if (["home", "apps", "media", "games", "search", "settings"].indexOf(p) >= 0 && content.item.goTab) content.item.goTab(p, true)
            else if (p === "qr") qr.show()
            else if (p === "notifications") notifScreen.show()
            else if (p === "nowplaying" || p === "playing") {
                Player.playQueue([{title: "Midnight City", path: "/run/media/tv/SANDISK/Midnight City.flac", kind: "audio", duration: 243},
                                  {title: "Blue Hour", path: "/run/media/tv/SANDISK/Blue Hour.flac", kind: "audio", duration: 198},
                                  {title: "Tides", path: "/run/media/tv/SANDISK/Tides.flac", kind: "audio", duration: 260},
                                  {title: "Northern Lights", path: "/run/media/tv/SANDISK/Northern Lights.flac", kind: "audio", duration: 231}], 0)
                Player.seekTo(71)
                if (p === "playing") Qt.callLater(function () { nowPlaying.hide(); content.item.goTab("home", true) })
            }
            else if (p === "pairing") { Devices.startSeeking("boot") }
            else if (p === "quick" || p === "quickpip") quick.show()
            else if (p === "livetv") liveGuide.show()
            else if (p === "store") storePage.show()
            else if (p === "storeupdates") { storePage.show(); Qt.callLater(function () { Store.setMode("updates") }) }
            else if (p === "installing") { Apps.devDemoInstalls(); content.item.goTab("apps", true) }
            else if (p === "quickplaying") { Player.playItem({title: "Midnight City", path: "/run/media/tv/SANDISK/Midnight City.flac", kind: "audio", duration: 243})
                                             Qt.callLater(function () { nowPlaying.hide(); quick.show() }) }
            else if (p === "switcher") Modes.open()
            else if (p === "recents") Shell.openRecents()
            else if (p === "overapp") appOverlay.showSwitcher()
            else if (p === "volume") volumeHud.poke()
            else if (p === "volumeoverapp") appOverlay.showVolume()
            else if (p === "quickoverapp") appOverlay.showQuick()
            else if (p === "screenoff") Power.enterScreenOff()
            else if (p === "welcome") Power.demoWelcome()
            else if (p === "stillwatching") Power.demoStillWatching()
            else if (p === "remap") remap.start("bt:xbox")
            else if (p === "sweep") remap.startSweep("bt:siri")
            else if (p === "osk") Osk.request("Search YouTube", "lo-fi", "dev", "search")
            else if (p === "install") Prompts.offerInstall("/run/media/tv/USB/tube-viewer.faction", "usb")
            else if (p === "unsafe") Prompts.offerInstall("/run/media/tv/USB/glass-theme.faction", "usb")
            else if (p === "caution") Prompts.offerInstall("/run/media/tv/USB/mal-provider.faction", "usb")
            else if (p === "whatsnew") whatsNew.maybeShow()
            else if (p === "addProfile") wizardOverlay.start("add")
            else if (p === "profileLook") { wizardOverlay.start("edit"); Qt.callLater(function () { if (wizLoader.item) wizLoader.item.stepIndex = 1 }) }
            else if (p.indexOf("settings:") === 0) Nav.go("settings", p.split(":")[1])
        }
    }
}
