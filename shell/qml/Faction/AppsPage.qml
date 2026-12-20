import QtQuick

FocusScope {
    id: page
    signal upOut()
    signal menuFor(var item)
    Text {
        x: Theme.margin; y: 150
        text: "Apps"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
    }
    Text {
        x: Theme.margin; y: 220
        text: "Hold Select or press Menu to pin to Home, move or uninstall"
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small
    }
    GridView {
        id: grid
        x: Theme.margin - 10; y: 290
        width: parent.width - 2 * Theme.margin + 20; height: parent.height - y
        cellWidth: 320 + 30; cellHeight: 180 + 44
        focus: true
        clip: false
        model: Apps.apps
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 40; preferredHighlightEnd: height - 260
        delegate: FocusScope {   // FocusScope: the Card inside must get the key focus (Select, highlight)
            width: grid.cellWidth; height: grid.cellHeight
            Card {
                x: 10; y: 14
                item: modelData; style: "app"
                focus: true
                onActivated: (it) => Shell.launch(it)
                onMenuRequested: (it) => page.menuFor(it)
            }
            Rectangle {   // pinned dot
                visible: Apps.pins.indexOf(modelData.id) >= 0
                x: 10 + 320 - 26; y: 14 + 10; width: 14; height: 14; radius: 7; color: Theme.accent
            }
        }
        Keys.onUpPressed: (e) => { if (currentIndex < Math.floor(width / cellWidth)) page.upOut(); else moveCurrentIndexUp() }
    }
    function focusContent() { grid.forceActiveFocus() }
}
