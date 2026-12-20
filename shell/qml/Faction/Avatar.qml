import QtQuick
import QtQuick.Effects

Item {
    id: a
    property string avatar: "fox"
    property color accent: Theme.accent
    property int size: 64
    property bool ring: false
    readonly property bool picture: Theme.isPicture(a.avatar)
    width: size; height: size
    Rectangle {
        anchors.centerIn: parent
        width: a.size + 10; height: width; radius: width / 2
        color: "transparent"
        border.width: 4
        border.color: a.accent
        visible: a.ring
    }
    // Pictures (downloaded images) are cropped to a circle like the built-in avatars.
    Item {
        anchors.fill: parent
        layer.enabled: a.picture
        layer.smooth: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: circle; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        Image {
            anchors.fill: parent
            source: Theme.avatar(a.avatar)
            sourceSize: Qt.size(a.size * 2, a.size * 2)
            fillMode: Image.PreserveAspectCrop
            asynchronous: a.picture
            smooth: true
        }
    }
    Item {
        id: circle
        anchors.fill: parent
        visible: false
        layer.enabled: true
        layer.smooth: true
        Rectangle { anchors.fill: parent; radius: width / 2; color: "black" }
    }
}
