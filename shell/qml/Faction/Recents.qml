import QtQuick

// What's open (Apple TV app switcher): double-tap Home on any remote or pad. Apps keep running
// behind Faction; Left/Right picks one, Select brings it back, Down then "Close" quits it.
// Home again or Back closes the switcher.
Overlay {
    id: rc
    z: 89
    dimOpacity: Theme.lite ? 0.9 : 0.72
    property bool captureHome: true   // Home is handled by Shell (double-tap opens, a single tap closes)
    readonly property var items: Shell.recents
    readonly property var current: lv.currentIndex >= 0 && lv.currentIndex < items.length ? items[lv.currentIndex] : null

    function popup() {
        show()
        Qt.callLater(function () { lv.currentIndex = 0; lv.forceActiveFocus() })
    }
    function choose(it) { if (!it) return; hide(); Shell.switchToApp(it.id) }
    function close(it) {
        if (!it) return
        var i = lv.currentIndex
        Shell.quitApp(it.id)
        Qt.callLater(function () {
            if (!rc.items.length) { lv.forceActiveFocus(); return }
            lv.currentIndex = Math.min(i, rc.items.length - 1)
            lv.forceActiveFocus()
        })
    }
    onOpenChanged: Shell.recentsShown(open)
    Connections { target: Shell; function onRecentsClose() { rc.hide() } }

    Column {
        anchors.centerIn: parent
        spacing: 40
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: rc.items.length ? "Open apps" : "Nothing is open"
               color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold }
        ListView {
            id: lv
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(contentWidth, 1760); height: 330
            visible: rc.items.length > 0
            orientation: ListView.Horizontal; spacing: 40; interactive: false
            highlightRangeMode: ListView.ApplyRange; preferredHighlightBegin: 0; preferredHighlightEnd: width
            model: rc.items; keyNavigationEnabled: true; focus: true
            Keys.onDownPressed: (e) => { if (rc.current) closeBtn.forceActiveFocus(); e.accepted = true }
            delegate: FocusScope {
                id: card
                width: 440; height: 330
                focus: ListView.isCurrentItem
                scale: activeFocus ? 1.06 : (ListView.isCurrentItem ? 1.0 : 0.94)
                opacity: ListView.isCurrentItem ? 1 : 0.7
                Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                transform: Press { id: pr; target: card }
                Rectangle {
                    id: art
                    width: parent.width; height: 248; radius: 30; clip: true
                    gradient: Gradient {
                        GradientStop { position: 0; color: Qt.lighter(modelData.color, 1.25) }
                        GradientStop { position: 1; color: Qt.darker(modelData.color, 1.9) }
                    }
                    Icon { anchors.centerIn: parent; size: 110; name: modelData.icon; visible: preview.status !== Image.Ready && pic.status !== Image.Ready }
                    Image {
                        id: preview
                        anchors.fill: parent
                        source: modelData.preview || ""
                        cache: false
                        fillMode: Image.PreserveAspectFit
                    }
                    Image {
                        id: pic
                        visible: preview.status !== Image.Ready
                        anchors.fill: parent; anchors.margins: 0
                        source: visible && modelData.image ? (modelData.image.indexOf("://") > 0 ? modelData.image : "file://" + modelData.image) : ""
                        fillMode: Image.PreserveAspectFit; asynchronous: true
                        sourceSize.width: 600
                    }
                }
                Rectangle { width: art.width; height: art.height; radius: 30; color: "transparent"
                            border.width: card.activeFocus ? 5 : 0; border.color: "white" }
                Text { y: 266; width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
                       text: modelData.title; color: Theme.text
                       font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold }
                Keys.onPressed: (e) => {
                    if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); rc.choose(modelData) }
                    else if (Theme.isMenu(e.key)) { e.accepted = true; if (!e.isAutoRepeat) rc.close(modelData) }
                }
                MouseArea { anchors.fill: parent; onClicked: { lv.currentIndex = index; pr.tap(); rc.choose(modelData) } }
            }
        }
        TvButton {
            id: closeBtn
            anchors.horizontalCenter: parent.horizontalCenter
            visible: rc.items.length > 0
            text: rc.current ? "Close " + rc.current.title : "Close"
            icon: "close"; danger: true; compact: false
            KeyNavigation.up: lv
            Keys.onUpPressed: (e) => { lv.forceActiveFocus(); e.accepted = true }
            onClicked: rc.close(rc.current)
        }
        Text { anchors.horizontalCenter: parent.horizontalCenter
               text: rc.items.length ? "Select to switch · Down to close an app · Back to return" : "Back to return"
               color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
    }
}
