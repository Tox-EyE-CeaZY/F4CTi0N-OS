import QtQuick
import QtQuick.Effects

Item {
    id: a
    property string avatar: "fox"
    property color accent: Theme.accent
    property int size: 64
    property bool ring: false
    width: size; height: size
    Rectangle {
        anchors.centerIn: parent
        width: a.size + 10; height: width; radius: width / 2
        color: "transparent"
        border.width: 4
        border.color: a.accent
        visible: a.ring
    }
    Image {
        anchors.fill: parent
        source: Theme.avatar(a.avatar)
        sourceSize: Qt.size(a.size * 2, a.size * 2)
        smooth: true
    }
}
