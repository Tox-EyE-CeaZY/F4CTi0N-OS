import QtQuick

// Picture-in-picture: the YouTube video keeps playing in a corner after Home.
// Play/Pause pauses it. Hold Home (quick menu): the window lifts above the menu's bar and stays in
// view, and the bar's now-playing row (Up) has back / play-pause / next / stop and OK = back to video.
Item {
    id: pip
    readonly property bool shown: Pip.active && !Shell.greeter
    // the quick menu is open: sit just above its bar (liftedBottom = its top), drawn over its dim
    property bool lifted: false
    property real liftedBottom: 330
    property real liftedZ: 61
    property real liftedRight: 64
    width: 512; height: 288
    anchors { right: parent.right; bottom: parent.bottom; rightMargin: lifted ? liftedRight : 64; bottomMargin: lifted ? liftedBottom + 24 : 64 }
    Behavior on anchors.bottomMargin { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
    Behavior on anchors.rightMargin { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
    z: 4
    Binding on z { when: pip.lifted; value: pip.liftedZ }     // just over the quick menu, still under toasts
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
                    text: pip.lifted ? "Press Up for video controls" : "Play/Pause  ·  Hold Home for controls"
                    color: Theme.textDim; font.family: Theme.font; font.pixelSize: 17
                }
            }
        }
        // the window itself is only a picture; the quick menu's row has the controls
        MouseArea { anchors.fill: parent; enabled: pip.shown && !pip.lifted; onClicked: Pip.expand() }
    }
}
