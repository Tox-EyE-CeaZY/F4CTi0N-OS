import QtQuick

// Control center (PlayStation touch): long-press Home.
Overlay {
    id: qm
    z: 60
    // same weight of dim as the Input menu, plus a scrim that darkens toward the bar, so the
    // labels read on any background (bright games and videos included)
    dimOpacity: Theme.lite ? 0.85 : 0.6
    property var actions: [
        {id: "recents", label: "Open apps", icon: "apps"},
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
        if (overApp && ["pair", "qr", "wifi", "desktop"].indexOf(id) >= 0) Shell.raiseShell()
        switch (id) {
        case "recents": Shell.openRecents(); break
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
        width: lv.contentWidth + 60; height: 260; radius: 40
        Row {
            x: 34; y: 26; spacing: 18
            Avatar { size: 56; avatar: Profiles.me.avatar || "fox"; accent: Profiles.me.accent || Theme.accent }
            Text { text: Profiles.me.name || ""; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
            Text { text: Net.state.connected ? "· " + Net.state.connected.ssid : "· Offline"; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small; anchors.verticalCenter: parent.verticalCenter }
        }
        ListView {
            id: lv
            x: 30; y: 100; height: 140; width: contentWidth
            orientation: ListView.Horizontal; spacing: 14; interactive: false
            model: qm.actions; keyNavigationEnabled: true; focus: true
            delegate: FocusScope {
                id: qtile
                width: 160; height: 140
                focus: ListView.isCurrentItem
                transform: Press { id: pr; target: qtile }
                Rectangle { anchors.fill: parent; radius: 28; color: parent.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.08)
                    scale: parent.activeFocus ? 1.06 : 1; Behavior on scale { NumberAnimation { duration: Theme.fast } } }
                Column { anchors.centerIn: parent; spacing: 10
                    Icon { name: modelData.icon; size: 46; anchors.horizontalCenter: parent.horizontalCenter
                           dark: parent.parent.activeFocus }
                    Text { text: modelData.label; anchors.horizontalCenter: parent.horizontalCenter
                           color: parent.parent.activeFocus ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.DemiBold } }
                Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); qm.run(modelData.id); e.accepted = true } }
                MouseArea { anchors.fill: parent; onClicked: { pr.tap(); qm.run(modelData.id) } }
            }
        }
    }
}
