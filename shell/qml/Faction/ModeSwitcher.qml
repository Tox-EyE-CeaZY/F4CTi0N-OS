import QtQuick

// F4CTi0N / Steam / Desktop / Terminal / Claude Code switcher. Opened by org.faction.Input Action "mode_switch"
// (onn Input button, hold Guide, hold TV on the Siri Remote) and works on top of Steam or a game.
Overlay {
    id: ms
    z: 90
    dimOpacity: Theme.lite ? 0.88 : 0.7
    property bool chosen: false
    // five tiles: shrink them to fit the screen (420 px each when there's room)
    readonly property int tileCount: Math.max(1, Modes.tiles.length)
    readonly property real tileW: Math.min(420, (width - 160 - 36 * (tileCount - 1)) / tileCount)
    function popup() { chosen = false; show(); Qt.callLater(function () {
        var cur = 0
        for (var i = 0; i < Modes.tiles.length; ++i) if (Modes.tiles[i].current) cur = i
        row.currentIndex = cur; row.forceActiveFocus() }) }
    onClosed: if (!chosen) Modes.dismissed()
    function choose(t) {
        if (!t.enabled) return
        chosen = true
        hide()
        Modes.switchTo(t.id)
    }

    Column {
        anchors.centerIn: parent
        spacing: 44
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Switch to"; color: Theme.textDim
               font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.Medium }
        ListView {
            id: row
            anchors.horizontalCenter: parent.horizontalCenter
            width: contentWidth; height: 380; orientation: ListView.Horizontal; spacing: 36; interactive: false
            model: Modes.tiles; keyNavigationEnabled: true; focus: true
            delegate: FocusScope {
                id: tile
                width: ms.tileW; height: 380
                focus: ListView.isCurrentItem
                property bool cur: ListView.isCurrentItem
                scale: activeFocus ? 1.07 : 1
                Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                transform: Press { id: pr; target: tile }
                opacity: modelData.enabled ? 1 : 0.5
                Glass { anchors.fill: parent; radius: 44 }
                Rectangle { anchors.fill: parent; radius: 44; color: "white"; opacity: tile.activeFocus && modelData.enabled ? 0.92 : 0
                            Behavior on opacity { NumberAnimation { duration: Theme.fast } } }
                Rectangle { anchors.fill: parent; radius: 44; color: "transparent"; border.width: 3
                            border.color: modelData.current ? Theme.accent : "transparent" }
                Icon { name: modelData.icon; size: 120; y: 52; anchors.horizontalCenter: parent.horizontalCenter
                       dark: tile.activeFocus && modelData.enabled }
                Text { y: 206; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: modelData.label
                       color: tile.activeFocus && modelData.enabled ? "#0b0f1d" : Theme.text
                       font.family: Theme.font; font.pixelSize: 38; font.weight: Font.Bold }
                Text { x: 30; y: 264; width: parent.width - 60; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
                       text: modelData.enabled ? (modelData.current ? "Current · " + modelData.sub : modelData.sub) : modelData.reason
                       color: tile.activeFocus && modelData.enabled ? "#3a4158" : (modelData.enabled ? Theme.textDim : Theme.warn)
                       font.family: Theme.font; font.pixelSize: Theme.small }
                Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); ms.choose(modelData); e.accepted = true } }
                MouseArea { anchors.fill: parent; onClicked: { row.currentIndex = index; pr.tap(); ms.choose(modelData) } }
            }
        }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Back to cancel"; color: Theme.textDim
               font.family: Theme.font; font.pixelSize: Theme.small }
    }
}
