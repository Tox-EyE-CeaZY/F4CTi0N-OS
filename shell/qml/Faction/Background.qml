import QtQuick
import QtQuick.Shapes

// Ambient backdrop: deep gradient, drifting color fields (accent-tinted),
// and a PlayStation-style particle wave. Lite tier / reduce motion: static.
Item {
    id: bg
    property color accent: Theme.accent
    property color tintArt: "transparent"      // hero art color bleeds in
    // A picture wallpaper (Settings > Display & Sound) replaces the animated backdrop. It is a
    // still, so nothing here redraws while it shows.
    readonly property string wallpaper: Settings.values["ui.wallpaper"] || ""
    readonly property bool hasPicture: wallpaper !== "" && pic.status === Image.Ready
    property bool animate: Theme.ambient && visible && !Shell.appInFront && !hasPicture
    // Ambient motion is stepped at a low rate: it is slow anyway, and running it at vsync kept a
    // full CPU core busy on old hardware (2015 MacBook: ~1.25 cores with the TV idle).
    property int fps: 12
    property real t: 0                         // ms of ambient time
    Timer {
        interval: Math.round(1000 / bg.fps); repeat: true; running: bg.animate
        onTriggered: bg.t += interval
    }

    Rectangle {
        anchors.fill: parent
        visible: !bg.hasPicture
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.bg1 }
            GradientStop { position: 0.55; color: Theme.bg0 }
            GradientStop { position: 1.0; color: "#03040a" }
        }
    }

    // Picture wallpaper: decoded once at stage size (never the full photo), cropped to fill,
    // darkened so text stays readable on bright pictures.
    Image {
        id: pic
        anchors.fill: parent
        source: bg.wallpaper
        asynchronous: true; cache: false; smooth: true
        sourceSize: Qt.size(1920, 1080)
        fillMode: Image.PreserveAspectCrop
        opacity: bg.hasPicture ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.slow } }
    }
    Rectangle {
        anchors.fill: parent; visible: bg.hasPicture
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0.02, 0.03, 0.07, 0.45) }
            GradientStop { position: 0.6; color: Qt.rgba(0.02, 0.03, 0.07, 0.55) }
            GradientStop { position: 1.0; color: Qt.rgba(0.02, 0.03, 0.07, 0.8) }
        }
    }

    component Blob: Shape {
        id: blob
        property color c: "white"
        property real r: 600
        property real drift: 120
        property int period: 26000
        width: r * 2; height: r * 2
        visible: !bg.hasPicture
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: blob.r; centerY: blob.r; centerRadius: blob.r
                focalX: blob.r; focalY: blob.r
                GradientStop { position: 0.0; color: Qt.rgba(blob.c.r, blob.c.g, blob.c.b, 0.55) }
                GradientStop { position: 0.45; color: Qt.rgba(blob.c.r, blob.c.g, blob.c.b, 0.18) }
                GradientStop { position: 1.0; color: Qt.rgba(blob.c.r, blob.c.g, blob.c.b, 0.0) }
            }
            PathAngleArc { centerX: blob.r; centerY: blob.r; radiusX: blob.r; radiusY: blob.r; startAngle: 0; sweepAngle: 360 }
        }
        // Drift follows bg.t (stepped at bg.fps) instead of vsync animations.
        transform: Translate {
            x: blob.drift * Math.sin(bg.t * 2 * Math.PI / blob.period)
            y: blob.drift * 0.6 * Math.cos(bg.t * 2 * Math.PI / blob.period * 0.8)
        }
        Behavior on opacity { NumberAnimation { duration: Theme.slow } }
    }

    Blob { x: -300; y: -420; r: 760; c: bg.accent; period: 31000 }
    Blob { x: 1100; y: -300; r: 700; c: "#2563eb"; period: 27000; drift: 160 }
    Blob { x: 600; y: 520; r: 820; c: "#0ea5a4"; period: 35000; drift: 90; opacity: 0.55 }
    Blob {
        x: 900; y: -200; r: 760; c: bg.tintArt.a > 0 ? bg.tintArt : bg.accent; opacity: bg.tintArt.a > 0 ? 0.8 : 0.0
        Behavior on c { ColorAnimation { duration: Theme.slow } }
        Behavior on opacity { NumberAnimation { duration: Theme.slow } }
    }

    // particle wave (PS touch)
    Item {
        id: wave
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 140 }
        height: 220
        visible: !bg.hasPicture
        readonly property real phase: (bg.t % 14000) / 14000 * Math.PI * 2
        opacity: 0.55
        Repeater {
            model: Theme.lite ? 0 : 2
            delegate: Repeater {
                id: layerRep
                property int layerIndex: index
                model: 40
                delegate: Rectangle {
                    property real fx: index / 39
                    width: 4 + layerRep.layerIndex; height: width; radius: width / 2
                    color: layerRep.layerIndex === 1 ? Qt.lighter(bg.accent, 1.6) : "#cfe3ff"
                    opacity: 0.25 + 0.5 * Math.abs(Math.sin(fx * 9 + wave.phase + layerRep.layerIndex))
                    x: fx * wave.width
                    y: wave.height / 2 + Math.sin(fx * 7.5 + wave.phase * (1 + layerRep.layerIndex) + layerRep.layerIndex) * (40 + layerRep.layerIndex * 22)
                }
            }
        }
    }

    // vignette for legibility
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.35) }
            GradientStop { position: 0.5; color: Qt.rgba(0, 0, 0, 0.0) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.15) }
        }
    }
}
