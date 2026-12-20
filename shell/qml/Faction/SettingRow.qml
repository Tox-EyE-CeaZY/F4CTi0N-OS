import QtQuick

// One settings line: label (+ detail), optional value or toggle. Select -> clicked().
FocusScope {
    id: row
    property string label: ""
    property string detail: ""
    property string value: ""
    property string icon: ""
    property bool toggle: false
    property bool checked: false
    property bool chevron: false
    property bool danger: false
    signal clicked()
    width: parent ? parent.width : 900
    height: detail ? 108 : 86
    activeFocusOnTab: true
    property real pressK: 1
    function press() { pressAnim.restart(); row.clicked() }
    SequentialAnimation {
        id: pressAnim
        NumberAnimation { target: row; property: "pressK"; to: 0.97; duration: 70; easing.type: Easing.OutQuad }
        NumberAnimation { target: row; property: "pressK"; to: 1; duration: 160; easing.type: Easing.OutBack }
    }
    scale: pressK
    Rectangle {
        anchors.fill: parent; radius: 22
        color: row.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.06)
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    Row {
        x: 26; anchors.verticalCenter: parent.verticalCenter; spacing: 18
        Icon { visible: row.icon !== ""; name: row.icon; size: 36; anchors.verticalCenter: parent.verticalCenter
               dark: row.activeFocus }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            Text { text: row.label; color: row.activeFocus ? "#0b0f1d" : (row.danger ? "#ffb3c0" : Theme.text)
                   font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.Medium }
            Text { visible: row.detail !== ""; text: row.detail; color: row.activeFocus ? "#3b4252" : Theme.textFaint
                   font.family: Theme.font; font.pixelSize: 22; width: row.width - 360; elide: Text.ElideRight }
        }
    }
    Text {
        visible: !row.toggle && row.value !== ""
        anchors { right: parent.right; rightMargin: row.chevron ? 64 : 28; verticalCenter: parent.verticalCenter }
        text: row.value; color: row.activeFocus ? "#3b4252" : Theme.textDim
        font.family: Theme.font; font.pixelSize: Theme.small
        width: Math.min(implicitWidth, 360); elide: Text.ElideRight; horizontalAlignment: Text.AlignRight
    }
    Text {
        visible: row.chevron
        anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
        text: "›"; color: row.activeFocus ? "#0b0f1d" : Theme.textDim; font.pixelSize: 44
    }
    Rectangle {   // switch
        visible: row.toggle
        anchors { right: parent.right; rightMargin: 26; verticalCenter: parent.verticalCenter }
        width: 84; height: 46; radius: 23
        color: row.checked ? Theme.good : (row.activeFocus ? "#c9ced9" : Qt.rgba(1, 1, 1, 0.2))
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Rectangle {
            width: 38; height: 38; radius: 19; color: "white"; y: 4
            x: row.checked ? parent.width - width - 4 : 4
            Behavior on x { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
        }
    }
    Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { if (!e.isAutoRepeat) row.press(); e.accepted = true } }
    MouseArea { anchors.fill: parent; onClicked: { row.forceActiveFocus(); row.press() } }
}
