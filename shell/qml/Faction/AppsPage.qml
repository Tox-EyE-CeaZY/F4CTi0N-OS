import QtQuick

FocusScope {
    id: page
    signal upOut()
    signal menuFor(var item)
    Text {
        anchors.horizontalCenter: parent.horizontalCenter; y: 150
        text: "Apps"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter; y: 220
        text: "Hold Select or press Menu to pin to Home, move or uninstall"
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small
    }
    CenteredGrid {
        id: grid
        y: 276
        columns: 5
        cellWidth: 360; cellHeight: 224
        focus: true
        model: Apps.apps
        onUpOut: page.upOut()
        delegate: FocusScope {   // FocusScope: the Card inside must get the key focus (Select, highlight)
            width: grid.cellWidth; height: grid.cellHeight
            Card {
                id: tile
                x: grid.rowInset(index) + (parent.width - width) / 2; y: 22
                item: modelData; style: "app"
                focus: true
                onActivated: (it) => Shell.launch(it)
                onMenuRequested: (it) => page.menuFor(it)
            }
            Rectangle {   // pinned dot
                visible: Apps.pins.indexOf(modelData.id) >= 0
                x: tile.x + tile.width - 26; y: tile.y + 10; width: 14; height: 14; radius: 7; color: Theme.accent
            }
        }
    }
    function focusContent() { grid.forceActiveFocus() }
}
