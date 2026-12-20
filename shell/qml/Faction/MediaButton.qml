import QtQuick

// Round icon button for player controls. Select/Enter/click -> clicked().
FocusScope {
    id: b
    property string icon: "play"
    property int size: 88
    property bool big: false
    property bool lit: false              // toggle on (shuffle / repeat)
    signal clicked()
    width: size; height: size
    activeFocusOnTab: true
    transform: Press { id: pr; target: b }
    scale: activeFocus ? 1.1 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
    Rectangle {
        anchors.fill: parent; radius: width / 2
        color: b.activeFocus ? "white" : (b.big ? Qt.rgba(1, 1, 1, 0.18) : (b.lit ? Qt.rgba(1, 1, 1, 0.14) : "transparent"))
        border.width: b.activeFocus || b.big ? 0 : 1.5
        border.color: b.lit ? Theme.accent : Qt.rgba(1, 1, 1, 0.16)
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    Rectangle {
        anchors.fill: parent; anchors.margins: -6; radius: width / 2
        color: "transparent"; border.width: 3; border.color: Theme.accent
        opacity: b.activeFocus ? 0.9 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
    }
    Icon { anchors.centerIn: parent; name: b.icon; size: Math.round(b.size * (b.big ? 0.46 : 0.44)); dark: b.activeFocus }
    Rectangle {   // "on" dot under shuffle / repeat
        visible: b.lit; width: 8; height: 8; radius: 4; color: b.activeFocus ? "#0b0f1d" : Theme.accent
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 8 }
    }
    Keys.onPressed: (e) => { if (Theme.isSelect(e.key) || e.key === Qt.Key_Space) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); b.clicked() } }
    MouseArea { anchors.fill: parent; onClicked: { b.forceActiveFocus(); pr.tap(); b.clicked() } }
}
