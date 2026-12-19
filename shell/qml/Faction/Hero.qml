import QtQuick
import QtQuick.Shapes

// tvOS-style top shelf: full-bleed art of the focused item, crossfaded.
Item {
    id: h
    property var item: null
    property string kicker: ""

    property var shown: null
    onItemChanged: swap.restart()
    Timer { id: swap; interval: 120; onTriggered: { h.shown = h.item; fadeIn.restart() } }

    function art(it) { return it ? (it.banner || it.image || it.thumb || "") : "" }

    // no artwork: a soft color field of the item's color (keeps the shelf from looking empty)
    Shape {
        id: glow
        property color c: h.shown && h.shown.color ? h.shown.color : Theme.accent
        visible: !art.visible
        width: 1300; height: 1000
        x: parent.width - 1000; y: -260
        opacity: art.opacity * 0.9
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: 650; centerY: 500; centerRadius: 620; focalX: 650; focalY: 500
                GradientStop { position: 0.0; color: Qt.rgba(glow.c.r, glow.c.g, glow.c.b, 0.55) }
                GradientStop { position: 0.5; color: Qt.rgba(glow.c.r, glow.c.g, glow.c.b, 0.16) }
                GradientStop { position: 1.0; color: Qt.rgba(glow.c.r, glow.c.g, glow.c.b, 0.0) }
            }
            PathAngleArc { centerX: 650; centerY: 500; radiusX: 650; radiusY: 500; startAngle: 0; sweepAngle: 360 }
        }
    }
    ArtFrame {
        id: art
        anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
        width: parent.width * 0.68
        radius: 0
        source: h.art(h.shown)
        color: h.shown && h.shown.color ? h.shown.color : "transparent"
        label: ""
        opacity: 0
        NumberAnimation on opacity { id: fadeIn; from: 0.0; to: 1.0; duration: Theme.slow; easing.type: Easing.OutCubic }
        visible: h.art(h.shown) !== ""
    }
    // fades: left (text legibility) + bottom (into rows)
    Rectangle {
        anchors.fill: art
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Theme.bg0 }
            GradientStop { position: 0.35; color: Qt.rgba(0.02, 0.03, 0.06, 0.6) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0) }
        }
        visible: art.visible
    }
    Rectangle {      // fade the art into the rows below (only over the art, so no hard band)
        anchors { left: art.left; right: art.right; bottom: art.bottom }
        visible: art.visible
        height: parent.height * 0.5
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0) }
            GradientStop { position: 1.0; color: Theme.bg0 }
        }
    }

    Column {
        id: info
        x: Theme.margin
        anchors { bottom: parent.bottom; bottomMargin: 70 }
        width: parent.width * 0.5
        spacing: 14
        opacity: art.opacity > 0 || !art.visible ? 1 : 0
        Text {
            text: h.kicker
            visible: text !== ""
            color: Theme.accent; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.Bold
            font.capitalization: Font.AllUppercase; font.letterSpacing: 2
        }
        Text {
            width: parent.width
            text: h.shown ? (h.shown.title || h.shown.name || "") : ""
            color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.hero; font.weight: Font.Bold
            wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
        }
        Text {
            width: parent.width
            text: h.shown ? [h.shown.subtitle, h.shown.duration ? Theme.duration(h.shown.duration) : ""].filter(function (x) { return x }).join("  ·  ") : ""
            visible: text !== ""
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
        }
        Text {
            width: parent.width
            text: h.shown ? (h.shown.overview || h.shown.description || "") : ""
            visible: text !== ""
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
            wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
        }
    }
}
