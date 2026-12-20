import QtQuick
import QtQuick.Effects

// Focusable pill button. Select/Enter/click -> clicked().
FocusScope {
    id: b
    property string text: ""
    property string icon: ""
    property bool primary: false
    property bool danger: false
    property bool compact: false
    property real progress: -1            // hold-to-confirm fill (0..1), -1 = hidden
    signal clicked()
    implicitWidth: Math.max(compact ? 72 : 180, row.implicitWidth + (compact ? 36 : 64))
    implicitHeight: compact ? 72 : 80
    activeFocusOnTab: true
    readonly property bool focused: activeFocus

    // Press feedback: a quick dip so every Select visibly lands, even when the action is slow.
    property real pressK: 1
    function press() { pressAnim.restart(); b.clicked() }
    SequentialAnimation {
        id: pressAnim
        NumberAnimation { target: b; property: "pressK"; to: 0.92; duration: 70; easing.type: Easing.OutQuad }
        NumberAnimation { target: b; property: "pressK"; to: 1; duration: 160; easing.type: Easing.OutBack }
    }
    scale: (focused ? 1.06 : 1) * pressK
    Behavior on scale { enabled: !pressAnim.running; NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    Rectangle {
        id: bgr
        anchors.fill: parent
        radius: height / 2
        color: b.focused ? "white" : (b.primary ? Qt.rgba(1, 1, 1, 0.20) : Qt.rgba(1, 1, 1, 0.09))
        border.width: b.focused ? 0 : 1.5
        border.color: b.danger ? Qt.rgba(0.96, 0.25, 0.37, 0.7) : Qt.rgba(1, 1, 1, 0.18)
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Rectangle {
            visible: b.progress >= 0
            anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            width: parent.width * Math.max(0, b.progress)
            radius: parent.radius
            color: b.danger ? Theme.bad : Theme.accent
            opacity: 0.85
        }
    }
    // PlayStation-style glow ring
    Rectangle {
        anchors.fill: parent; anchors.margins: -6
        radius: height / 2
        color: "transparent"
        border.width: 3
        border.color: b.danger ? Theme.bad : Theme.accent
        opacity: b.focused ? 0.9 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 14
        Image {
            visible: b.icon !== ""
            source: b.icon ? Theme.icon(b.icon) : ""
            width: 34; height: 34; sourceSize: Qt.size(68, 68)
            anchors.verticalCenter: parent.verticalCenter
            layer.enabled: b.focused
            layer.effect: MultiEffect { brightness: -1.0 }
        }
        Text {
            visible: b.text !== ""
            text: b.text
            color: b.focused ? "#0b0f1d" : (b.danger ? "#ffb3c0" : Theme.text)
            font.family: Theme.font; font.pixelSize: b.compact ? Theme.small : Theme.body; font.weight: Font.DemiBold
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    Keys.onPressed: (e) => { if (Theme.isSelect(e.key) || e.key === Qt.Key_Space) { if (!e.isAutoRepeat) b.press(); e.accepted = true } }
    MouseArea { anchors.fill: parent; onClicked: { b.forceActiveFocus(); b.press() } }
}
