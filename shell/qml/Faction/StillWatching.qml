import QtQuick

// Long playback with no button pressed: the video is already paused (so autoplay can't fill YouTube
// history) and this asks. Input is routed by the shell (InputWatcher / Input actions), not by focus:
// OK or Play plays on, Power sleeps now, nothing else gets through. No answer -> sleep (Power.stillLeft).
Item {
    id: sw
    anchors.fill: parent
    z: 990
    visible: opacity > 0.01
    opacity: Power.askingStillWatching ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }

    Rectangle { anchors.fill: parent; anchors.margins: -1200; color: "#060810" }
    MouseArea { anchors.fill: parent; anchors.margins: -1200; hoverEnabled: true; onClicked: Power.confirmWatching() }

    Column {
        anchors.centerIn: parent
        spacing: 30
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Still watching?"
            color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1 + 16; font.weight: Font.Bold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(implicitWidth, 1100); elide: Text.ElideRight; horizontalAlignment: Text.AlignHCenter
            visible: text !== ""
            text: Player.title ? "Paused: " + Player.title : ""
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
        }
        // Drawn as a focused button without taking focus, so whatever had focus keeps it after OK.
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: label.implicitWidth + 120; height: 84; radius: height / 2
            color: "white"
            Rectangle {
                anchors.fill: parent; anchors.margins: -6; radius: height / 2
                color: "transparent"; border.width: 3; border.color: Theme.accent; opacity: 0.9
            }
            Text {
                id: label
                anchors.centerIn: parent
                text: "Keep watching"
                color: "#0b0f1d"; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Going to sleep in " + Power.stillLeft + " s. Press Power to sleep now."
            color: Theme.textDim; opacity: 0.7; font.family: Theme.font; font.pixelSize: Theme.small - 2
        }
    }
}
