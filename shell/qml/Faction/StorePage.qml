import QtQuick

// Software center with the remote: Discover (Flathub + added repositories), F4CTi0N add-ons,
// Installed (manage), Repositories (add/remove sources). OK installs or opens, Menu works too.
Overlay {
    id: s
    z: 60
    dim: false
    readonly property var busy: Store.progress

    readonly property var tabs: [{id: "discover", label: "Discover"},
                                 {id: "updates", label: AppUpdates.count > 0 ? "Updates · " + AppUpdates.count : "Updates"},
                                 {id: "faction", label: "F4CTi0N apps"},
                                 {id: "installed", label: "Installed"}, {id: "sources", label: "Repositories"}]
    readonly property bool sources: Store.mode === "sources"

    onOpenChanged: if (open) {
        search.text = ""
        Store.setMode("discover")
        Qt.callLater(function () { if (s.open) grid.forceActiveFocus() })
    }

    function openSearch(query) {
        show()
        if (Store.mode !== "discover") Store.setMode("discover")
        search.text = query
        Store.browse(query)
    }

    readonly property bool updatesTab: Store.mode === "updates"
    function desc(app) {
        if (s.updatesTab) return app.subtitle || ""
        return app.kind === "flatpak" || app.kind === "addons" ? app.url : (app.summary || "")
    }
    function status(app) {
        if (s.sources) return app.builtin ? "Built in" : "Remove"
        if (s.updatesTab) {
            var b = AppUpdates.busy[app.id]
            if (b) return b === "checking" ? "Checking…" : "Updating…"
            if (app.special) return ""
            return app.updating ? "Updating in Steam" : "Update available"
        }
        if (app.installed) return app.update ? "Update available" : "Installed"
        return Store.failures[app.id] ? "Failed · Select for details" : "Install"
    }
    function activate(app) {
        if (!app) return
        if (s.updatesTab) {
            if (app.special === "check") AppUpdates.checkAll()
            else if (app.special === "updateall") AppUpdates.updateAll()
            else menu.popup(app, [{id: "update", label: app.kind === "steam" ? "Update in Steam" : "Update now", icon: "download"},
                                  {id: "check", label: "Check again", icon: "refresh"},
                                  {id: "open", label: "Open", icon: "play"}], app.name)
            return
        }
        if (s.sources) {
            if (!app.builtin) menu.popup(app, [{id: "rmsrc", label: "Remove repository", icon: "trash", danger: true}], app.name)
        } else if (Store.mode === "faction" && (!app.installed || app.update)) Prompts.offerInstall("store:" + app.id, "user")
        else if (app.installed) menu.popup(app, [{id: "open", label: "Open", icon: "play"},
                                            {id: "remove", label: "Uninstall", icon: "trash", danger: true}], app.name)
        else if (Store.failures[app.id]) {
            failure.app = app
            failure.show()
            details.contentY = 0
            dismiss.forceActiveFocus()
        } else Store.install(app)
    }

    Rectangle { anchors.fill: parent; anchors.margins: -1200; color: "#070915" }   // bleeds past the scaled stage
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0.10, 0.30, 0.42, 0.55) }
            GradientStop { position: 0.45; color: "transparent" }
        }
    }

    Text {
        anchors.horizontalCenter: parent.horizontalCenter; y: 48
        text: "App Store"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
    }
    TvField {
        id: search
        anchors.horizontalCenter: parent.horizontalCenter; y: 208
        width: grid.width - 36
        centered: true
        hint: s.sources ? "Add a repository: paste its link" : "Search apps"; mode: s.sources ? "url" : "search"
        onAccepted: (t) => { if (s.sources) { Store.addSource(t); text = "" } else Store.browse(t) }
        Keys.onUpPressed: tabRow.forceActiveFocus()
        Keys.onDownPressed: grid.forceActiveFocus()
    }
    ListView {
        id: tabRow
        anchors.horizontalCenter: parent.horizontalCenter; y: 127
        readonly property int tabWidth: 220
        width: s.tabs.length * tabWidth + (s.tabs.length - 1) * spacing; height: 64
        orientation: ListView.Horizontal; spacing: 16; interactive: false
        keyNavigationEnabled: true
        model: s.tabs
        currentIndex: Math.max(0, s.tabs.map(function (t) { return t.id }).indexOf(Store.mode))
        function selectTab(index) {
            const tab = s.tabs[index]
            if (tab && tab.id !== Store.mode) {
                search.text = ""
                Store.setMode(tab.id)
            }
        }
        onCurrentIndexChanged: if (activeFocus) selectTab(currentIndex)
        Keys.onDownPressed: search.forceActiveFocus()
        delegate: FocusScope {
            width: tabRow.tabWidth; height: tabRow.height
            focus: ListView.isCurrentItem
            readonly property bool cur: ListView.isCurrentItem
            Rectangle {
                anchors.fill: parent; radius: 32
                color: parent.activeFocus ? "white" : (parent.cur ? Qt.rgba(1, 1, 1, 0.16) : "transparent")
                border.width: 1.5; border.color: Qt.rgba(1, 1, 1, 0.18)
            }
            Text {
                id: lbl; anchors.centerIn: parent; text: modelData.label
                color: parent.activeFocus ? "#0b0f1d" : (parent.cur ? Theme.text : Theme.textDim)
                font.family: Theme.font; font.pixelSize: 26; font.weight: Font.Medium
            }
            Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (!e.isAutoRepeat) grid.forceActiveFocus() } }
            MouseArea { anchors.fill: parent; onClicked: { tabRow.selectTab(index); grid.forceActiveFocus() } }
        }
    }

    CenteredGrid {
        id: grid
        y: 324
        columns: 4
        cellWidth: 456; cellHeight: 338
        model: Store.items
        onUpOut: search.forceActiveFocus()
        delegate: FocusScope {
            id: cell
            width: grid.cellWidth; height: grid.cellHeight
            focus: GridView.isCurrentItem
            readonly property var app: modelData
            readonly property var progress: s.busy[app.id] || s.busy["source:" + (app.url || "")]
                                            || s.busy["source:" + (app.name || "")]

            Card {
                x: grid.rowInset(index) + (parent.width - width) / 2
                y: 22
                focus: true
                style: "wide"
                centerCaption: true
                showCaptionTitle: false
                item: ({
                    id: s.updatesTab ? cell.app.id : "",
                    name: cell.app.name,
                    icon: cell.app.icon || (s.sources ? "globe" : "apps"),
                    banner: s.updatesTab ? (cell.app.banner || "") : "",
                    subtitle: cell.progress ? cell.progress.message : s.desc(cell.app),
                    progress: cell.progress ? cell.progress.percent / 100 : 0
                })
                badgeText: cell.progress ? (cell.progress.percent > 0 ? cell.progress.percent + "%" : "Working…")
                                         : s.status(cell.app)
                indeterminateProgress: !!cell.progress && cell.progress.percent === 0
                onActivated: { grid.currentIndex = index; s.activate(cell.app) }
                onMenuRequested: { grid.currentIndex = index; s.activate(cell.app) }
            }
        }
    }

    Text {
        anchors.centerIn: grid; width: grid.width - 200; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
        visible: Store.items.length === 0
        text: Store.loading ? "Loading apps…" : (Store.error ? Store.error : (Store.query ? "No apps found for “" + Store.query + "”" : (Store.mode === "installed" ? "Nothing installed yet. Open Discover to add apps." : (s.updatesTab ? "Everything is up to date" : "No apps to show"))))
        color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
    }

    Overlay {
        id: failure
        property var app: ({})
        Glass {
            live: false
            anchors.centerIn: parent
            width: 1320; height: 720
            Text {
                anchors.horizontalCenter: parent.horizontalCenter; y: 44
                text: failure.app.name ? "Couldn’t install " + failure.app.name : "Installation failed"; color: Theme.text
                font.family: Theme.font; font.pixelSize: Theme.h2; font.weight: Font.Bold
            }
            Flickable {
                id: details
                x: 60; y: 130; width: parent.width - 120; height: 390
                clip: true; contentHeight: reason.height
                function scroll(delta) {
                    contentY = Math.max(0, Math.min(contentHeight - height, contentY + delta))
                }
                Text {
                    id: reason
                    width: details.width; wrapMode: Text.Wrap; textFormat: Text.PlainText
                    text: Store.failures[failure.app.id] || ""
                    color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body
                }
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter; y: 532
                visible: details.contentHeight > details.height
                text: "Use Up and Down to scroll"; color: Theme.textDim; font.pixelSize: Theme.small
            }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter; y: 590; spacing: 28
                TvButton {
                    id: dismiss; text: "Close"; onClicked: failure.hide()
                    KeyNavigation.right: retry
                    Keys.onUpPressed: details.scroll(-260)
                    Keys.onDownPressed: details.scroll(260)
                }
                TvButton {
                    id: retry; text: "Retry"; onClicked: { failure.hide(); Store.install(failure.app) }
                    Keys.onUpPressed: details.scroll(-260)
                    Keys.onDownPressed: details.scroll(260)
                }
            }
        }
    }

    ContextMenu {
        id: menu
        onChosen: (id, app) => {
            if (id === "open") { s.hide(); Shell.launch({id: app.id, name: app.name, action: app.action || {type: "app", id: app.id}}) }
            else if (id === "update") AppUpdates.update(app)
            else if (id === "check") AppUpdates.check(app)
            else if (id === "remove") Store.remove(app)
            else if (id === "rmsrc") Store.removeSource(app)
        }
    }
}
