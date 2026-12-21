import QtQuick

// Software center with the remote: Discover (Flathub + added repositories), F4CTi0N add-ons,
// Installed (manage), Repositories (add/remove sources). OK installs or opens, Menu works too.
Overlay {
    id: s
    z: 60
    dim: false
    readonly property var busy: Store.progress

    readonly property var tabs: [{id: "discover", label: "Discover"}, {id: "faction", label: "F4CTi0N apps"},
                                 {id: "installed", label: "Installed"}, {id: "sources", label: "Repositories"}]
    readonly property bool sources: Store.mode === "sources"

    onOpenChanged: if (open) {
        Store.setMode("discover")
        Qt.callLater(function () { grid.forceActiveFocus() })
    }

    function openSearch(query) {
        show()
        if (Store.mode !== "discover") Store.setMode("discover")
        search.text = query
        Store.browse(query)
    }

    function desc(app) { return app.kind === "flatpak" || app.kind === "addons" ? app.url : (app.summary || "") }
    function status(app) {
        if (s.sources) return app.builtin ? "Built in" : "Remove"
        if (app.installed) return app.update ? "Update available" : "Installed"
        return Store.failures[app.id] ? "Failed · Select for details" : "Install"
    }
    function activate(app) {
        if (!app) return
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

    Rectangle { anchors.fill: parent; color: "#070915" }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0.10, 0.30, 0.42, 0.55) }
            GradientStop { position: 0.45; color: "transparent" }
        }
    }

    Text {
        x: Theme.margin; y: 56
        text: "App Store"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
    }
    Text {
        x: Theme.margin; y: 128
        text: "Free Linux apps from Flathub. They install for everyone and appear in Apps."
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small
    }
    TvField {
        id: search
        x: parent.width - Theme.margin - width; y: 62
        width: 640
        hint: s.sources ? "Add a repository: paste its link" : "Search apps"; mode: s.sources ? "url" : "search"
        onAccepted: (t) => { if (s.sources) { Store.addSource(t); text = "" } else Store.browse(t) }
        Keys.onDownPressed: tabRow.forceActiveFocus()
    }
    ListView {
        id: tabRow
        x: Theme.margin; y: 170; width: parent.width - 2 * Theme.margin; height: 64
        orientation: ListView.Horizontal; spacing: 16; interactive: false
        keyNavigationEnabled: true
        model: s.tabs
        currentIndex: Math.max(0, s.tabs.map(function (t) { return t.id }).indexOf(Store.mode))
        onCurrentIndexChanged: if (activeFocus && s.tabs[currentIndex].id !== Store.mode) Store.setMode(s.tabs[currentIndex].id)
        Keys.onUpPressed: search.forceActiveFocus()
        Keys.onDownPressed: grid.forceActiveFocus()
        delegate: FocusScope {
            width: lbl.implicitWidth + 56; height: 64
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
            Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; Store.setMode(modelData.id); grid.forceActiveFocus() } }
            MouseArea { anchors.fill: parent; onClicked: { Store.setMode(modelData.id); grid.forceActiveFocus() } }
        }
    }

    GridView {
        id: grid
        x: Theme.margin - 10; y: 260
        width: parent.width - 2 * Theme.margin + 20; height: parent.height - y - 60
        cellWidth: 460; cellHeight: 190
        model: Store.items
        keyNavigationEnabled: true
        clip: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 0; preferredHighlightEnd: height - 190
        Keys.onUpPressed: (e) => { if (currentIndex < Math.max(1, Math.floor(width / cellWidth))) tabRow.forceActiveFocus(); else moveCurrentIndexUp() }
        Keys.onPressed: (e) => {
            if (Theme.isMenu(e.key) && currentItem) { s.activate(Store.items[currentIndex]); e.accepted = true }
        }
        delegate: FocusScope {
            id: cell
            width: grid.cellWidth; height: grid.cellHeight
            focus: GridView.isCurrentItem
            readonly property var app: modelData
            readonly property var prog: s.busy[app.id] || s.busy["source:" + (app.url || "")] || s.busy["source:" + (app.name || "")]
            Rectangle {
                id: tile
                x: 10; y: 10; width: parent.width - 30; height: parent.height - 30
                radius: Theme.radiusSmall
                color: cell.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.08)
                border.width: cell.activeFocus ? 0 : 1.5; border.color: Qt.rgba(1, 1, 1, 0.14)
                scale: cell.activeFocus ? 1.04 : 1
                Behavior on scale { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutBack } }
                Rectangle {
                    id: iconBox
                    x: 20; anchors.verticalCenter: parent.verticalCenter
                    width: 104; height: 104; radius: 22; color: Qt.rgba(1, 1, 1, 0.10)
                    Image {
                        id: appIcon
                        anchors.fill: parent; anchors.margins: 8
                        source: cell.app.icon ? "file://" + cell.app.icon : ""
                        fillMode: Image.PreserveAspectFit; asynchronous: true; sourceSize: Qt.size(128, 128)
                        visible: status === Image.Ready
                    }
                    Text {
                        anchors.centerIn: parent; visible: appIcon.status !== Image.Ready
                        text: (cell.app.name || "?").charAt(0).toUpperCase()
                        color: cell.activeFocus ? "#070915" : Theme.text; font.family: Theme.font; font.pixelSize: 54; font.weight: Font.Bold
                    }
                }
                Column {
                    x: 148; width: parent.width - 168; anchors.verticalCenter: parent.verticalCenter; spacing: 6
                    Text {
                        width: parent.width; elide: Text.ElideRight; text: cell.app.name
                        color: cell.activeFocus ? "#0b0f1d" : Theme.text
                        font.family: Theme.font; font.pixelSize: 30; font.weight: Font.Bold
                    }
                    Text {
                        width: parent.width; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                        text: s.desc(cell.app)
                        color: cell.activeFocus ? "#34405e" : Theme.textDim
                        font.family: Theme.font; font.pixelSize: 21
                    }
                    Text {
                        width: parent.width; elide: Text.ElideRight
                        text: cell.prog ? cell.prog.message + (cell.prog.percent > 0 ? "  " + cell.prog.percent + "%" : "")
                                        : s.status(cell.app)
                        color: cell.app.installed && !cell.app.update && !cell.prog ? Theme.good : (cell.activeFocus ? "#0b0f1d" : Theme.accent)
                        font.family: Theme.font; font.pixelSize: 22; font.weight: Font.Bold
                    }
                }
                Rectangle {   // download progress
                    visible: !!cell.prog
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 14 }
                    height: 6; radius: 3; color: Qt.rgba(0.5, 0.5, 0.5, 0.3)
                    Rectangle {
                        readonly property bool pending: !!cell.prog && cell.prog.percent === 0
                        width: parent.width * (pending ? 0.3 : (cell.prog ? cell.prog.percent / 100 : 0))
                        height: parent.height; radius: 3; color: Theme.accent
                        SequentialAnimation on x {
                            running: progressFill.visible && progressFill.pending && !Theme.reduceMotion
                            loops: Animation.Infinite
                            NumberAnimation { from: 0; to: progressFill.parent.width - progressFill.width; duration: 950; easing.type: Easing.InOutSine }
                            NumberAnimation { to: 0; duration: 950; easing.type: Easing.InOutSine }
                            onRunningChanged: if (!running) progressFill.x = 0
                        }
                        id: progressFill
                    }
                }
            }
            Keys.onPressed: (e) => {
                if (Theme.isSelect(e.key)) { e.accepted = true; if (!e.isAutoRepeat) s.activate(cell.app) }
            }
            MouseArea { anchors.fill: parent; onClicked: { grid.currentIndex = index; grid.forceActiveFocus(); s.activate(cell.app) } }
        }
    }

    Text {
        anchors.centerIn: grid; width: grid.width - 200; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
        visible: Store.items.length === 0
        text: Store.loading ? "Loading apps…" : (Store.error ? Store.error : (Store.query ? "No apps found for “" + Store.query + "”" : (Store.mode === "installed" ? "Nothing installed yet. Open Discover to add apps." : "No apps to show")))
        color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
    }

    Overlay {
        id: failure
        property var app: ({})
        Glass {
            anchors.centerIn: parent
            width: 1320; height: 720
            Text {
                anchors.horizontalCenter: parent.horizontalCenter; y: 44
                text: "Installation failed"; color: Theme.text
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
            if (id === "open") { s.hide(); Shell.launch({id: app.id, name: app.name, action: {type: "app", id: app.id}}) }
            else if (id === "remove") Store.remove(app)
            else if (id === "rmsrc") Store.removeSource(app)
        }
    }
}
