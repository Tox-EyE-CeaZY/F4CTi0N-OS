import QtQuick

FocusScope {
    id: page
    signal upOut()
    signal menuFor(var item)
    Text { x: Theme.margin; y: 150; text: "Games"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }
    Text { x: Theme.margin; y: 220; text: Shell.games.length ? Shell.games.length + " games found" : "No games yet. Install Steam games or add any app from Apps."
           color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small }
    GridView {
        id: grid
        x: Theme.margin - 10; y: 290
        width: parent.width - 2 * Theme.margin + 20; height: parent.height - y
        cellWidth: 220 + 34; cellHeight: 330 + 110
        focus: true
        model: Shell.games
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 30; preferredHighlightEnd: height - 420
        delegate: FocusScope {   // FocusScope: the Card inside must get the key focus (Select, highlight)
            width: grid.cellWidth; height: grid.cellHeight
            Card { x: 10; y: 14; item: modelData; style: "poster"; focus: true
                   onActivated: (it) => Shell.launch(it); onMenuRequested: (it) => page.menuFor(it) }
        }
        Keys.onUpPressed: (e) => { if (currentIndex < Math.floor(width / cellWidth)) page.upOut(); else moveCurrentIndexUp() }
    }
    function focusContent() { grid.forceActiveFocus() }
}
