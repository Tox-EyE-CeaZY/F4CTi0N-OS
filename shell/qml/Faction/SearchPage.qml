import QtQuick

FocusScope {
    id: page
    signal upOut()
    signal menuFor(var item)
    function focusContent() { field.forceActiveFocus() }

    Connections {
        target: Jellyfin
        function onSignedIn() { field.text = ""; Shell.search("") }
    }
    Connections {
        target: Shell
        function onResultsChanged() {
            // New sources append results. Keep the remote on the selected card.
            const selected = results.currentIndex
            results.model = Shell.results
            if (results.count) results.currentIndex = Math.max(0, Math.min(selected, results.count - 1))
        }
    }

    TvField {
        id: field
        anchors.horizontalCenter: parent.horizontalCenter
        y: 170; width: results.width - 36
        centered: true
        hint: Shell.lite ? "Search apps, media and Jellyfin" : "Search apps, games, media and Jellyfin"
        mode: "search"
        onAccepted: (text) => { results.currentIndex = 0; Shell.search(text) }
        Keys.onUpPressed: page.upOut()
        Keys.onDownPressed: if (results.count) results.forceActiveFocus()
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 278
        text: Shell.searchStatus
        color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
    }
    CenteredGrid {
        id: results
        y: 324
        columns: 4
        cellWidth: 456; cellHeight: 370
        onUpOut: field.forceActiveFocus()
        delegate: FocusScope {
            width: results.cellWidth; height: results.cellHeight
            Card {
                x: results.rowInset(index) + (parent.width - width) / 2
                y: 22; focus: true
                item: modelData; style: "wide"; centerCaption: true
                badgeText: modelData.searchSource || ""
                onMenuRequested: (it) => page.menuFor(it)
                onActivated: (it) => Shell.launch(it)
            }
        }
    }
}
