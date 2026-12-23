import QtQuick

// Top-right notifications + install progress. Never takes focus.
Item {
    id: t
    anchors.fill: parent
    z: 999          // above every overlay, the launch splash and the safe-mode hint; only the boot splash and screen-off cover are higher
    property var items: []
    property bool showJobs: true     // install progress; off in the over-app window (the shell already shows it)
    readonly property bool active: items.length > 0
    function push(title, body, icon) {
        var a = items.slice(); a.push({title: title, body: body, icon: icon || "info", id: Date.now() + Math.random()})
        if (a.length > 3) a.shift()
        items = a
    }
    function drop(id) { items = items.filter(function (x) { return x.id !== id }) }
    Column {
        anchors { right: parent.right; rightMargin: Theme.margin - 30; top: parent.top; topMargin: 130 }
        spacing: 14
        Repeater {
            model: t.showJobs ? Prompts.jobs : []
            Glass {
                width: 560; height: 110; radius: 24
                Column { x: 24; y: 18; width: parent.width - 48; spacing: 10
                    Text { text: "Installing " + modelData.name; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold }
                    Rectangle { width: parent.width; height: 8; radius: 4; color: Qt.rgba(1, 1, 1, 0.2)
                        Rectangle { width: parent.width * modelData.percent / 100; height: 8; radius: 4; color: Theme.accent
                                    Behavior on width { NumberAnimation { duration: Theme.normal } } } } }
            }
        }
        Repeater {
            model: t.items
            Glass {
                id: toast
                width: 560; height: Math.max(100, tcol.height + 36); radius: 24
                opacity: 0
                Component.onCompleted: appear.start()
                NumberAnimation on opacity { id: appear; running: false; to: 1; duration: Theme.normal }
                Timer { running: true; interval: 5000; onTriggered: t.drop(modelData.id) }
                Row {
                    x: 22; anchors.verticalCenter: parent.verticalCenter; spacing: 18
                    Rectangle { width: 56; height: 56; radius: 18; color: modelData.icon === "warning" ? Theme.bad : Theme.accent
                        anchors.verticalCenter: parent.verticalCenter
                        Icon { anchors.centerIn: parent; size: 32
                               name: ["usb","media","download","warning","check","wifi","phone","gamepad","remote","keyboard","power","desktop","user","info","browser","bell"].indexOf(modelData.icon) >= 0 ? modelData.icon
                                     : (modelData.icon === "gamepad" ? "gamepad" : "info") } }
                    Column { id: tcol; width: 440; anchors.verticalCenter: parent.verticalCenter
                        Text { text: modelData.title; width: parent.width; elide: Text.ElideRight; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold }
                        Text { text: modelData.body; visible: !!modelData.body; width: parent.width; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                               color: Theme.textDim; font.family: Theme.font; font.pixelSize: 22 } }
                }
            }
        }
    }
}
