import QtQuick

// "Looking for remotes and controllers" (auto at boot when nothing is connected, or from Settings).
Overlay {
    id: po
    z: 70
    property string reason: "user"
    readonly property var st: Devices.pairing
    readonly property var cands: st.candidates || []
    readonly property bool hasIr: !!st.ir || Devices.devices.some(function (d) { return d.bus === "ir" })
    closeOnBack: reason === "user"
    dimOpacity: 0.9
    onClosed: if (st.state === "seeking") Devices.stopSeeking()

    Connections {
        target: Devices
        function onOverlayRequested(r) { po.reason = r; po.show(); Qt.callLater(function () { list.forceActiveFocus() }) }
        function onOverlayDismissed() { if (po.reason !== "user" || !Devices.passkey.code) po.hide() }
    }

    // pulsing rings
    Item {
        x: 960 - 180; y: 50; width: 360; height: 360
        Repeater {
            model: 3
            Rectangle {
                anchors.centerIn: parent
                width: 120; height: width; radius: width / 2
                color: "transparent"; border.width: 3; border.color: Theme.accent
                opacity: 0
                SequentialAnimation on width {
                    running: po.open && Theme.ambient; loops: Animation.Infinite
                    PauseAnimation { duration: index * 700 }
                    NumberAnimation { from: 120; to: 360; duration: 2100; easing.type: Easing.OutCubic }
                }
                SequentialAnimation on opacity {
                    running: po.open && Theme.ambient; loops: Animation.Infinite
                    PauseAnimation { duration: index * 700 }
                    NumberAnimation { from: 0.8; to: 0; duration: 2100 }
                }
            }
        }
        Rectangle { anchors.centerIn: parent; width: 130; height: 130; radius: 65; color: Theme.accent
            Icon { anchors.centerIn: parent; name: "bluetooth"; size: 64 } }
    }

    Text {
        y: 420; width: parent.width; horizontalAlignment: Text.AlignHCenter
        text: Devices.passkey.code ? "Type this code on " + (Devices.passkey.name || "the keyboard")
            : po.reason === "boot" ? "Let’s connect a remote or controller" : "Looking for remotes and controllers"
        color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
    }
    // keyboard passkey
    Row {
        visible: !!Devices.passkey.code
        anchors.horizontalCenter: parent.horizontalCenter; y: 630; spacing: 16
        Repeater {
            model: (Devices.passkey.code || "").split("")
            Rectangle { width: 96; height: 120; radius: 20; color: Qt.rgba(1, 1, 1, 0.12); border.color: Theme.glassStroke
                Text { anchors.centerIn: parent; text: modelData; color: Theme.text; font.family: Theme.font; font.pixelSize: 72; font.weight: Font.Bold } }
        }
    }
    Text {
        visible: !!Devices.passkey.code
        y: 770; width: parent.width; horizontalAlignment: Text.AlignHCenter
        text: "then press Enter"; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
    }

    Column {
        visible: !Devices.passkey.code
        y: 530; anchors.horizontalCenter: parent.horizontalCenter
        spacing: 26
        // how to put devices in pairing mode
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 22
            Repeater {
                model: [
                    {t: "Xbox controller", d: "Hold the pair button on top until the Xbox logo flashes"},
                    {t: "PlayStation", d: "Hold Create (Share) + PS until the light bar blinks"},
                    {t: "Apple TV remote", d: "Hold Back (Menu) + Volume Up for 5 s"},
                    {t: "Google TV / onn", d: "Hold Back + Home until the light blinks"}
                ]
                Glass {
                    width: 380; height: 150; radius: 22
                    Column { x: 22; y: 18; width: parent.width - 44; spacing: 6
                        Text { text: modelData.t; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.Bold }
                        Text { text: modelData.d; width: parent.width; wrapMode: Text.WordWrap; color: Theme.textDim; font.family: Theme.font; font.pixelSize: 22 } }
                }
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: (po.hasIr ? "Or press any button on your IR remote. " : "") + "Controllers close by connect automatically."
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
        }
        // found devices
        ListView {
            id: list
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(contentWidth, 1600); height: 100
            orientation: ListView.Horizontal; spacing: 18
            model: po.cands
            focus: true
            keyNavigationEnabled: true
            delegate: TvButton {
                focus: ListView.isCurrentItem
                icon: modelData.kind === "gamepad" ? "gamepad" : modelData.kind === "keyboard" ? "keyboard" : "remote"
                text: modelData.name + (po.st.state === "pairing" && po.st.address === modelData.address ? " · connecting…" : "")
                primary: modelData.rssi >= -60
                onClicked: Devices.pair(modelData.address)
            }
            Keys.onDownPressed: phoneBtn.forceActiveFocus()
        }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; spacing: 18
            TvButton { id: phoneBtn; text: "Use my phone instead"; icon: "phone"; onClicked: Nav.go("qr")
                       KeyNavigation.right: doneBtn; Keys.onUpPressed: list.forceActiveFocus() }
            TvButton { id: doneBtn; text: po.reason === "user" ? "Done" : "Skip"; onClicked: po.hide()
                       Keys.onUpPressed: list.forceActiveFocus() }
        }
    }
    onOpenChanged: if (open) Qt.callLater(function () { (po.cands.length ? list : phoneBtn).forceActiveFocus() })
}
