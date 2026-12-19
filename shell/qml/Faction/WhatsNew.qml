import QtQuick

// After an OS update: once per profile (Changelog.unseen).
Overlay {
    id: wn
    z: 65
    property var entries: []
    function maybeShow() {
        entries = Changelog.unseen
        if (entries.length) show()
    }
    onOpenChanged: if (open) Qt.callLater(function () { ok.forceActiveFocus() })
    onClosed: Changelog.markSeen()
    Glass {
        anchors.centerIn: parent
        width: 1100; height: Math.min(860, col.height + 110)
        Column {
            id: col; x: 56; y: 50; width: parent.width - 112; spacing: 18
            Row { spacing: 18
                Icon { name: "sparkle"; size: 56; anchors.verticalCenter: parent.verticalCenter }
                Text { text: "What’s new in " + Theme.brand + " " + (wn.entries[0] ? wn.entries[0].version : "")
                       color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold } }
            Repeater {
                model: wn.entries.length ? wn.entries[0].items : []
                Row { spacing: 18; width: col.width
                    Rectangle { width: 130; height: 44; radius: 22; anchors.verticalCenter: parent.verticalCenter
                        color: modelData.type === "new" ? Theme.accent : modelData.type === "fixed" ? "#0f766e" : "#1d4ed8"
                        Text { anchors.centerIn: parent; text: ({new: "New", improved: "Improved", fixed: "Fixed"})[modelData.type] || modelData.type
                               color: "white"; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.Bold } }
                    Text { text: modelData.text; width: col.width - 150; wrapMode: Text.WordWrap; anchors.verticalCenter: parent.verticalCenter
                           color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body } }
            }
            Text { text: "You can turn this off in Settings › Updates."; color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22 }
            TvButton { id: ok; text: "Got it"; primary: true; onClicked: wn.hide() }
        }
    }
}
