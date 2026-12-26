import QtQuick

// Control center (PlayStation touch): long-press Home.
Overlay {
    id: qm
    z: 60
    // same weight of dim as the Input menu, plus a scrim that darkens toward the bar, so the
    // labels read on any background (bright games and videos included)
    dimOpacity: Theme.lite ? 0.85 : 0.6
    // what's playing: the picture-in-picture video (it sits lifted above the bar, see PipWindow), else
    // Faction's own player. Its controls live in the row at the top of the bar (Up from the buttons).
    readonly property bool pipOn: Pip.active && !overApp
    readonly property bool mediaOn: pipOn || Player.active
    readonly property real barTop: bar.height + 60          // PipWindow sits above this while we're open
    readonly property real barSide: (width - bar.width) / 2  // ...lined up with the bar's right edge
    property var actions: baseActions
    readonly property int tileW: 150
    property var baseActions: [
        {id: "recents", label: "Open apps", icon: "apps"},
        {id: "notifs", label: Notifs.unread > 0 ? "Notifications (" + Notifs.unread + ")" : "Notifications", icon: "bell"},
        {id: "mouse", label: Devices.mouseMode ? "Mouse off" : "Mouse mode", icon: "mouse"},
        {id: "switch", label: "Switch profile", icon: "user"},
        {id: "pair", label: "Controllers", icon: "gamepad"},
        {id: "qr", label: "Phone remote", icon: "phone"},
        {id: "wifi", label: "Wi-Fi", icon: "wifi"},
        {id: "mode", label: "Switch mode", icon: "tv"},
        {id: "desktop", label: "Desktop", icon: "desktop"},
        {id: "sleep", label: "Sleep", icon: "moon"},
        {id: "restart", label: "Restart", icon: "restart"},
        {id: "off", label: "Turn off", icon: "power"}
    ]
    // drawn over a running app (AppOverlayWindow): entries that open a Faction page bring Faction forward first
    property bool overApp: false
    onOpenChanged: if (open) Qt.callLater(function () { lv.currentIndex = 0; lv.forceActiveFocus() })
    function run(id) {
        hide()
        if (overApp && ["notifs", "pair", "qr", "wifi", "desktop"].indexOf(id) >= 0) Shell.raiseShell()
        switch (id) {
        case "recents": Shell.openRecents(); break
        case "notifs": Nav.go("notifications"); break
        case "mouse": Devices.toggleMouseMode(); break
        case "switch": Profiles.switchTo(""); break
        case "pair": Devices.startSeeking("user"); Nav.go("pairing"); break
        case "qr": Nav.go("qr"); break
        case "wifi": Nav.go("settings", "network"); break
        case "mode": Modes.open(); break
        case "desktop": Nav.go("confirmDesktop"); break
        case "sleep": Power.sleep(); break
        case "restart": Shell.power("reboot"); break
        case "off": Shell.power("poweroff"); break
        }
    }
    // now-playing row
    function openPlaying() {
        hide()
        if (pipOn) { Pip.expand(); return }
        if (overApp) Shell.raiseShell()
        Nav.go("nowPlaying")
    }
    function mediaPrev() { if (pipOn) Pip.prev(); else Player.prev() }
    function mediaToggle() { if (pipOn) Pip.toggle(); else Player.toggle() }
    function mediaNext() { if (pipOn) Pip.next(); else Player.next() }
    function mediaStop() {
        if (pipOn) Pip.close(); else Player.stop()
        Qt.callLater(function () { lv.forceActiveFocus() })
    }
    Rectangle {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 560
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0.01, 0.02, 0.05, 0) }
            GradientStop { position: 0.55; color: Qt.rgba(0.01, 0.02, 0.05, 0.45) }
            GradientStop { position: 1; color: Qt.rgba(0.01, 0.02, 0.05, 0.8) }
        }
    }
    Glass {
        id: bar
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: qm.open ? 60 : -height }
        Behavior on anchors.bottomMargin { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        // never wider than the screen: with more buttons than fit, the row scrolls under the edge fades
        width: Math.min(qm.actions.length * (qm.tileW + 12) - 12 + 16 + 60, qm.width - 64)
        height: 270; radius: 40
        // dense enough that Home's tiles and text don't read through it
        fill: Qt.rgba(0.05, 0.07, 0.13, 0.97)
        Row {
            x: 34; y: 26; spacing: 18
            Avatar { size: 56; avatar: Profiles.me.avatar || "fox"; accent: Profiles.me.accent || Theme.accent }
            Text { text: Profiles.me.name || ""; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
            Text { text: Net.state.connected ? "· " + Net.state.connected.ssid : "· Offline"; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small; anchors.verticalCenter: parent.verticalCenter }
        }
        // what's playing (the picture-in-picture video, music in Faction, our video): OK on the title
        // goes back to it, the buttons control it from anywhere, even over another app
        Row {
            id: mini
            visible: qm.mediaOn
            anchors { right: parent.right; rightMargin: 34; top: parent.top; topMargin: 20 }
            spacing: 14
            readonly property bool hasQueue: qm.pipOn || Player.kind !== "video"
            EqBars { playing: qm.pipOn ? Pip.playing : Player.playing; barHeight: 22; anchors.verticalCenter: parent.verticalCenter }
            FocusScope {
                id: nowTitle
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(titleText.implicitWidth, 520) + 40; height: 56
                KeyNavigation.right: mini.hasQueue ? miniPrev : miniPlay
                transform: Press { id: tpr; target: nowTitle }
                Rectangle {
                    anchors.fill: parent; radius: height / 2
                    color: nowTitle.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.08)
                    Behavior on color { ColorAnimation { duration: Theme.fast } }
                }
                Text {
                    id: titleText
                    anchors.centerIn: parent
                    width: Math.min(implicitWidth, 520); elide: Text.ElideRight
                    text: qm.pipOn ? Pip.title.replace(/ - YouTube$/, "")
                                   : Player.title + (Player.artist && Player.kind === "audio" ? "  ·  " + Player.artist : "")
                    color: nowTitle.activeFocus ? "#0b0f1d" : Theme.text
                    font.family: Theme.font; font.pixelSize: 24; font.weight: Font.DemiBold
                }
                Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; tpr.tap(); qm.openPlaying() } }
                MouseArea { anchors.fill: parent; onClicked: { tpr.tap(); qm.openPlaying() } }
            }
            MediaButton { id: miniPrev; size: 60; icon: "prev"; visible: mini.hasQueue
                          KeyNavigation.left: nowTitle; KeyNavigation.right: miniPlay
                          onClicked: qm.mediaPrev() }
            MediaButton { id: miniPlay; size: 60; icon: (qm.pipOn ? Pip.playing : Player.playing) ? "pause" : "play"
                          KeyNavigation.left: mini.hasQueue ? miniPrev : nowTitle; KeyNavigation.right: mini.hasQueue ? miniNext : miniStop
                          onClicked: qm.mediaToggle() }
            MediaButton { id: miniNext; size: 60; icon: "next"; visible: mini.hasQueue
                          KeyNavigation.left: miniPlay; KeyNavigation.right: miniStop
                          onClicked: qm.mediaNext() }
            MediaButton { id: miniStop; size: 60; icon: "stop"
                          KeyNavigation.left: mini.hasQueue ? miniNext : miniPlay
                          onClicked: qm.mediaStop() }
            Keys.onDownPressed: lv.forceActiveFocus()
        }
        ListView {
            id: lv
            x: 30; y: 106; height: 152; width: bar.width - 60
            leftMargin: 8; rightMargin: 8
            clip: true
            orientation: ListView.Horizontal; spacing: 12; interactive: false
            model: qm.actions; keyNavigationEnabled: true; focus: true
            // keep the focused button clear of the edges when the row scrolls
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 160; preferredHighlightEnd: width - 160
            highlightMoveDuration: Theme.normal
            Keys.onUpPressed: if (mini.visible) miniPlay.forceActiveFocus()
            delegate: FocusScope {
                id: qtile
                width: qm.tileW; height: 152
                focus: ListView.isCurrentItem
                transform: Press { id: pr; target: qtile }
                Rectangle { anchors.centerIn: parent; width: parent.width; height: 140; radius: 28; color: parent.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.08)
                    scale: parent.activeFocus ? 1.06 : 1; Behavior on scale { NumberAnimation { duration: Theme.fast } } }
                Column { anchors.centerIn: parent; spacing: 10
                    Icon { name: modelData.icon; size: 46; anchors.horizontalCenter: parent.horizontalCenter
                           dark: qtile.activeFocus }
                    Text { text: modelData.label; anchors.horizontalCenter: parent.horizontalCenter
                           width: qtile.width - 12; horizontalAlignment: Text.AlignHCenter
                           fontSizeMode: Text.HorizontalFit; minimumPixelSize: 17; elide: Text.ElideRight
                           color: qtile.activeFocus ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.DemiBold } }
                Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); qm.run(modelData.id); e.accepted = true } }
                MouseArea { anchors.fill: parent; onClicked: { pr.tap(); qm.run(modelData.id) } }
            }
        }
        // more buttons past an edge: fade them out there
        Rectangle {
            visible: !lv.atXBeginning
            anchors { left: lv.left; top: lv.top; bottom: lv.bottom }
            width: 64
            gradient: Gradient { orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Qt.rgba(0.05, 0.07, 0.13, 0.95) }
                GradientStop { position: 1; color: Qt.rgba(0.05, 0.07, 0.13, 0) } }
        }
        Rectangle {
            visible: !lv.atXEnd
            anchors { right: lv.right; top: lv.top; bottom: lv.bottom }
            width: 64
            gradient: Gradient { orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Qt.rgba(0.05, 0.07, 0.13, 0) }
                GradientStop { position: 1; color: Qt.rgba(0.05, 0.07, 0.13, 0.95) } }
        }
    }
}
