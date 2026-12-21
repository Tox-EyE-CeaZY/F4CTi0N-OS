import QtQuick

FocusScope {
    id: home
    signal upOut()
    signal menuFor(var item)
    property var focusedItem: null
    readonly property var rows: Shell.home

    Hero {
        id: hero
        anchors.fill: parent
        shelfY: 640
        item: home.focusedItem || (home.rows.length && home.rows[0].items.length ? home.rows[0].items[0] : null)
        kicker: rowsView.currentItem ? rowsView.currentItem.title : ""
    }

    ListView {
        id: rowsView
        anchors { left: parent.left; right: parent.right }
        y: 600
        height: parent.height - y
        focus: true
        model: home.rows
        spacing: 26
        clip: false
        keyNavigationEnabled: true
        highlightRangeMode: ListView.StrictlyEnforceRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: 80
        highlightMoveDuration: Theme.slow
        interactive: false
        cacheBuffer: 2000
        delegate: ShelfRow {
            width: rowsView.width
            title: modelData.title
            style: modelData.style || "wide"
            items: modelData.items
            opacity: index < rowsView.currentIndex ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: Theme.normal } }
            onCurrent: (it) => { if (rowsView.currentIndex === index) home.focusedItem = it }
            onActivated: (it) => Shell.launch(it)
            onMenuRequested: (it) => home.menuFor(it)
        }
        Keys.onUpPressed: (e) => { if (currentIndex <= 0) home.upOut(); else decrementCurrentIndex() }
    }

    Timer {
        id: loading
        interval: 4000
        running: home.visible && home.rows.length === 0 && !home.waited
        onTriggered: home.waited = true
    }
    property bool waited: false
    onRowsChanged: if (rows.length) waited = false

    // empty state (fresh install, daemons still starting)
    Glass {
        visible: home.rows.length === 0
        x: Theme.margin; y: 640
        width: 900; height: 200
        Column {
            anchors.centerIn: parent; spacing: 10
            Text { text: Apps.unavailable ? "App service unavailable" : !home.waited ? "Getting things ready…"
                        : !Net.state.available ? "Network service unavailable"
                        : !Net.state.connected || !Net.state.connected.internet ? "You’re offline" : "Nothing pinned yet"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.DemiBold }
            Text { text: Apps.unavailable ? "Select to retry loading apps."
                        : !home.waited ? "Your apps, games and media will show up here."
                        : "Hold Select on an app in Apps to pin it here."; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
        }
    }
    Keys.onPressed: (event) => {
        if (!rows.length && Apps.unavailable && Theme.isSelect(event.key)) {
            event.accepted = true
            if (!event.isAutoRepeat) Apps.refresh()
        }
    }
    function focusContent() { rowsView.forceActiveFocus() }
}
