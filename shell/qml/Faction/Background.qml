import QtQuick
import QtQuick.Shapes

// Ambient backdrop: deep gradient, drifting color fields (accent-tinted),
// and a PlayStation-style particle wave. Lite tier / reduce motion: static.
Item {
    id: bg
    property color accent: Theme.accent
    property color tintArt: "transparent"      // hero art color bleeds in
    property bool animate: Theme.ambient && visible

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.bg1 }
            GradientStop { position: 0.55; color: Theme.bg0 }
            GradientStop { position: 1.0; color: "#03040a" }
        }
    }

    component Blob: Shape {
        id: blob
        property color c: "white"
        property real r: 600
        property real drift: 120
        property int period: 26000
        width: r * 2; height: r * 2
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
        transform: Translate { id: tr }
        SequentialAnimation {
            running: bg.animate; loops: Animation.Infinite
            ParallelAnimation {
                NumberAnimation { target: tr; property: "x"; to: blob.drift; duration: blob.period; easing.type: Easing.InOutSine }
                NumberAnimation { target: tr; property: "y"; to: -blob.drift * 0.6; duration: blob.period; easing.type: Easing.InOutSine }
            }
            ParallelAnimation {
                NumberAnimation { target: tr; property: "x"; to: -blob.drift * 0.7; duration: blob.period; easing.type: Easing.InOutSine }
                NumberAnimation { target: tr; property: "y"; to: blob.drift * 0.5; duration: blob.period; easing.type: Easing.InOutSine }
            }
        }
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
        property real phase: 0
        opacity: 0.55
        NumberAnimation on phase { from: 0; to: Math.PI * 2; duration: 14000; loops: Animation.Infinite; running: bg.animate }
        Repeater {
            model: Theme.lite ? 0 : 3
            delegate: Repeater {
                id: layerRep
                property int layerIndex: index
                model: 54
                delegate: Rectangle {
                    property real fx: index / 53
                    width: 4 + layerRep.layerIndex; height: width; radius: width / 2
                    color: layerRep.layerIndex === 1 ? Qt.lighter(bg.accent, 1.6) : "#cfe3ff"
                    opacity: 0.25 + 0.5 * Math.abs(Math.sin(fx * 9 + wave.phase + layerRep.layerIndex))
                    x: fx * wave.width
                    y: wave.height / 2 + Math.sin(fx * 7.5 + wave.phase * (1 + layerRep.layerIndex * 0.3) + layerRep.layerIndex) * (40 + layerRep.layerIndex * 22)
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
