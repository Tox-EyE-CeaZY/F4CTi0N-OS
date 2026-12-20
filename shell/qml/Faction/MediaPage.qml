import QtQuick

// Sources (USB/Downloads) + type filter + grid of files.
FocusScope {
    id: page
    signal upOut()
    property var filters: [{k: "all", l: "All"}, {k: "video", l: "Videos"}, {k: "audio", l: "Music"}, {k: "image", l: "Photos"}]

    Text { x: Theme.margin; y: 150; text: "Media"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }

    // sources column
    ListView {
        id: sources
        x: Theme.margin; y: 250
        width: 420; height: parent.height - y - 60
        spacing: 10
        model: [{id: "", label: "Everything", icon: "folder"}].concat(Media.volumes.map(function (v) {
            return {id: v.id, label: v.label, icon: v.removable ? "usb" : "download", removable: v.removable, readOnly: !!v.read_only} }))
        focus: true
        keyNavigationEnabled: true
        delegate: FocusScope {
            id: srcRow
            width: sources.width; height: 84
            property bool cur: ListView.isCurrentItem
            transform: Press { id: srcPress; target: srcRow; depth: 0.95 }
            Rectangle {
                anchors.fill: parent; radius: 20
                color: parent.activeFocus ? "white" : (Media.volume === modelData.id ? Qt.rgba(1, 1, 1, 0.14) : "transparent")
            }
            Row {
                x: 22; anchors.verticalCenter: parent.verticalCenter; spacing: 16
                Icon { name: modelData.icon; size: 34; anchors.verticalCenter: parent.verticalCenter
                       dark: parent.parent.activeFocus }
                Text { text: modelData.label; anchors.verticalCenter: parent.verticalCenter; width: modelData.readOnly ? 190 : 300; elide: Text.ElideRight
                       color: parent.parent.activeFocus ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.Medium }
                Rectangle { visible: !!modelData.readOnly; anchors.verticalCenter: parent.verticalCenter; width: 100; height: 34; radius: 17
                            color: parent.parent.activeFocus ? "#f4d27a" : Qt.rgba(0.98, 0.75, 0.14, 0.25)
                    Text { anchors.centerIn: parent; text: "Read-only"; font.family: Theme.font; font.pixelSize: 19; font.weight: Font.DemiBold
                           color: parent.parent.parent.activeFocus ? "#3a2a00" : Theme.warn } }
            }
            Keys.onPressed: (e) => {
                if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; srcPress.tap(); Media.query(Media.kind, modelData.id); chips.forceActiveFocus(); e.accepted = true }
                else if (Theme.isMenu(e.key) && modelData.removable) { Media.eject(modelData.id); e.accepted = true }
            }
            MouseArea { anchors.fill: parent; onClicked: { srcPress.tap(); Media.query(Media.kind, modelData.id) } }
        }
        onCurrentIndexChanged: if (activeFocus && model[currentIndex]) Media.query(Media.kind, model[currentIndex].id)
        Keys.onRightPressed: chips.forceActiveFocus()
        Keys.onUpPressed: (e) => { if (currentIndex === 0) page.upOut(); else decrementCurrentIndex() }
    }
    Text {
        x: Theme.margin; y: parent.height - 60
        text: "Menu on a USB drive: safely remove"
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22
    }

    // filter chips
    ListView {
        id: chips
        x: Theme.margin + 470; y: 250
        width: 900; height: 72
        orientation: ListView.Horizontal; spacing: 14
        model: page.filters
        keyNavigationEnabled: true
        currentIndex: Math.max(0, page.filters.map(function (f) { return f.k }).indexOf(Media.kind))
        delegate: TvButton { compact: true; text: modelData.l; primary: Media.kind === modelData.k; focus: ListView.isCurrentItem
                             onClicked: Media.query(modelData.k, Media.volume) }
        onCurrentIndexChanged: if (activeFocus) Media.query(page.filters[currentIndex].k, Media.volume)
        Keys.onLeftPressed: (e) => { if (currentIndex === 0) sources.forceActiveFocus(); else decrementCurrentIndex() }
        Keys.onDownPressed: grid.forceActiveFocus()
        Keys.onUpPressed: page.upOut()
    }

    GridView {
        id: grid
        x: Theme.margin + 460; y: 350
        width: parent.width - x - Theme.margin + 20; height: parent.height - y
        cellWidth: 420 + 34; cellHeight: 236 + 110
        model: Media.items
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 20; preferredHighlightEnd: height - 360
        delegate: FocusScope {   // FocusScope: the Card inside must get the key focus (Select, highlight)
            width: grid.cellWidth; height: grid.cellHeight
            Card {
                x: 10; y: 14
                style: "wide"; focus: true
                item: ({ title: modelData.title, subtitle: modelData.kind === "image" ? "Photo" : Theme.duration(modelData.duration),
                         thumb: modelData.thumb, image: modelData.kind === "image" ? modelData.path : "", path: modelData.path,
                         kind: modelData.kind, color: modelData.kind === "audio" ? "#a65bff" : modelData.kind === "image" ? "#25c7a8" : "#3d7bff",
                         icon: modelData.thumb || modelData.kind === "image" ? "" : (modelData.kind === "audio" ? "music" : "video"),
                         action: { type: "media" } })
                onActivated: (it) => Shell.launch(it)
            }
        }
        Keys.onUpPressed: (e) => { if (currentIndex < Math.floor(width / cellWidth)) chips.forceActiveFocus(); else moveCurrentIndexUp() }
        Keys.onLeftPressed: (e) => { if (currentIndex % Math.floor(width / cellWidth) === 0) sources.forceActiveFocus(); else moveCurrentIndexLeft() }
    }
    Text {
        visible: Media.items.length === 0
        x: grid.x + 10; y: grid.y + 20
        text: Media.volumes.length ? "Nothing here yet." : "Plug in a USB drive. Videos, music and photos show up automatically."
        color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
        width: grid.width - 40; wrapMode: Text.WordWrap
    }
    function focusContent() { sources.forceActiveFocus() }
}
