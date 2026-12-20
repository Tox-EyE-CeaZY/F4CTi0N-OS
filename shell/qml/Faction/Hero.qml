import QtQuick
import QtQuick.Effects
import QtQuick.Shapes

// Full-bleed backdrop of the focused item, crossfaded, behind the whole Home page.
// The banner is never cropped sideways: it spans the full width at its own aspect ratio
// (a 3840x1240 Steam hero ends right where the rows start). Whatever it leaves uncovered
// is filled by a blurred, cropped copy of the same picture (skipped on the lite tier).
Item {
    id: h
    property var item: null
    property string kicker: ""
    property real shelfY: 640          // where the rows start; title block sits just above it

    property var shown: null
    onItemChanged: swap.restart()
    Timer { id: swap; interval: 120; onTriggered: { h.shown = h.item; fadeIn.restart() } }

    function artOf(it) { return it ? (it.banner || it.image || it.thumb || "") : "" }
    function url(s) {
        if (!s) return ""
        if (s.indexOf("://") > 0 || s.indexOf("data:") === 0 || s.indexOf("qrc:") === 0) return s
        return "file://" + s
    }
    readonly property string source: url(artOf(shown))
    readonly property bool hasArt: sharp.status === Image.Ready

    // no artwork: a soft color field of the item's color (keeps the backdrop from looking empty)
    Shape {
        id: glow
        property color c: h.shown && h.shown.color ? h.shown.color : Theme.accent
        visible: !h.hasArt
        width: 1300; height: 1000
        x: parent.width - 1000; y: -260
        opacity: 0.9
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

    Item {
        id: artLayer
        anchors.fill: parent
        visible: h.hasArt
        opacity: 0
        NumberAnimation on opacity { id: fadeIn; from: 0.0; to: 1.0; duration: Theme.slow; easing.type: Easing.OutCubic }

        // blurred fill: same picture, cropped to the screen, decoded small (cheap to blur)
        Image {
            id: fill
            anchors.fill: parent
            visible: !Theme.lite && sharp.height < h.height - 1
            source: visible ? h.source : ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            sourceSize.width: 480
            opacity: 0.5
            layer.enabled: visible
            layer.effect: MultiEffect { blurEnabled: true; blur: 1.0; blurMax: 48; brightness: -0.15 }
        }

        // the banner itself, uncropped: full width at its own aspect ratio (a portrait cover
        // falls back to full height at the right edge)
        Item {
            id: sharpBox
            readonly property real aspect: sharp.implicitHeight > 0 ? sharp.implicitWidth / sharp.implicitHeight : 16 / 9
            anchors { top: parent.top; right: parent.right }
            height: Math.min(h.height, h.width / aspect)
            width: height * aspect
            layer.enabled: true
            layer.effect: MultiEffect { maskEnabled: true; maskSource: sharpMask; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
            Image {
                id: sharp
                anchors.fill: parent
                source: h.source
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                sourceSize.width: h.width
            }
        }
        // soft edges so the banner melts into the blurred fill instead of ending on a hard line
        Item {
            id: sharpMask
            width: sharpBox.width; height: sharpBox.height
            visible: false
            layer.enabled: true
            Rectangle {
                anchors.fill: parent
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "black" }
                    GradientStop { position: 0.72; color: "black" }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }
        }
    }

    // legibility: darken the left (title text) and everything below the shelf line (rows)
    Rectangle {
        anchors.fill: parent
        visible: h.hasArt
        opacity: artLayer.opacity
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(0.02, 0.03, 0.06, 0.85) }
            GradientStop { position: 0.45; color: Qt.rgba(0.02, 0.03, 0.06, 0.35) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0) }
        }
    }
    Rectangle {
        anchors.fill: parent
        visible: h.hasArt
        opacity: artLayer.opacity
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.15) }
            GradientStop { position: Math.max(0.05, (h.shelfY - 260) / Math.max(1, h.height)); color: Qt.rgba(0, 0, 0, 0) }
            GradientStop { position: Math.min(0.95, (h.shelfY + 60) / Math.max(1, h.height)); color: Qt.rgba(0.02, 0.03, 0.06, 0.78) }
            GradientStop { position: 1.0; color: Qt.rgba(0.02, 0.03, 0.06, 0.9) }
        }
    }

    Column {
        id: info
        x: Theme.margin
        y: h.shelfY - 70 - height
        width: parent.width * 0.5
        spacing: 14
        opacity: artLayer.opacity > 0 || !h.hasArt ? 1 : 0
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
