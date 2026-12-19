import QtQuick

Overlay {
    id: q
    z: 75
    onOpenChanged: if (open) { Remote.refresh(); Qt.callLater(function () { closeBtn.forceActiveFocus() }) }
    Glass {
        anchors.centerIn: parent
        width: 1300; height: 640
        Row {
            anchors.centerIn: parent; spacing: 70
            Rectangle {
                width: 460; height: 460; radius: 32; color: "white"
                Image { anchors.fill: parent; anchors.margins: 24; source: Remote.info.qr || ""; smooth: false; fillMode: Image.PreserveAspectFit }
                Text { anchors.centerIn: parent; visible: !Remote.info.qr; text: Remote.info.error ? "Phone remote unavailable" : "Loading…"
                       color: "#333"; font.family: Theme.font; font.pixelSize: 26 }
            }
            Column {
                width: 620; spacing: 22; anchors.verticalCenter: parent.verticalCenter
                Text { text: "Scan to control this TV"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold; width: parent.width; wrapMode: Text.WordWrap }
                Repeater {
                    model: ["Touchpad, buttons and volume", "Type with your phone keyboard, anywhere", "Send an app from GitHub to install"]
                    Row { spacing: 14
                        Icon { name: "check"; size: 32 }
                        Text { text: modelData; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body } }
                }
                Text { text: Remote.info.url || ""; color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22; width: parent.width; wrapMode: Text.WrapAnywhere }
                Text { text: Remote.clients.length ? Remote.clients.length + " phone(s) connected" : ""; color: Theme.good; font.family: Theme.font; font.pixelSize: Theme.small }
                TvButton { id: closeBtn; text: "Done"; onClicked: q.hide() }
            }
        }
    }
}
