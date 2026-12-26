import QtQuick

// "Opening Steam…" while an app starts. Old hardware takes 10-30 s, and the app can also
// come up behind the shell; without this the press looked like it did nothing.
// Hides when the app takes over (shell loses focus), on Back (which also cancels the launch),
// on any toast but "Opening…" (a failure, or the app saying it went off to do something first,
// like Paramount+ installing Chrome), or after 45 s.
Item {
    id: lo
    anchors.fill: parent
    z: 98
    property string name: ""
    property bool open: false
    visible: opacity > 0.01
    opacity: open ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Theme.fast } }

    function show(n) { name = n; open = true; timeout.restart() }
    function cancel() { if (!open) return; hide(); Shell.cancelLaunch() }
    function hide() { open = false; timeout.stop() }

    // Back (remote, controller B, keyboard) wins over whatever page has focus underneath
    Shortcut {
        sequences: ["Escape", "Back", "Backspace"]
        context: Qt.ApplicationShortcut
        enabled: lo.open
        onActivated: lo.cancel()
    }

    Timer { id: timeout; interval: 45000; onTriggered: lo.hide() }
    Connections {
        target: Shell
        function onLaunching(n) { lo.show(n) }
        // A failure, or news that the app went off to do something first (Paramount+ installing
        // Chrome in the background): nothing is about to appear, so don't keep the screen dimmed.
        function onToast(title, body, icon) { if (icon !== "info") lo.hide() }
    }
    Connections {
        target: Qt.application
        function onStateChanged() { if (Qt.application.state !== Qt.ApplicationActive && lo.open) lo.hide() }
    }

    Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.55) }
    Column {
        anchors.centerIn: parent
        spacing: 28
        Image {     // the app's own picture (an Android app's icon), when it has one
            visible: status === Image.Ready
            anchors.horizontalCenter: parent.horizontalCenter
            width: 160; height: 160
            source: Shell.launchIcon ? (Shell.launchIcon.indexOf("file://") === 0 ? Shell.launchIcon : "file://" + Shell.launchIcon) : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            sourceSize: Qt.size(320, 320)
        }
        Item {
            width: 96; height: 96
            anchors.horizontalCenter: parent.horizontalCenter
            Rectangle {   // spinner ring with a gap
                anchors.fill: parent; radius: width / 2
                color: "transparent"; border.width: 8; border.color: Qt.rgba(1, 1, 1, 0.15)
            }
            Rectangle {
                width: 22; height: 22; radius: 11; color: Theme.accent
                x: parent.width / 2 - width / 2; y: -3
                transformOrigin: Item.Center
            }
            RotationAnimation on rotation {
                from: 0; to: 360; duration: 1100; loops: Animation.Infinite; running: lo.visible
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Opening " + lo.name + "…"
            color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "This can take a little while on this device"
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
        }
    }
}
