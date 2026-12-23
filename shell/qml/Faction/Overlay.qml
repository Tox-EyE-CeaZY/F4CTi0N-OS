import QtQuick

// Base for full-screen overlays. Nav.push(o) / Nav.pop(o) manage focus.
FocusScope {
    id: ov
    property bool open: false
    property var restoreFocus: null
    property bool dim: true
    property bool closeOnBack: true
    property real baseZ: -1          // set by Nav from z on first open; z is lifted above what's already open
    property real dimOpacity: Theme.lite ? 0.78 : 0.55
    signal closed()
    anchors.fill: parent
    // Visible as soon as it opens (not after the fade-in starts): an invisible item can't take
    // active focus, so Nav.push()'s forceActiveFocus() silently failed and keys went elsewhere.
    visible: open || opacity > 0.01
    opacity: open ? 1 : 0
    enabled: open
    z: 50
    Behavior on opacity { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }

    function show() { if (!open) Nav.push(ov); else Nav.raise(ov) }
    function hide() { if (open) { Nav.pop(ov); closed() } }

    // Bleeds past the 1080p stage on every side: the stage is scaled to fit the output, so on a screen
    // that isn't exactly 16:9 (or rounds, e.g. 1366x768) it stops short and the app underneath
    // (an overlay window is transparent) showed through as a strip at the bottom.
    Rectangle {
        anchors.fill: parent
        anchors.margins: -1200
        visible: ov.dim
        color: Qt.rgba(0.01, 0.02, 0.05, ov.dimOpacity)
    }
    MouseArea { anchors.fill: parent; enabled: ov.open; onClicked: if (ov.closeOnBack) ov.hide() }
    Keys.onPressed: (e) => {
        if (Theme.isBack(e.key) && ov.closeOnBack) { ov.hide(); e.accepted = true }
    }
}
