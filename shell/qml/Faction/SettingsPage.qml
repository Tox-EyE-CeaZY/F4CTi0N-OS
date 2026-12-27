import QtQuick

// tvOS-style settings: categories on the left, details on the right.
FocusScope {
    id: page
    signal upOut()
    property var cats: [
        {id: "network", label: "Network", icon: "wifi"},
        {id: "remotes", label: "Remotes & Controllers", icon: "remote"},
        {id: "phone", label: "Phone Remote", icon: "phone"},
        {id: "profile", label: "Profiles", icon: "user"},
        {id: "display", label: "Display & Sound", icon: "tv"},
        {id: "apps", label: "Apps", icon: "apps"},
        {id: "power", label: "Power", icon: "power"},
        {id: "updates", label: "Updates", icon: "download"},
        {id: "system", label: "System", icon: "settings"}
    ]
    property string cat: cats[catList.currentIndex].id
    readonly property var appSettings: [
        {id: "browser", label: "Browser", icon: "chromium", panel: browserPanel},
        {id: "jellyfin", label: "Jellyfin", icon: "jellyfin", panel: jellyfinPanel},
        {id: "youtube", label: "YouTube", icon: "youtube", panel: youtubePanel},
        {id: "android", label: "Android on Home", icon: "android", panel: androidPanel}
    ]
    property var selectedApp: null
    onCatChanged: selectedApp = null

    function openCategory(id) {
        // Keep existing shortcuts, including Jellyfin's sign-in route.
        const app = appSettings.find(entry => entry.id === id)
        const category = cats.findIndex(entry => entry.id === (app ? "apps" : id))
        if (category < 0) return
        catList.currentIndex = category
        selectedApp = app || null
        Qt.callLater(function () { panelLoader.forceActiveFocus() })
    }

    function closeAppSettings() {
        if (!selectedApp) return false
        const index = appSettings.findIndex(entry => entry.id === selectedApp.id)
        selectedApp = null
        Qt.callLater(function () {
            if (page.cat === "apps" && !selectedApp)
                panelLoader.item.restoreSelection(index)
        })
        return true
    }

    Text { x: Theme.margin; y: 150; text: "Settings"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }

    ListView {
        id: catList
        x: Theme.margin; y: 250
        width: 520; height: parent.height - y - 40
        spacing: 8; focus: true
        model: page.cats
        keyNavigationEnabled: true
        interactive: false
        delegate: SettingRow {
            id: catRow
            property bool cur: ListView.isCurrentItem
            width: catList.width
            label: modelData.label; icon: modelData.icon; chevron: true
            focus: ListView.isCurrentItem
            onClicked: panelLoader.forceActiveFocus()
            Rectangle {   // current marker when focus is in the panel
                visible: catRow.cur && !catList.activeFocus
                anchors.fill: parent; radius: 22; color: Qt.rgba(1, 1, 1, 0.10); z: -1
            }
        }
        Keys.onRightPressed: panelLoader.forceActiveFocus()
        Keys.onUpPressed: (e) => { if (currentIndex === 0) page.upOut(); else decrementCurrentIndex() }
    }

    Glass {
        id: panelGlass
        x: Theme.margin + 560; y: 240
        width: parent.width - x - Theme.margin; height: parent.height - y - 50
        Loader {
            id: panelLoader
            anchors.fill: parent; anchors.margins: 36
            focus: true
            sourceComponent: page.cat === "apps" && page.selectedApp ? page.selectedApp.panel
                : ({network: netPanel, remotes: remotesPanel, phone: phonePanel, profile: profilePanel,
                    display: displayPanel, apps: appsPanel, power: powerPanel, updates: updatesPanel,
                    system: systemPanel})[page.cat]
            Keys.onLeftPressed: if (!page.closeAppSettings()) catList.forceActiveFocus()
            Keys.onPressed: (event) => {
                if (Theme.isBack(event.key) && page.closeAppSettings()) event.accepted = true
            }
            Keys.onUpPressed: catList.forceActiveFocus()
            onLoaded: if (activeFocus) item.forceActiveFocus()
            onActiveFocusChanged: if (activeFocus && item) item.forceActiveFocus()
        }
    }

    // ---- scrolling panel with d-pad focus walking ----
    component Panel: Flickable {
        id: fl
        default property alias content: col.data
        property alias spacing: col.spacing
        anchors.fill: parent
        contentHeight: col.height + 50
        clip: true
        interactive: false
        boundsBehavior: Flickable.StopAtBounds
        Behavior on contentY { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        // Inset so focused buttons (scaled up, with a glow ring) aren't cut off by clip.
        Column { id: col; x: 14; y: 10; width: fl.width - 28; spacing: 14 }
        function focusables(item, out) {
            for (var i = 0; i < item.children.length; i++) {
                var c = item.children[i]
                if (!c.visible) continue
                if (c.activeFocusOnTab) out.push(c)
                else focusables(c, out)
            }
            return out
        }
        function move(d) {
            var list = focusables(col, [])
            var idx = -1
            for (var i = 0; i < list.length; i++) if (list[i].activeFocus) idx = i
            var n = idx + d
            if (n < 0 || n >= list.length) return false
            list[n].forceActiveFocus()
            reveal(list[n])
            return true
        }
        function reveal(it) {
            var p = it.mapToItem(col, 0, 0)
            if (p.y < contentY) contentY = Math.max(0, p.y - 20)
            else if (p.y + it.height > contentY + height) contentY = Math.min(contentHeight - height, p.y + it.height - height + 20)
        }
        onActiveFocusChanged: if (activeFocus) { var l = focusables(col, []); if (l.length) { l[0].forceActiveFocus(); contentY = 0 } }
        Keys.onDownPressed: (e) => { e.accepted = move(1) }
        Keys.onUpPressed: (e) => { e.accepted = move(-1) }
    }
    component Heading: Text {
        color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold
        topPadding: 8; bottomPadding: 4
    }
    component Note: Text {
        width: parent ? parent.width : 800
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 24; wrapMode: Text.WordWrap
    }

    // ---------------- Network ----------------
    Component {
        id: netPanel
        Panel {
            id: np
            property string pending: ""
            Heading { text: "Network" }
            SettingRow {
                label: Net.state.connected ? Net.state.connected.ssid : (Net.state.available ? "Not connected" : "Network service unavailable")
                detail: Net.state.connected ? (Net.state.connected.kind === "ethernet" ? "Wired connection" : "Connected · signal " + Net.state.connected.strength + "%") : ""
                icon: Net.state.connected && Net.state.connected.kind === "ethernet" ? "globe" : "wifi"
                activeFocusOnTab: false
            }
            SettingRow { visible: !!(Net.state.connected && Net.state.connected.ip); label: "IP address"; value: Net.state.connected ? Net.state.connected.ip : ""; icon: "globe"; activeFocusOnTab: false }
            SettingRow { visible: !!(Net.state.connected && Net.state.connected.gateway); label: "Router (gateway)"; value: Net.state.connected ? Net.state.connected.gateway : ""; icon: "globe"; activeFocusOnTab: false }
            SettingRow { visible: !!(Net.state.connected && (Net.state.connected.dns || []).length > 0); label: "DNS"; value: Net.state.connected ? (Net.state.connected.dns || []).join(", ") : ""; icon: "globe"; activeFocusOnTab: false }
            SettingRow { visible: !!(Net.state.connected && Net.state.connected.mac); label: "MAC address"; value: Net.state.connected ? Net.state.connected.mac : ""; icon: "globe"; activeFocusOnTab: false }
            SettingRow { visible: !!(Net.state.connected && !Net.state.connected.internet); label: "No internet access"; detail: "Connected to the network, but the internet isn't reachable"; icon: "wifi"; activeFocusOnTab: false }
            TvButton { text: Net.busy ? "Connecting…" : "Scan again"; icon: "refresh"; activeFocusOnTab: true; onClicked: Net.scan() }
            Heading { text: "Wi-Fi networks"; visible: (Net.state.aps || []).length > 0 }
            Repeater {
                model: Net.state.aps || []
                SettingRow {
                    label: modelData.ssid
                    detail: (modelData.active ? "Connected · " : "") + (modelData.secure ? "Secured" : "Open")
                    value: modelData.strength + "%"
                    icon: modelData.secure ? "lock" : "wifi"
                    onClicked: {
                        if (modelData.active) return
                        if (modelData.secure) { np.pending = modelData.ssid; pw.text = ""; pw.hint = "Password for " + modelData.ssid; pw.edit() }
                        else Net.connectTo(modelData.ssid, "")
                    }
                }
            }
            TvField { id: pw; visible: false; mode: "password"; onAccepted: (t) => Net.connectTo(np.pending, t) }
            Note { text: "Tip: you can type passwords on your phone. Scan the code in Phone Remote." }
        }
    }

    // ---------------- Remotes & controllers ----------------
    Component {
        id: remotesPanel
        Panel {
            id: rp
            property var learnDevice: null
            Heading { text: "Remotes & Controllers" }
            TvButton { text: "Pair a remote or controller"; icon: "bluetooth"; primary: true; activeFocusOnTab: true
                       onClicked: { Devices.startSeeking("user"); Nav.go("pairing") } }
            Repeater {
                model: Devices.devices
                SettingRow {
                    label: modelData.name
                    detail: ({gamepad: "Controller", remote: "Remote", keyboard: "Keyboard", mouse: "Mouse", ir: "IR remote", phone: "Phone"})[modelData.kind] + " · " + modelData.bus.toUpperCase()
                    value: modelData.battery !== undefined ? modelData.battery + "%" : ""
                    icon: modelData.kind === "gamepad" ? "gamepad" : modelData.kind === "phone" ? "phone" : modelData.kind === "keyboard" ? "keyboard" : "remote"
                    chevron: true
                    onClicked: Nav.go("deviceMenu", modelData)
                }
            }
            Note { visible: Devices.devices.length === 0; text: "Nothing connected yet." }
            Heading { text: "Mouse mode" }
            Note { text: "Works in every app and in F4CTi0N: the touchpad, arrows or stick move a pointer, OK clicks. Apple TV remote: hold Play/Pause. onn remote: hold Back. Controller: press the right stick in. Change the button below, or per remote under its Buttons." }
            SettingRow { label: "Mouse mode"; icon: "mouse"; toggle: true; checked: Devices.mouseMode
                         onClicked: Devices.setMouseMode(!Devices.mouseMode) }
            Heading { text: "Program a remote" }
            Note { text: "Teach any IR or Bluetooth remote: pick a function, then press the button you want for it." }
            Repeater {
                model: ["select", "back", "home", "menu", "up", "down", "left", "right", "play_pause", "vol_up", "vol_down", "mute", "search", "keyboard", "mouse_mode"]
                SettingRow {
                    label: ({select: "Select / OK", back: "Back", home: "Home", menu: "Menu", up: "Up", down: "Down", left: "Left", right: "Right",
                             play_pause: "Play / Pause", vol_up: "Volume up", vol_down: "Volume down", mute: "Mute", search: "Search", keyboard: "Keyboard",
                             mouse_mode: "Mouse mode (on / off)"})[modelData]
                    value: Devices.learn.active && Devices.learn.action === modelData ? "Press a button…"
                         : (Devices.learn.code && Devices.learn.action === modelData ? "Learned " + Devices.learn.code : "")
                    onClicked: Devices.startLearn(modelData, "")
                }
            }
            Keys.onPressed: (e) => { if (Theme.isBack(e.key) && Devices.learn.active) { Devices.cancelLearn(); e.accepted = true } }
        }
    }

    // ---------------- Phone remote ----------------
    Component {
        id: phonePanel
        Panel {
            Heading { text: "Use your phone as a remote" }
            Note { text: "Scan with your phone camera. You get a touchpad, buttons and a full keyboard, and can send apps to install from GitHub." }
            Row {
                spacing: 40
                Rectangle {
                    width: 340; height: 340; radius: 24; color: "white"
                    Image { anchors.fill: parent; anchors.margins: 18; source: Remote.info.qr || ""; smooth: false; fillMode: Image.PreserveAspectFit }
                    Text { anchors.centerIn: parent; visible: !Remote.info.qr; text: Remote.info.error ? "Unavailable" : "Loading…"; color: "#333"; font.pixelSize: 26 }
                }
                Column {
                    spacing: 16; width: 520
                    Text { text: Remote.info.url || ""; color: Theme.textDim; font.family: Theme.font; font.pixelSize: 24; wrapMode: Text.WrapAnywhere; width: parent.width }
                    Text { text: Remote.clients.length ? Remote.clients.length + " phone(s) connected" : "No phones connected"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body }
                    TvButton { text: "New code"; icon: "refresh"; activeFocusOnTab: true; onClicked: Remote.refresh() }
                }
            }
            SettingRow { label: "Phone remote"; toggle: true; checked: Settings.values["remote.phone_enabled"] !== false
                         onClicked: Settings.set("remote.phone_enabled", !checked) }
            Component.onCompleted: Remote.refresh()
        }
    }

    // ---------------- Profiles ----------------
    Component {
        id: profilePanel
        Panel {
            Heading { text: "Profiles" }
            Row {
                spacing: 24
                // Avatar ring sits 5px outside the image; pad so it clears the panel edge.
                leftPadding: 24; topPadding: 8; bottomPadding: 8
                Avatar { size: 120; avatar: Profiles.me.avatar || "fox"; accent: Profiles.me.accent || Theme.accent; ring: true }
                Column { anchors.verticalCenter: parent.verticalCenter
                    Text { text: Profiles.me.name || ""; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h2; font.weight: Font.Bold }
                    Text { text: Profiles.me.has_pin ? "Passkey on" : "No passkey"; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small } }
            }
            SettingRow { label: "Edit name, avatar and color"; icon: "palette"; chevron: true; onClicked: Nav.go("editProfile", Profiles.me) }
            SettingRow { label: Profiles.me.has_pin ? "Change passkey" : "Add a passkey"; icon: "lock"; chevron: true
                         detail: "6 presses on your controller, remote or phone"; onClicked: Nav.go("setPasskey", Profiles.me) }
            SettingRow { visible: !!Profiles.me.has_pin; label: "Remove passkey"; icon: "close"; onClicked: Profiles.clearPasskey(Profiles.me.user) }
            SettingRow { label: "Link a controller to me"; icon: "gamepad"; chevron: true
                         detail: (Profiles.me.linked_devices || []).length + " linked · press Guide on it at the picker to sign in"
                         onClicked: Nav.go("linkController", Profiles.me) }
            SettingRow { label: "Switch profile"; icon: "user"; onClicked: Profiles.switchTo("") }
            SettingRow { label: "Add a profile"; icon: "plus"; onClicked: Nav.go("addProfile") }
        }
    }

    // ---------------- Display & sound ----------------
    Component {
        id: displayPanel
        Panel {
            Heading { text: "Display & Sound" }
            SettingRow { label: "Reduce motion"; detail: "Fewer animations, no ambient background"; toggle: true
                         checked: !!Settings.values["ui.reduce_motion"]; onClicked: Settings.set("ui.reduce_motion", !checked) }
            // Wallpaper: a picture from this profile's Downloads / Pictures behind everything, or the
            // default animated backdrop. The setting lives in the profile's own settings file.
            SettingRow { label: "Wallpaper"; icon: "palette"
                         value: Settings.values["ui.wallpaper"] ? "Picture" : "Default"
                         detail: "A picture from your Downloads or Pictures"
                         activeFocusOnTab: false }
            ListView {
                id: wallList
                width: parent.width; height: 190
                orientation: ListView.Horizontal; spacing: 18; clip: true
                activeFocusOnTab: true; keyNavigationEnabled: true
                leftMargin: 6; rightMargin: 6
                highlightMoveDuration: Theme.fast
                property var choices: [""].concat(Profiles.pictures())
                model: choices
                currentIndex: Math.max(0, choices.indexOf(Settings.values["ui.wallpaper"] || ""))
                delegate: FocusScope {
                    id: wCell
                    required property string modelData
                    required property int index
                    width: 280; height: 170; y: 10
                    readonly property bool chosen: (Settings.values["ui.wallpaper"] || "") === modelData
                    scale: activeFocus ? 1.06 : 1
                    Behavior on scale { NumberAnimation { duration: Theme.fast } }
                    Rectangle {
                        anchors.fill: parent; radius: 18; color: "#10142a"; clip: true
                        border.width: wCell.activeFocus ? 5 : (wCell.chosen ? 3 : 0); border.color: "white"
                        Image {
                            anchors.fill: parent; visible: wCell.modelData !== ""
                            source: wCell.modelData; asynchronous: true; cache: false
                            sourceSize: Qt.size(320, 180); fillMode: Image.PreserveAspectCrop
                        }
                        Text { visible: wCell.modelData === ""; anchors.centerIn: parent; text: "Default"
                               color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body }
                    }
                    Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (!e.isAutoRepeat) Settings.set("ui.wallpaper", wCell.modelData) } }
                    MouseArea { anchors.fill: parent; onClicked: Settings.set("ui.wallpaper", wCell.modelData) }
                }
            }
            SettingRow { label: "Navigation sounds"; toggle: true; checked: Settings.values["ui.sounds"] !== false
                         onClicked: Settings.set("ui.sounds", !checked) }
            SettingRow {
                label: "Volume leveling"
                value: ({normal: "On", night: "Night mode", off: "Off"})[Settings.values["sound.leveling"] || "normal"]
                detail: "Select to cycle. Keeps every app, show and ad at about the same loudness. Night mode also tames explosions."
                chevron: true
                onClicked: {
                    const modes = ["normal", "night", "off"]
                    Settings.set("sound.leveling", modes[(modes.indexOf(Settings.values["sound.leveling"] || "normal") + 1) % modes.length])
                }
            }
            SettingRow {
                readonly property var eq: Settings.values["sound.eq"] || {}
                label: "Equalizer"; chevron: true
                value: eq.enabled ? "On" : "Off"
                detail: "Tune bass and treble for all sound with the Equalizer add-on from the Store"
                onClicked: Nav.go("store", "Equalizer")
            }
            SettingRow { label: "Graphics mode"; value: Shell.lite ? "Lite (no live blur)" : "Full"; activeFocusOnTab: true
                         detail: "Chosen automatically at boot from your GPU" }
        }
    }

    Component {
        id: appsPanel
        Panel {
            function restoreSelection(index) {
                const row = appRows.itemAt(index)
                if (row) row.forceActiveFocus()
            }
            Heading { text: "Apps" }
            Repeater {
                id: appRows
                model: page.appSettings
                delegate: SettingRow {
                    required property var modelData
                    label: modelData.label; icon: modelData.icon; chevron: true
                    onClicked: page.selectedApp = modelData
                }
            }
            SettingRow { label: "Pause apps on Home"; toggle: true
                         detail: "Apps and games behind Faction stop using the processor and graphics, like on a console, and carry on where they were. Music, picture-in-picture and downloads keep going. Online games may disconnect."
                         checked: Settings.values["apps.freeze_on_home"] !== false
                         onClicked: Settings.set("apps.freeze_on_home", !checked) }
            SettingRow { label: "Get Steam ready at start-up"; toggle: true
                         detail: "Steam starts quietly in the background after Home is up, so games and Steam open without its loading and sign-in. Uses about half a gigabyte of memory."
                         checked: Settings.values["steam.preload"] !== false
                         onClicked: Settings.set("steam.preload", !checked) }
            SettingRow { label: "Get Android ready at start-up"; toggle: true
                         detail: "Android starts in the background and is paused on its home screen, so Android apps open straight away. Needs Pause apps on Home and at least 8 GB of memory; it's closed again if memory runs low."
                         checked: Settings.values["android.preload"] === true
                         onClicked: Settings.set("android.preload", !checked) }
        }
    }

    Component {
        id: androidPanel
        Panel {
            Heading { text: "Android on Home" }
            SettingRow { label: "Show Android picks on Home"; toggle: true
                         detail: "What your Android apps suggest: things you're watching, and each app's own rows. Updated while Android runs, so it can be a few minutes behind."
                         checked: Settings.values["android.home_rows"] !== false
                         onClicked: Settings.set("android.home_rows", !checked) }
            SettingRow { label: "Add Watch Next to Continue Watching"; toggle: true
                         visible: Settings.values["android.home_rows"] !== false
                         detail: "Shows and videos you started in Android apps, beside the ones from Jellyfin."
                         checked: Settings.values["android.watch_next"] !== false
                         onClicked: Settings.set("android.watch_next", !checked) }
            Heading { text: "App rows"; visible: Settings.values["android.home_rows"] !== false }
            SettingRow { visible: Settings.values["android.home_rows"] !== false && Shell.androidRows.length === 0
                         label: "No app rows yet"; activeFocusOnTab: false
                         detail: "Open Android apps once. Their rows show up here after Android has run for a few minutes." }
            Repeater {
                model: Settings.values["android.home_rows"] !== false ? Shell.androidRows : []
                delegate: SettingRow {
                    required property var modelData
                    label: modelData.title; detail: modelData.app; toggle: true
                    checked: (Settings.values["android.hidden_rows"] || []).indexOf(modelData.key) < 0
                    onClicked: Shell.setAndroidRowShown(modelData.key, !checked)
                }
            }
            SettingRow { visible: Settings.values["android.home_rows"] !== false && Shell.androidRows.length > 6
                         label: "Home shows the first 6 rows that are on"; activeFocusOnTab: false
                         detail: "Turn some off to bring others in." }
        }
    }

    Component {
        id: youtubePanel
        Panel {
            Heading { text: "YouTube" }
            SettingRow { label: "Hardware acceleration"; toggle: true
                         detail: "For a gray screen, turn this off, close YouTube and reopen it."
                         checked: Settings.values["youtube.gpu"] !== "off"
                         onClicked: Settings.set("youtube.gpu", checked ? "off" : "on") }
            SettingRow {
                label: "Video format"
                value: ({auto: "Automatic", h264: "H.264 only", any: "Everything"})[Settings.values["youtube.codec"] || "auto"]
                detail: "Select to cycle. Automatic skips formats this TV would decode on its processor (hotter, more power) and keeps the rest. H.264 only usually caps YouTube at 1080p. Takes effect the next time YouTube opens."
                chevron: true
                onClicked: {
                    const modes = ["auto", "h264", "any"]
                    Settings.set("youtube.codec", modes[(modes.indexOf(Settings.values["youtube.codec"] || "auto") + 1) % modes.length])
                }
            }
            SettingRow { label: "Keep playing on Home"; toggle: true
                         detail: "Home during a video shows it in a small window. Takes effect the next time YouTube opens."
                         checked: Settings.values["youtube.pip"] !== "off"
                         onClicked: Settings.set("youtube.pip", checked ? "off" : "on") }
        }
    }

    Component {
        id: browserPanel
        Panel {
            Heading { text: "Browser" }
            SettingRow {
                label: "Browser engine"
                value: ({auto: "Automatic", chromium: "Chromium", chrome: "Google Chrome"})[Settings.values["browser.engine"] || "auto"]
                detail: "Select to cycle. For Paramount+ and other protected video, try Google Chrome with Widevine."
                chevron: true
                onClicked: {
                    const engines = ["auto", "chromium", "chrome"]
                    Settings.set("browser.engine", engines[(engines.indexOf(Settings.values["browser.engine"] || "auto") + 1) % engines.length])
                }
            }
            SettingRow {
                label: "Find Google Chrome in the Store"; icon: "store"
                onClicked: Nav.go("store", "com.google.Chrome")
            }
            SettingRow {
                label: "Hardware video decoding"; toggle: true
                checked: Settings.values["browser.hardware_decode"] !== "off"
                onClicked: Settings.set("browser.hardware_decode", checked ? "off" : "on")
            }
            SettingRow {
                label: "Paramount+ hardware decoding"; toggle: true
                detail: "Off by default. Protected video plays more reliably with software decoding."
                checked: Settings.values["paramount.hardware_decode"] === "on"
                onClicked: Settings.set("paramount.hardware_decode", checked ? "off" : "on")
            }
            Note { text: "Close the browser and reopen it after changing a setting. Press Menu to control the native pointer with arrows and OK. Press Back to return to page navigation. In pointer mode, Search toggles the toolbar." }
        }
    }

    // ---------------- Power ----------------
    Component {
        id: powerPanel
        Panel {
            Heading { text: "Power" }
            SettingRow { label: "Sleep mode"; icon: "moon"; chevron: true
                         value: Power.sleepMode === "suspend" ? "Real suspend" : "Screen off"
                         detail: Power.sleepMode === "suspend" ? "The device really sleeps. Wake it with the power button."
                                 : "Screen goes black, everything keeps running. Any button wakes it."
                         onClicked: Power.cycleMode() }
            SettingRow { label: "Turn off screen after"; icon: "tv"; chevron: true
                         value: Power.idleMinutes === 0 ? "Never" : (Power.idleMinutes >= 60 ? (Power.idleMinutes / 60) + (Power.idleMinutes === 60 ? " hour" : " hours") : Power.idleMinutes + " minutes")
                         detail: "After nothing has played for this long. Never while a game is on screen."
                         onClicked: Power.cycleIdle() }
            SettingRow { label: "Ask \"Still watching?\" after"; icon: "play"; chevron: true
                         value: Power.stillHours === 0 ? "Never" : Power.stillHours + (Power.stillHours === 1 ? " hour" : " hours")
                         detail: "Of playing with no button pressed. Pauses first, then sleeps if nobody answers in a minute."
                         onClicked: Power.cycleStillHours() }
            SettingRow { label: "Welcome back after waking"; icon: "tv"; toggle: true
                         checked: Power.welcomeBack
                         detail: "Waits for OK before carrying on. Power resends On if the TV missed it."
                         onClicked: Power.setWelcomeBack(!checked) }
            SettingRow { visible: Power.welcomeBack; label: "No OK, back to sleep after"; icon: "moon"; chevron: true
                         value: Power.welcomeSeconds + " seconds"
                         onClicked: Power.cycleWelcomeSeconds() }
            SettingRow { label: "Sleep now"; icon: "power"; onClicked: Power.sleep() }
            SettingRow { visible: Power.restoreSupported; label: "Power on after power loss"; icon: "restart"; toggle: true
                         checked: Power.restoreEnabled
                         detail: "Mac only. Starts by itself when power returns (smart plugs)."
                         onClicked: Power.setRestore(!checked) }
        }
    }

    // ---------------- Jellyfin ----------------
    Component {
        id: jellyfinPanel
        Panel {
            id: jp
            property bool signedIn: !!Jellyfin.account.address
            Component.onCompleted: Jellyfin.refresh()
            Heading { text: "Jellyfin" }
            SettingRow {
                label: jp.signedIn ? (Jellyfin.account.name || "Jellyfin") : "Not signed in"
                detail: jp.signedIn ? (Jellyfin.account.user_name || "") + " · " + Jellyfin.account.address : "Connect a server to see your library on Home"
                icon: "jellyfin"; activeFocusOnTab: false
            }
            Row {
                spacing: 16
                TvButton { visible: jp.signedIn; text: "Open library"; icon: "home"; primary: true; activeFocusOnTab: true
                           onClicked: Shell.navigate("home") }
                TvButton { visible: jp.signedIn; text: "Sign out"; icon: "close"; activeFocusOnTab: true; onClicked: Jellyfin.signOut() }
            }
            Heading { text: jp.signedIn ? "Use a different server" : "Connect a server" }
            TvButton { text: Jellyfin.busy === "finding" ? "Searching…" : "Find servers on my network"; icon: "search"; activeFocusOnTab: true
                       onClicked: Jellyfin.discover() }
            Repeater {
                model: Jellyfin.servers
                SettingRow {
                    label: modelData.name; detail: modelData.address; icon: "tv"
                    onClicked: addr.text = modelData.address
                }
            }
            Note { visible: Jellyfin.busy === "" && Jellyfin.servers.length === 0; text: "Or type the address, like 192.168.1.10:8096" }
            TvField { id: addr; hint: "Server address"; mode: "url"; activeFocusOnTab: true }
            Heading { text: "Quick Connect (no typing)" }
            Note { text: "Choose Quick Connect, then in Jellyfin on your phone or computer open your profile, Quick Connect, and enter the code shown here." }
            Row {
                spacing: 16
                TvButton { text: "Show Quick Connect code"; icon: "qr"; primary: true; activeFocusOnTab: true
                           onClicked: Jellyfin.signInQuickConnect(addr.text) }
                TvButton { visible: Jellyfin.busy === "signing"; text: "Cancel"; icon: "close"; activeFocusOnTab: true; onClicked: Jellyfin.cancel() }
            }
            Text {
                visible: Jellyfin.code !== ""
                text: Jellyfin.code; color: Theme.accent
                font.family: Theme.font; font.pixelSize: 96; font.weight: Font.Bold; font.letterSpacing: 12
            }
            Note { visible: Jellyfin.code !== ""; text: "Waiting for approval…" }
            Heading { text: "User name and password" }
            TvField { id: usr; hint: "User name"; activeFocusOnTab: true }
            TvField { id: pwd; hint: "Password"; mode: "password"; activeFocusOnTab: true }
            TvButton { text: Jellyfin.busy === "signing" && Jellyfin.code === "" ? "Signing in…" : "Sign in"; icon: "check"; activeFocusOnTab: true
                       onClicked: Jellyfin.signInPassword(addr.text, usr.text, pwd.text) }
        }
    }

    // ---------------- Updates ----------------
    Component {
        id: updatesPanel
        Panel {
            Heading { text: "Updates" }
            SettingRow { label: "System"; value: (Updates.status.os && Updates.status.os.current) || "—"
                         detail: Updates.status.error ? Updates.status.error + " · select Check now to retry"
                               : !Updates.status.os ? "Loading update status…"
                               : Updates.status.os.checking ? "Checking…"
                               : Updates.ready ? "Update ready: restart to apply"
                               : Updates.checkFailed ? "Last update check failed" : "No update staged"
                         activeFocusOnTab: true }
            SettingRow { label: "Faction"; visible: !!Updates.status.app
                         value: (Updates.status.app && Updates.status.app.current) || "—"
                         detail: Updates.status.app && Updates.status.app.pending
                                 ? "Update " + Updates.status.app.pending + " downloaded: installs when nothing is open or playing, or once the screen turns off (never closes a game). Select Install now to install it right away"
                                   + (Updates.status.app.waiting_on ? " · waiting: " + Updates.status.app.waiting_on : "")
                                 : "Up to date"
                         activeFocusOnTab: true }
            // One vertical stop, with horizontal navigation inside the row.
            FocusScope {
                activeFocusOnTab: true
                width: actions.width; height: actions.height
                onActiveFocusChanged: if (!activeFocus) checkNow.focus = true
                Row {
                    id: actions
                    spacing: 16
                    TvButton {
                        id: checkNow
                        text: "Check now"; icon: "refresh"; focus: true
                        KeyNavigation.right: installNow.visible ? installNow : restart.visible ? restart : null
                        onClicked: Updates.checkNow()
                    }
                    TvButton {
                        id: installNow
                        visible: !!(Updates.status.app && Updates.status.app.pending)
                        text: "Install now"; icon: "download"; primary: true
                        KeyNavigation.left: checkNow
                        KeyNavigation.right: restart.visible ? restart : null
                        onVisibleChanged: if (!visible && focus) checkNow.focus = true
                        onClicked: Shell.installUpdateNow(false)
                    }
                    TvButton {
                        id: restart
                        visible: Updates.ready
                        text: "Restart to update"; icon: "restart"; primary: true
                        KeyNavigation.left: installNow.visible ? installNow : checkNow
                        onVisibleChanged: if (!visible && focus) checkNow.focus = true
                        onClicked: Updates.rebootToApply()
                    }
                }
            }
            SettingRow { label: "Update apps"; value: Updates.status.apps ? (Updates.status.apps.pending + (Updates.status.flatpak ? Updates.status.flatpak.pending : 0)) + " pending" : ""
                         onClicked: Updates.updateApps() }
            SettingRow { label: "Automatic updates"; toggle: true; checked: Settings.values["updates.auto"] !== false
                         onClicked: Settings.set("updates.auto", !checked) }
            SettingRow { label: "Show “What’s new” after updates"; toggle: true; checked: Settings.values["updates.show_changelog"] !== false
                         onClicked: Settings.set("updates.show_changelog", !checked) }
            SettingRow { label: "Go back to the previous version"; icon: "restart"; detail: "Rolls back the last system update on next restart"
                         danger: true; onClicked: Nav.go("confirmRollback") }
            Heading { text: Changelog.staged.length ? "Coming in the next update" : "" ; visible: Changelog.staged.length > 0 }
            Repeater { model: Changelog.staged; delegate: ChangeEntry { entry: modelData } }
            Heading { text: "What’s new" }
            Repeater { model: Changelog.entries; delegate: ChangeEntry { entry: modelData } }
        }
    }
    component ChangeEntry: FocusScope {
        property var entry
        width: parent ? parent.width : 800
        height: ccol.height + 24
        activeFocusOnTab: true
        Rectangle { anchors.fill: parent; radius: 18; color: parent.activeFocus ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.04) }
        Column {
            id: ccol; x: 24; y: 12; width: parent.width - 48; spacing: 6
            Text { text: entry.version + (entry.date ? "  ·  " + entry.date : ""); color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.Bold }
            Repeater { model: entry.items || []
                Text { width: ccol.width; wrapMode: Text.WordWrap; color: Theme.textDim; font.family: Theme.font; font.pixelSize: 24
                       text: ({new: "✦ New  ", improved: "↑ Improved  ", fixed: "✓ Fixed  "})[modelData.type] + modelData.text } }
        }
    }

    // ---------------- System ----------------
    Component {
        id: systemPanel
        Panel {
            Heading { text: "System" }
            SettingRow { label: "Device name"; value: Settings.values["device_name"] || "F4CTi0N OS"; chevron: true
                         onClicked: nameField.edit() }
            TvField { id: nameField; visible: false; hint: "Device name"; text: Settings.values["device_name"] || ""
                      onAccepted: (t) => Settings.set("device_name", t) }
            SettingRow { label: "Time zone"; icon: "globe"; value: (Clock.info.timezone || "").replace("_", " "); chevron: true
                         detail: Clock.info.ntp === false ? "Automatic time is off" : (Clock.info.synced ? "Time set automatically" : "Waiting for network time")
                         onClicked: Clock.nextZone() }
            SettingRow { label: "Set time automatically"; toggle: true; checked: Clock.info.ntp !== false
                         onClicked: Clock.setNtp(!checked) }
            SettingRow { label: "Switch to Desktop"; icon: "desktop"; detail: "Full desktop. TV mode stops completely until you return."
                         onClicked: Nav.go("confirmDesktop") }
            SettingRow { label: "Desktop environment"; icon: "desktop"; chevron: true
                         detail: "Choose KDE Plasma, GNOME or another desktop for Desktop mode"
                         onClicked: Shell.requestDesktop(true) }
            SettingRow { visible: !Shell.lite; label: "Android"; icon: "android"; chevron: true
                         value: Shell.androidBusy ? "Downloading…" : ({ "tv": "Android TV", "tablet": "Tablet Android" }[Shell.androidFlavor] || "Not set up")
                         detail: "Switch between Android TV and tablet Android. Each keeps its own apps."
                         onClicked: Shell.switchAndroid() }
            SettingRow { label: Shell.safeMode ? "Leave Safe Mode" : "Safe Mode"; icon: "shield"
                         detail: Shell.safeMode ? "Customizations are off" : "Restart with all customizations off (or hold Back + Home for 10 s)"
                         onClicked: Shell.safeMode ? Shell.leaveSafeMode() : Shell.enterSafeMode() }
            SettingRow { label: "Sleep"; icon: "moon"; onClicked: Power.sleep() }
            SettingRow { label: "Restart"; icon: "restart"; onClicked: Shell.power("reboot") }
            SettingRow { label: "Turn off"; icon: "power"; danger: true; onClicked: Shell.power("poweroff") }
            SettingRow { label: "About"; value: Theme.brand + " · shell " + Shell.version + " · " + (Shell.lite ? "lite" : "full"); activeFocusOnTab: true }
        }
    }

    function focusContent() { catList.forceActiveFocus() }
}
