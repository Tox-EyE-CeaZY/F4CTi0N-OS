import QtQuick

// Customize buttons for one remote/controller: pick a function, press the button you want for it.
// Backed by org.faction.Input ListActions / Bindings / StartLearn (+ Learned, Unbound signals).
Overlay {
    id: rs
    z: 70
    dimOpacity: 0.86
    closeOnBack: false
    property string device: ""
    function start(id) { device = id; Devices.loadRemap(id); show(); Qt.callLater(function () { lv.currentIndex = 0; lv.forceActiveFocus() }) }
    onClosed: if (Devices.learn.active) Devices.cancelLearn()

    Keys.onPressed: (e) => {
        if (Theme.isBack(e.key)) {
            if (Devices.learn.active) Devices.cancelLearn(); else rs.hide()
            e.accepted = true
        }
    }
    Glass {
        anchors.centerIn: parent
        width: 1160; height: 900; radius: 48
        Column {
            x: 56; y: 44; width: parent.width - 112; spacing: 8
            Text { text: "Customize buttons"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h2; font.weight: Font.Bold }
            Text { width: parent.width; elide: Text.ElideRight
                   text: Devices.remap.name + (Devices.learn.active ? "  ·  press the button you want on this device (Back to cancel)" : "  ·  pick a function, then press a button")
                   color: Devices.learn.active ? Theme.warn : Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
        }
        ListView {
            id: lv
            x: 40; y: 150; width: parent.width - 80; height: parent.height - 150 - 120
            clip: true; spacing: 8; model: Devices.remap.rows || []
            keyNavigationEnabled: true; focus: true
            delegate: SettingRow {
                width: lv.width
                focus: ListView.isCurrentItem
                label: modelData.label
                detail: modelData.system ? "Works on top of Steam and the desktop" : ""
                value: Devices.learn.active && Devices.learn.action === modelData.action ? "Press a button…"
                     : (modelData.buttons || (modelData.action === "none" ? "" : "Unassigned"))
                onClicked: Devices.startLearn(modelData.action, rs.device)
            }
        }
        Row {
            x: 56; anchors { bottom: parent.bottom; bottomMargin: 36 } spacing: 16
            TvButton { text: "Reset to defaults"; icon: "refresh"; onClicked: { Devices.resetDevice(rs.device); Devices.loadRemap(rs.device) } }
            TvButton { text: "Done"; primary: true; onClicked: rs.hide() }
        }
    }
}
