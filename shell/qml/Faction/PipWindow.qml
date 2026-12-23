import QtQuick

// Picture-in-picture: the YouTube video keeps playing in a corner after Home.
// Play/Pause pauses it; hold Home (quick menu) for "Back to video" and "Close video".
Item {
    id: pip
    readonly property bool shown: Pip.active && !Shell.greeter
    width: 512; height: 288
    anchors { right: parent.right; bottom: parent.bottom; rightMargin: 64; bottomMargin: 64 }
    z: 4
    visible: opacity > 0
    opacity: shown ? 1 : 0
    scale: shown ? 1 : 0.9
    Behavior on opacity { NumberAnimation { duration: Theme.normal } }
    Behavior on scale { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }

    Rectangle {      // soft shadow
        anchors.fill: frame; anchors.margins: -10; radius: frame.radius + 10
        color: Qt.rgba(0, 0, 0, 0.45)
    }
    Rectangle {
        id: frame
        anchors.fill: parent
        radius: Theme.radiusSmall
        color: "black"
        clip: true
        border.color: Theme.glassStroke; border.width: 2

        Image {
            id: picture
            anchors.fill: parent; anchors.margins: 2
            fillMode: Image.PreserveAspectFit
            cache: false
            smooth: true
            // a new URL per frame makes the provider hand over the latest picture
            source: Pip.active && Pip.frame > 0 ? "image://pip/" + Pip.frame : ""
        }
        Rectangle {      // paused: dim + icon
            anchors.fill: parent
            color: Qt.rgba(0, 0, 0, 0.35)
            visible: Pip.active && !Pip.playing
            Icon { anchors.centerIn: parent; name: "pause"; size: 72 }
        }
        Rectangle {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 92
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0) }
                GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.8) }
            }
            Column {
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 16 }
                spacing: 2
                Text {
                    width: parent.width; elide: Text.ElideRight
                    text: Pip.title.replace(/ - YouTube$/, "")
                    color: Theme.text; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width; elide: Text.ElideRight
                    text: "Play/Pause  ·  Hold Home: back to video or close"
                    color: Theme.textDim; font.family: Theme.font; font.pixelSize: 17
                }
            }
        }
        MouseArea { anchors.fill: parent; enabled: pip.shown; onClicked: Pip.expand() }
    }
}
