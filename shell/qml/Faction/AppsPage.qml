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
        // Installed apps, then a card per install in progress (or one that just failed).
        model: Apps.apps.concat(Apps.installs)
        onUpOut: page.upOut()
        footer: Item { width: 1; height: 48 }   // room for the status line under the last row's cards
        delegate: FocusScope {   // FocusScope: the Card inside must get the key focus (Select, highlight)
            id: cell
            width: grid.cellWidth; height: grid.cellHeight
            readonly property bool installing: !!modelData.installing
            readonly property bool failed: !!modelData.failed
            readonly property var step: (installing && Apps.installProgress[modelData.key]) || ({ percent: 0, message: "" })
            Card {
                id: tile
                x: grid.rowInset(index) + (parent.width - width) / 2; y: 22
                item: cell.installing
                      ? Object.assign({}, modelData, { progress: cell.failed ? 0 : cell.step.percent / 100 })
                      : modelData
                style: "app"
                focus: true
                opacity: cell.installing && !cell.failed ? 0.85 : 1
                badgeText: cell.failed ? "FAILED"
                         : cell.installing ? (cell.step.percent > 0 ? cell.step.percent + "%" : "WAITING")
                         : (modelData.running ? "RUNNING" : "")
                indeterminateProgress: cell.installing && !cell.failed && cell.step.percent === 0
                onActivated: (it) => cell.installing ? Apps.installAction(it) : Shell.launch(it)
                onMenuRequested: (it) => { if (cell.failed) Apps.dismissInstall(it); else if (!cell.installing) page.menuFor(it) }
            }
            Rectangle {   // pinned dot
                visible: !cell.installing && Apps.pins.indexOf(modelData.id) >= 0
                x: tile.x + tile.width - 26; y: tile.y + 10; width: 14; height: 14; radius: 7; color: Theme.accent
            }
            Text {        // what the install is doing: "Downloading 2 of 3 · 1.2 MB/s", or why it failed
                visible: cell.installing
                x: tile.x; width: tile.width; y: tile.y + tile.height + (tile.activeFocus ? 14 : 4)
                horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
                text: !cell.failed ? (cell.step.message || "Installing…")
                      : tile.activeFocus ? (modelData.store ? "Select to retry" : "Select to dismiss")
                      : modelData.message
                color: cell.failed ? Theme.warn : Theme.textDim
                font.family: Theme.font; font.pixelSize: 22
            }
        }
    }
    function focusContent() { grid.forceActiveFocus() }
}
