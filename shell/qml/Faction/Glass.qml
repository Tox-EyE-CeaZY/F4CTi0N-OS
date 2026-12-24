import QtQuick
import QtQuick.Effects
import QtQuick.Window

// Liquid-glass surface: blurred live backdrop + tint + specular rim.
// Lite tier: same look without live blur (denser tint).
Item {
    id: g
    property Item backdrop: Nav.window ? Nav.window.backdrop : null
    property real radius: Theme.radius
    property real tint: 1.0                 // multiplier on Theme.glassTint
    property color tintColor: "white"
    // The blur samples the shell window's background. In another window (the overlay drawn over a
    // running app) there is nothing of it to sample, so the glass would come out see-through: use
    // the dense lite-tier fill there instead.
    property bool live: visible && GraphicsInfo.api !== GraphicsInfo.Software && !Theme.lite && backdrop !== null && backdrop.Window.window === g.Window.window
    property bool eatClicks: true
    // fill under the tint; a menu that must read over busy pages (quick menu) asks for a denser one
    property color fill: live ? Theme.glassFill : Qt.rgba(0.11, 0.13, 0.22, 0.92)
    default property alias content: inner.data

    // where we sit inside the backdrop (refreshed when we move)
    property rect region: Qt.rect(0, 0, 0, 0)
    function updateRegion() {
        if (!backdrop || !live) return
        var p = g.mapToItem(backdrop, 0, 0)
        region = Qt.rect(p.x, p.y, width, height)
    }
    onXChanged: updateRegion()
    onYChanged: updateRegion()
    onWidthChanged: updateRegion()
    onHeightChanged: updateRegion()
    onLiveChanged: if (live) Qt.callLater(updateRegion)
    Component.onCompleted: Qt.callLater(updateRegion)

    ShaderEffectSource {
        id: src
        visible: false
        sourceItem: g.live ? g.backdrop : null
        sourceRect: g.region
        width: g.width; height: g.height
        live: g.live && g.visible
        hideSource: false
        recursive: false
    }
    Rectangle {
        id: mask
        anchors.fill: parent
        radius: g.radius
        visible: false
        layer.enabled: g.live
        layer.smooth: true
    }
    MultiEffect {
        anchors.fill: parent
        visible: g.live
        source: src
        blurEnabled: true
        blur: 1.0
        blurMax: 48
        blurMultiplier: 0.6
        autoPaddingEnabled: false
        saturation: 0.35
        brightness: -0.05
        maskEnabled: true
        maskSource: mask
    }
    // tint + fill
    Rectangle {
        anchors.fill: parent
        radius: g.radius
        color: g.fill
    }
    Rectangle {
        anchors.fill: parent
        radius: g.radius
        color: Qt.rgba(g.tintColor.r, g.tintColor.g, g.tintColor.b, Theme.glassTint.a * g.tint)
    }
    // specular rim: bright top edge fading down
    Rectangle {
        anchors.fill: parent
        radius: g.radius
        color: "transparent"
        border.width: 1.5
        border.color: Theme.glassStroke
    }
    Rectangle {
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 1.5 }
        height: Math.min(parent.height * 0.45, 140)
        radius: g.radius
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.10) }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.0) }
        }
    }
    MouseArea { anchors.fill: parent; enabled: g.eatClicks; acceptedButtons: Qt.AllButtons }
    Item { id: inner; anchors.fill: parent }
}
