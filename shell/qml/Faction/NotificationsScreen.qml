import QtQuick

// Past notifications (bell in the top bar, "Notifications" in the quick menu).
// OK on a row dismisses it; "Clear all" empties the list. Back closes.
Overlay {
    id: ns
    z: 70
    readonly property var knownIcons: ["usb","media","download","warning","check","wifi","phone","gamepad","remote","keyboard","power","desktop","user","info","browser","bell"]
    onOpenChanged: if (open) {
        Notifs.refresh()
        Notifs.markAllRead()
        Qt.callLater(function () { (list.count > 0 ? list : closeBtn).forceActiveFocus() })
    }
    Glass {
        anchors.centerIn: parent
        width: 1100; height: 820
        Item {
            anchors { fill: parent; margins: 40 }
            Text {
                id: head
                text: "Notifications"
                color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
            }
            Row {
                id: btns
                anchors { right: parent.right; verticalCenter: head.verticalCenter }
                spacing: 16
                TvButton { id: clearBtn; text: "Clear all"; icon: "trash"; visible: list.count > 0
                           onClicked: { Notifs.clearAll(); closeBtn.forceActiveFocus() }
                           KeyNavigation.right: closeBtn; KeyNavigation.down: list }
                TvButton { id: closeBtn; text: "Done"; onClicked: ns.hide()
                           KeyNavigation.left: clearBtn; KeyNavigation.down: list }
            }
            ListView {
                id: list
                anchors { left: parent.left; right: parent.right; top: head.bottom; topMargin: 100; bottom: parent.bottom }
                clip: true; spacing: 12
                model: Notifs.items
                keyNavigationEnabled: true
                highlightMoveDuration: Theme.fast
                Keys.onUpPressed: (e) => { if (currentIndex === 0) { (clearBtn.visible ? clearBtn : closeBtn).forceActiveFocus() } else decrementCurrentIndex() }
                Keys.onPressed: (e) => {
                    if (Theme.isSelect(e.key) && count > 0) {
                        e.accepted = true; if (e.isAutoRepeat) return
                        var i = currentIndex
                        Notifs.dismiss(model[i].id)
                        currentIndex = Math.min(i, count - 1)
                    }
                }
                delegate: Item {
                    id: row
                    width: list.width; height: Math.max(96, rcol.height + 32)
                    readonly property bool cur: ListView.isCurrentItem && list.activeFocus
                    Rectangle { anchors.fill: parent; radius: 24
                                color: row.cur ? "white" : Qt.rgba(1, 1, 1, 0.08) }
                    Rectangle { visible: !modelData.read; width: 14; height: 14; radius: 7; color: Theme.accent
                                x: 14; anchors.verticalCenter: parent.verticalCenter }
                    Row {
                        x: 40; anchors.verticalCenter: parent.verticalCenter; spacing: 18
                        Rectangle { width: 56; height: 56; radius: 18; color: modelData.icon === "warning" ? Theme.bad : Theme.accent
                                    anchors.verticalCenter: parent.verticalCenter
                            Icon { anchors.centerIn: parent; size: 32
                                   name: ns.knownIcons.indexOf(modelData.icon) >= 0 ? modelData.icon : "info" } }
                        Column {
                            id: rcol; width: row.width - 40 - 56 - 18 - 170; anchors.verticalCenter: parent.verticalCenter
                            Text { width: parent.width; elide: Text.ElideRight
                                   text: modelData.title + (modelData.count > 1 ? "  ×" + modelData.count : "")
                                   color: row.cur ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold }
                            Text { visible: !!modelData.body; width: parent.width; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                                   text: modelData.body
                                   color: row.cur ? "#33384a" : Theme.textDim; font.family: Theme.font; font.pixelSize: 22 }
                        }
                    }
                    Text { anchors { right: parent.right; rightMargin: 26; verticalCenter: parent.verticalCenter }
                           text: row.cur ? "OK to dismiss" : modelData.when
                           color: row.cur ? "#33384a" : Theme.textFaint; font.family: Theme.font; font.pixelSize: 20 }
                    MouseArea { anchors.fill: parent; onClicked: { list.currentIndex = index; Notifs.dismiss(modelData.id) } }
                }
            }
            Text {
                anchors.centerIn: list; visible: list.count === 0
                text: "No notifications"
                color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
            }
        }
    }
}
