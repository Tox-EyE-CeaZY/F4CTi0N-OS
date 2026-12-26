import QtQuick
import QtQuick.Effects

// Focusable content tile. tvOS lift + PlayStation glow ring + Google TV title-on-focus.
FocusScope {
    id: c
    property var item: ({})
    property string style: "app"            // app | wide | poster | square
    property string badgeText: item && item.running ? "RUNNING" : ""
    property bool centerCaption: false
    property bool showCaptionTitle: true
    property bool indeterminateProgress: false
    property bool showTitle: style !== "app"
    // Update glyph (top-right corner): AppUpdates knows every kind of app, Steam games included.
    readonly property bool hasUpdates: typeof AppUpdates !== "undefined" && AppUpdates !== null
    readonly property string itemId: (item && item.id) ? String(item.id) : ""
    readonly property string updateBusy: hasUpdates && itemId !== "" ? (AppUpdates.busy[itemId] || "") : ""
    property bool updateAvailable: hasUpdates && itemId !== "" && !!AppUpdates.ids[itemId]
    signal activated(var item)
    signal menuRequested(var item)

    readonly property size dims: style === "poster" ? Qt.size(220, 330)
                               : style === "wide" ? Qt.size(420, 236)
                               : style === "square" ? Qt.size(240, 240)
                               : Qt.size(320, 180)
    width: dims.width
    height: dims.height + (showTitle ? 84 : 0)
    readonly property bool effects: !Theme.lite && GraphicsInfo.api !== GraphicsInfo.Software
    readonly property bool focused: activeFocus
    z: focused ? 10 : 0

    function isPath(s) { return !!s && (s.indexOf("/") >= 0 || s.indexOf(".") >= 0) }
    function art() {
        var it = c.item || {}
        var icon = isPath(it.icon) ? it.icon : ""
        if (c.style === "poster") return it.image || it.banner || icon || ""
        return it.banner || it.image || it.thumb || icon || ""
    }

    Item {
        id: tile
        width: c.dims.width; height: c.dims.height
        transformOrigin: Item.Center
        scale: c.focused ? Theme.focusScale : 1.0
        transform: Press { id: pr; target: tile; depth: 0.92 }
        Behavior on scale { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutBack; easing.overshoot: 1.4 } }

        // glow (full tier: blurred accent bloom; lite: plain ring)
        Rectangle {
            id: glowSrc
            anchors.fill: parent; anchors.margins: -4
            radius: GraphicsInfo.api === GraphicsInfo.Software ? 0 : Theme.radius + 4
            color: "transparent"
            border.width: 4
            border.color: "white"
            opacity: c.focused ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            layer.enabled: c.effects && c.focused
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: Theme.accent
                shadowBlur: 1.0
                shadowScale: 1.04
                shadowOpacity: 0.9
                blurMax: 40
            }
        }
        // drop shadow
        Rectangle {
            anchors.fill: parent
            anchors.topMargin: 18; anchors.bottomMargin: -18
            anchors.leftMargin: 14; anchors.rightMargin: 14
            radius: Theme.radius
            color: "black"
            opacity: c.focused ? 0.45 : 0.25
            visible: c.effects
            layer.enabled: visible
            layer.effect: MultiEffect { blurEnabled: true; blur: 1; blurMax: 32 }
        }
        ArtFrame {
            id: frame
            anchors.fill: parent
            source: c.art()
            iconSource: !!c.item && !!source && source === c.item.icon
            color: (c.item && c.item.color) ? c.item.color : "#3b4570"
            label: (c.item && (c.item.name || c.item.title)) || ""
            glyph: (c.item && c.item.icon && !c.isPath(c.item.icon)) ? c.item.icon : ""
        }
        // app name under icon-only placeholders
        Text {
            visible: frame.glyph !== "" && !frame.hasImage
            anchors { bottom: parent.bottom; bottomMargin: 16; horizontalCenter: parent.horizontalCenter }
            text: (c.item && (c.item.name || c.item.title)) || ""
            color: frame.light ? "#111111" : "white"; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold
        }
        Rectangle {
            visible: c.indeterminateProgress || (c.item && c.item.progress > 0)
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 12 }
            height: 6; radius: 3
            color: Qt.rgba(1, 1, 1, 0.3)
            Rectangle {
                id: progressFill
                width: parent.width * (c.indeterminateProgress ? 0.28 : Math.min(1, (c.item && c.item.progress) || 0))
                height: parent.height; radius: 3; color: "white"
                SequentialAnimation on x {
                    running: progressFill.visible && c.indeterminateProgress && !Theme.reduceMotion
                    loops: Animation.Infinite
                    NumberAnimation { from: 0; to: progressFill.parent.width - progressFill.width; duration: 950; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 0; duration: 950; easing.type: Easing.InOutSine }
                    onRunningChanged: if (!running) progressFill.x = 0
                }
            }
        }
        // specular sheen sweeping across on focus (tvOS)
        Item {
            anchors.fill: parent
            clip: true
            visible: Theme.ambient
            Rectangle {
                id: sheen
                width: parent.width * 0.35; height: parent.height * 2.2
                y: -parent.height * 0.6
                x: -width * 2
                rotation: 22
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0) }
                    GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0.20) }
                    GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
                }
                NumberAnimation on x {
                    id: sweep; running: false
                    from: -sheen.width * 2; to: tile.width + sheen.width; duration: 900; easing.type: Easing.OutCubic
                }
            }
        }
        // brief white flash when the tile is opened, so the press clearly registered
        Rectangle {
            id: flash
            anchors.fill: parent
            radius: Theme.radius
            color: "white"
            opacity: 0
            NumberAnimation on opacity { id: flashAnim; running: false; from: 0.35; to: 0; duration: 320; easing.type: Easing.OutCubic }
        }
        // source badge (USB / Steam / Jellyfin)
        Rectangle {
            visible: badge.text !== ""
            anchors { top: parent.top; right: parent.right; margins: 12; rightMargin: updGlyph.visible ? 46 : 12 }
            width: badge.implicitWidth + 20; height: 34; radius: 17
            color: Qt.rgba(0, 0, 0, 0.55)
            Text { id: badge; anchors.centerIn: parent; color: "white"; font.family: Theme.font; font.pixelSize: 20; font.weight: Font.DemiBold
                   text: c.badgeText }
        }
    }
    // update waiting: accent disc with a download arrow on the tile's top-right corner;
    // spins a refresh arrow while that app is being checked or updated
    Rectangle {
        id: updGlyph
        objectName: "updateGlyph"
        visible: c.updateAvailable || c.updateBusy !== ""
        parent: tile
        z: 5
        width: 48; height: 48; radius: 24
        anchors { top: parent.top; right: parent.right; topMargin: -12; rightMargin: -12 }
        color: Theme.accent
        border.width: 3; border.color: "white"
        Icon {
            id: updIcon
            anchors.centerIn: parent; size: 26
            name: c.updateBusy !== "" ? "refresh" : "download"
            RotationAnimation on rotation {
                running: c.updateBusy !== "" && !Theme.reduceMotion
                loops: Animation.Infinite; from: 0; to: 360; duration: 1100
                onRunningChanged: if (!running) updIcon.rotation = 0
            }
        }
    }
    onFocusedChanged: if (focused && Theme.ambient) sweep.restart()

    Column {
        visible: c.showTitle
        anchors { top: tile.bottom; topMargin: c.focused ? 30 : 16; left: tile.left; right: tile.right }
        Behavior on anchors.topMargin { NumberAnimation { duration: Theme.normal } }
        spacing: 2
        opacity: c.focused ? 1 : 0.0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        Text { width: parent.width; horizontalAlignment: c.centerCaption ? Text.AlignHCenter : Text.AlignLeft
               visible: c.showCaptionTitle
               text: (c.item && (c.item.title || c.item.name)) || ""; elide: Text.ElideRight
               color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold }
        Text { width: parent.width; horizontalAlignment: c.centerCaption ? Text.AlignHCenter : Text.AlignLeft
               text: (c.item && c.item.subtitle) || ""; elide: Text.ElideRight; visible: text !== ""
               color: Theme.textDim; font.family: Theme.font; font.pixelSize: 22 }
    }

    // Select opens on release; holding it opens the menu (pin/move/uninstall). Auto-repeat
    // while held is swallowed: it used to launch the app over and over and stall the TV.
    Timer { id: holdTimer; interval: 650; onTriggered: { c._held = true; pr.up(); c.menuRequested(c.item) } }
    function open() { pr.up(); if (!Theme.reduceMotion) flashAnim.restart(); c.activated(c.item) }
    property bool _held: false
    property bool _down: false
    onActiveFocusChanged: if (!activeFocus) { holdTimer.stop(); if (_down) pr.up(); _down = false }
    Keys.onPressed: (e) => {
        if (Theme.isSelect(e.key)) {
            e.accepted = true
            if (e.isAutoRepeat || c._down) return
            c._down = true; c._held = false; holdTimer.restart(); pr.down()
        }
        else if (Theme.isMenu(e.key)) { if (!e.isAutoRepeat) c.menuRequested(c.item); e.accepted = true }
    }
    Keys.onReleased: (e) => {
        if (!Theme.isSelect(e.key) || e.isAutoRepeat) return
        e.accepted = true
        if (!c._down) return
        c._down = false; holdTimer.stop()
        if (!c._held) c.open()
    }
    MouseArea {
        anchors.fill: tile
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onPressed: (m) => { if (m.button === Qt.LeftButton) pr.down() }
        onReleased: pr.up()
        onCanceled: pr.up()
        onClicked: (m) => { c.forceActiveFocus(); if (m.button === Qt.RightButton) c.menuRequested(c.item); else c.open() }
        onPressAndHold: { pr.up(); c.menuRequested(c.item) }
    }
}
