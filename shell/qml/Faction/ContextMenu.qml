import QtQuick

// Long-press / Menu button actions for a tile: [{id,label,icon,danger}]
Overlay {
    id: m
    property string title: ""
    property var actions: []
    property var target: null
    signal chosen(string id, var target)
    function popup(t, acts, ttl) { target = t; actions = acts; title = ttl || ""; show(); lv.currentIndex = 0; lv.forceActiveFocus() }

    Glass {
        anchors.centerIn: parent
        width: 620; height: lv.contentHeight + titleTxt.height + 90
        Text { id: titleTxt; x: 40; y: 32; text: m.title; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold; elide: Text.ElideRight; width: parent.width - 80 }
        ListView {
            id: lv
            x: 30; y: titleTxt.y + titleTxt.height + 20
            width: parent.width - 60; height: contentHeight
            interactive: false; focus: true; spacing: 8
            model: m.actions
            keyNavigationEnabled: true
            delegate: TvButton {
                width: lv.width
                text: modelData.label; icon: modelData.icon || ""; danger: !!modelData.danger
                focus: ListView.isCurrentItem
                onClicked: { var id = modelData.id; m.hide(); m.chosen(id, m.target) }
            }
        }
    }
}
