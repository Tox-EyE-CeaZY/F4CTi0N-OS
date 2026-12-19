import QtQuick
import QtQuick.Effects

// Rounded artwork: image if available, otherwise a generated gradient tile.
Item {
    id: f
    property string source: ""
    property color color: "#5b8cff"
    property string label: ""
    property string glyph: ""          // icon name for placeholder
    property real radius: Theme.radius
    property bool fillMode: true
    readonly property bool hasImage: img.status === Image.Ready

    function url(s) {
        if (!s) return ""
        if (s.indexOf("://") > 0 || s.indexOf("data:") === 0 || s.indexOf("qrc:") === 0) return s
        return "file://" + s
    }

    Item {
        id: content
        anchors.fill: parent
        layer.enabled: true
        layer.smooth: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: mask; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Vertical
                GradientStop { position: 0; color: Qt.lighter(f.color, 1.25) }
                GradientStop { position: 1; color: Qt.darker(f.color, 1.9) }
            }
        }
        // soft diagonal highlight on placeholders
        Rectangle {
            visible: !f.hasImage
            width: parent.width * 1.4; height: parent.height * 0.5
            x: -parent.width * 0.2; y: -parent.height * 0.1
            rotation: -12
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.16) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
            }
        }
        Column {
            anchors.centerIn: parent
            spacing: 10
            visible: !f.hasImage
            Icon { name: f.glyph; size: Math.min(f.width, f.height) * 0.28; anchors.horizontalCenter: parent.horizontalCenter; visible: f.glyph !== "" }
            Text {
                visible: f.label !== "" && f.glyph === ""
                text: f.label
                width: f.width - 40
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                color: "white"; font.family: Theme.font; font.pixelSize: Math.max(26, Math.min(44, f.height * 0.16)); font.weight: Font.Bold
            }
        }
        Image {
            id: img
            anchors.fill: parent
            source: f.url(f.source)
            fillMode: f.fillMode ? Image.PreserveAspectCrop : Image.PreserveAspectFit
            asynchronous: true
            sourceSize.width: Math.max(1, f.width * 1.25)
            opacity: status === Image.Ready ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        }
    }
    Item {
        id: mask
        anchors.fill: parent
        visible: false
        layer.enabled: true
        layer.smooth: true
        Rectangle { anchors.fill: parent; radius: f.radius; color: "black" }
    }
}
