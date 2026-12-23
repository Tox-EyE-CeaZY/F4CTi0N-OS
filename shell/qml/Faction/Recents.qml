import QtQuick

// What's open: double-tap Home on any remote or pad. Apps keep running behind Faction.
// A centred carousel of big live cards (the app's last frame when there is one): Left/Right
// picks, Select brings it back, Up (or Menu) flicks the card away and closes that app.
// Home again or Back closes the switcher.
Overlay {
    id: rc
    z: 89
    dimOpacity: Theme.lite ? 0.94 : 0.86
    property bool captureHome: true   // Home is handled by Shell (double-tap opens, a single tap closes)
    // nothing behind may take the remote while this is up (a page switch from the first Home tap
    // used to move focus to the top bar after the switcher had opened)
    property bool modalKeys: true
    readonly property var items: Shell.recents
    readonly property var current: lv.currentIndex >= 0 && lv.currentIndex < items.length ? items[lv.currentIndex] : null
    readonly property int cardW: 1040
    readonly property int cardH: 585          // 16:9, like the screen it came from

    function popup() {
        show()
        Qt.callLater(function () { lv.currentIndex = 0; lv.positionViewAtIndex(0, ListView.Center); lv.forceActiveFocus() })
    }
    function choose(it) { if (!it) return; hide(); Shell.switchToApp(it.id) }
    function close(it) {
        if (!it) return
        var i = lv.currentIndex
        Shell.quitApp(it.id)
        Qt.callLater(function () {
            if (rc.items.length) lv.currentIndex = Math.min(i, rc.items.length - 1)
            lv.forceActiveFocus()
        })
    }
    onOpenChanged: Shell.recentsShown(open)
    Connections { target: Shell; function onRecentsClose() { rc.hide() } }

    // soft colour from the focused app, so the room takes on its tint
    Rectangle {
        anchors.fill: parent
        visible: !Theme.lite && rc.current !== null
        opacity: 0.35
        gradient: Gradient {
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 0.55; color: rc.current ? Qt.darker(rc.current.color, 2.2) : "transparent" }
            GradientStop { position: 1; color: "transparent" }
        }
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
    }

    Text {
        id: heading
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 110 }
        text: rc.items.length ? "Open apps" : ""
        color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold
        font.letterSpacing: 2; font.capitalization: Font.AllUppercase
    }

    ListView {
        id: lv
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; verticalCenterOffset: -10 }
        height: rc.cardH + 110
        visible: rc.items.length > 0
        orientation: ListView.Horizontal
        spacing: -40                         // side cards are scaled down; this keeps their gap even
        interactive: false
        clip: false
        model: rc.items; keyNavigationEnabled: true; focus: true
        highlightRangeMode: ListView.StrictlyEnforceRange
        preferredHighlightBegin: (width - rc.cardW) / 2
        preferredHighlightEnd: (width + rc.cardW) / 2
        highlightMoveDuration: Theme.normal
        Keys.onUpPressed: (e) => { e.accepted = true; if (lv.currentItem && !e.isAutoRepeat) lv.currentItem.flick() }
        Keys.onDownPressed: (e) => { e.accepted = true }

        delegate: FocusScope {
            id: card
            width: rc.cardW; height: lv.height
            focus: ListView.isCurrentItem
            readonly property bool cur: ListView.isCurrentItem
            property bool closing: false
            scale: cur ? (activeFocus ? 1.0 : 0.97) : 0.8
            opacity: closing ? 0 : (cur ? 1 : 0.5)
            z: cur ? 2 : 1
            Behavior on scale { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
            Behavior on opacity { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
            transform: Press { id: pr; target: card }

            function flick() {
                if (closing) return
                closing = true
                flickAnim.restart()
            }
            SequentialAnimation {
                id: flickAnim
                NumberAnimation { target: body; property: "y"; to: -rc.cardH * 0.7; duration: Theme.normal; easing.type: Easing.InCubic }
                ScriptAction { script: rc.close(modelData) }
            }

            Item {
                id: body
                width: parent.width; height: parent.height
                y: 0

                // app badge + name above the card
                Row {
                    id: label
                    x: 6; y: 0
                    height: 72; spacing: 18
                    Rectangle {
                        width: 64; height: 64; radius: 16
                        anchors.verticalCenter: parent.verticalCenter
                        gradient: Gradient {
                            GradientStop { position: 0; color: Qt.lighter(modelData.color, 1.3) }
                            GradientStop { position: 1; color: Qt.darker(modelData.color, 1.6) }
                        }
                        border.width: 1; border.color: Theme.glassStroke
                        Icon { anchors.centerIn: parent; size: modelData.icon === "youtube" ? 28 : 38; name: modelData.icon }
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        width: rc.cardW - 200; elide: Text.ElideRight
                        text: modelData.title; color: Theme.text
                        font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold
                    }
                }
                Rectangle {   // "last used" pill on the app that was in front
                    visible: modelData.front === true
                    anchors { right: parent.right; rightMargin: 6; verticalCenter: label.verticalCenter }
                    width: lastTxt.implicitWidth + 36; height: 44; radius: 22
                    color: Theme.glassTint; border.width: 1; border.color: Theme.glassStroke
                    Text { id: lastTxt; anchors.centerIn: parent; text: "Last used"; color: Theme.textDim
                           font.family: Theme.font; font.pixelSize: Theme.small - 4; font.weight: Font.DemiBold }
                }

                // focus glow (cheap: a few soft rings, no shader)
                Repeater {
                    model: card.activeFocus && !Theme.lite ? 3 : 0
                    Rectangle {
                        x: -(index + 1) * 6; y: shot.y - (index + 1) * 6
                        width: rc.cardW + (index + 1) * 12; height: rc.cardH + (index + 1) * 12
                        radius: Theme.radius + 8 + (index + 1) * 6
                        color: "transparent"; border.width: 6
                        border.color: Qt.rgba(1, 1, 1, 0.10 - index * 0.03)
                    }
                }
                ArtFrame {
                    id: shot
                    y: 96
                    width: rc.cardW; height: rc.cardH
                    radius: Theme.radius + 8
                    color: modelData.color
                    glyph: ""; label: ""
                    source: modelData.preview || modelData.image || ""
                }
                Icon {   // no picture of it yet: the app's own mark, app-icon sized
                    visible: !shot.hasImage
                    x: shot.x + (shot.width - width) / 2; y: shot.y + (shot.height - height) / 2
                    size: modelData.icon === "youtube" ? 120 : 160
                    name: modelData.icon
                }
                // glass rim + top sheen, the Faction look
                Rectangle {
                    x: shot.x; y: shot.y; width: shot.width; height: shot.height
                    radius: shot.radius; color: "transparent"
                    border.width: card.activeFocus ? 5 : 1
                    border.color: card.activeFocus ? "white" : Theme.glassStroke
                    Behavior on border.width { NumberAnimation { duration: Theme.fast } }
                }
                Rectangle {
                    visible: !Theme.lite
                    x: shot.x + 2; y: shot.y + 2; width: shot.width - 4; height: shot.height * 0.35
                    radius: shot.radius
                    gradient: Gradient {
                        GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.10) }
                        GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
                    }
                }
            }

            Keys.onPressed: (e) => {
                if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); rc.choose(modelData) }
                else if (Theme.isMenu(e.key)) { e.accepted = true; if (!e.isAutoRepeat) card.flick() }
            }
            MouseArea {
                x: 0; y: shot.y; width: rc.cardW; height: rc.cardH
                onClicked: { if (lv.currentIndex !== index) { lv.currentIndex = index; return } pr.tap(); rc.choose(modelData) }
            }
        }
    }

    // empty state
    Column {
        anchors.centerIn: parent
        spacing: 22
        visible: rc.items.length === 0
        Icon { anchors.horizontalCenter: parent.horizontalCenter; name: "apps"; size: 96; opacity: 0.7 }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Nothing is open"
               color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h2; font.weight: Font.Bold }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Apps you open keep running here until you close them."
               color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body }
    }

    // hints, as glass chips
    Row {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 80 }
        spacing: 18
        Repeater {
            model: rc.items.length
                   ? [{k: "OK", t: "Open"}, {k: "\u25B2", t: "Close " + (rc.current ? rc.current.title : "app")}, {k: "Back", t: "Return"}]
                   : [{k: "Back", t: "Return"}]
            Rectangle {
                height: 56; radius: 28
                width: chipRow.implicitWidth + 40
                color: Theme.glassTint; border.width: 1; border.color: Theme.glassStroke
                Row {
                    id: chipRow
                    anchors.centerIn: parent; spacing: 12
                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        height: 36; width: Math.max(36, keyTxt.implicitWidth + 20); radius: 18
                        color: Qt.rgba(1, 1, 1, 0.16)
                        Text { id: keyTxt; anchors.centerIn: parent; text: modelData.k; color: Theme.text
                               font.family: Theme.font; font.pixelSize: 20; font.weight: Font.Bold }
                    }
                    Text { anchors.verticalCenter: parent.verticalCenter; text: modelData.t; color: Theme.textDim
                           font.family: Theme.font; font.pixelSize: Theme.small }
                }
            }
        }
    }
}
