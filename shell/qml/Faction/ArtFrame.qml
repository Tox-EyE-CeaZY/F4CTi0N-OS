import QtQuick
import QtQuick.Effects

// Rounded artwork: image if available, otherwise a generated gradient tile.
Item {
    id: f
    property string source: ""
    property color color: "#5b8cff"
    // Icon tiles take the color of the icon's own edge (Plex black, Pluto TV yellow).
    readonly property string edgeColor: (iconSource && typeof TileColor !== "undefined" && TileColor !== null)
                                        ? TileColor.edge(source) : ""
    readonly property color fillColor: edgeColor !== "" ? edgeColor : color
    // Light tiles (white YouTube, yellow Pluto TV) need dark names and glyphs.
    readonly property bool light: (0.299 * fillColor.r + 0.587 * fillColor.g + 0.114 * fillColor.b) > 0.6
    property string label: ""
    property string glyph: ""          // icon name for placeholder
    property real radius: Theme.radius
    property bool iconSource: false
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
        // Software rendering has no shader mask. Keep placeholders visible there.
        readonly property bool masked: GraphicsInfo.api !== GraphicsInfo.Software
        clip: !masked
        layer.enabled: masked
        layer.smooth: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: mask; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Vertical
                GradientStop { position: 0; color: Qt.lighter(f.fillColor, f.edgeColor !== "" ? 1.0 : 1.25) }
                GradientStop { position: 1; color: Qt.darker(f.fillColor, f.edgeColor !== "" ? 1.12 : 1.9) }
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
        // Icon-only placeholder (built-in apps like YouTube). Sized like a real app icon and
        // set a little above center so the name the Card draws under it has room.
        Icon {
            visible: !f.hasImage && f.glyph !== ""
            name: f.glyph
            dark: f.light && f.glyph !== "youtube"     // the YouTube logo keeps its own red and white
            size: Math.round(Math.min(f.width, f.height) * 0.5)
            x: (f.width - width) / 2
            y: Math.round(f.height * 0.42 - height / 2)
        }
        Column {
            anchors.centerIn: parent
            spacing: 10
            visible: !f.hasImage && f.glyph === ""
            Text {
                visible: f.label !== ""
                text: f.label
                width: f.width - 40
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                color: f.light ? "#111111" : "white"; font.family: Theme.font; font.pixelSize: Math.max(26, Math.min(44, f.height * 0.16)); font.weight: Font.Bold
            }
        }
        // A square picture (an app icon, e.g. Steam or Lutris) cropped to fill a poster or
        // banner looks blown up and blocky. Show it as a centered icon on the tile instead.
        readonly property real imgAspect: img.implicitHeight > 0 ? img.implicitWidth / img.implicitHeight : 0
        readonly property bool squareArt: imgAspect > 0.8 && imgAspect < 1.25
        readonly property bool iconLike: img.status === Image.Ready && (f.iconSource || squareArt)
                                         && Math.abs(f.width / Math.max(1, f.height) - 1) > 0.25
        Text {
            visible: content.iconLike && f.label !== ""
            anchors { horizontalCenter: parent.horizontalCenter; top: img.bottom; topMargin: 18 }
            width: f.width - 40
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
            text: f.label
            color: f.light ? "#111111" : "white"; font.family: Theme.font; font.pixelSize: Math.max(24, Math.min(36, f.height * 0.09)); font.weight: Font.Bold
        }
        Image {
            id: img
            readonly property real iconSize: Math.min(f.width, f.height) * 0.5
            readonly property real iconWidth: Math.min(f.width * 0.85, iconSize * Math.max(1, content.imgAspect))
            x: content.iconLike ? (f.width - iconWidth) / 2 : 0
            y: content.iconLike ? f.height * 0.42 - iconSize / 2 : 0
            width: content.iconLike ? iconWidth : f.width
            height: content.iconLike ? iconSize : f.height
            source: f.url(f.source)
            fillMode: content.iconLike ? Image.PreserveAspectFit
                                       : (f.fillMode ? Image.PreserveAspectCrop : Image.PreserveAspectFit)
            asynchronous: true
            sourceSize.width: Math.max(1, Math.max(f.width, f.height) * 1.25)
            opacity: status === Image.Ready ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        }
    }
    Item {
        id: mask
        anchors.fill: parent
        visible: false
        layer.enabled: content.masked
        layer.smooth: true
        Rectangle { anchors.fill: parent; radius: f.radius; color: "black" }
    }
}
