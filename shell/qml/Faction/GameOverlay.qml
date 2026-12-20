import QtQuick

// Guide while a game runs (gamescope): no desktop/close buttons, only "Back to Faction" / "Quit".
Overlay {
    id: go
    z: 88
    property var actions: []
    property bool chosen: false
    function popup(acts) { actions = acts; chosen = false; show(); Qt.callLater(function () { lv.currentIndex = 0; lv.forceActiveFocus() }) }
    Glass {
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; leftMargin: go.open ? 0 : -width }
        Behavior on anchors.leftMargin { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        width: 620; radius: 0
        Column {
            x: 60; y: 120; spacing: 30
            Text { text: Theme.brand; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }
            ListView {
                id: lv; width: 500; height: contentHeight; spacing: 14; interactive: false
                model: go.actions; keyNavigationEnabled: true; focus: true
                delegate: TvButton { width: 500; text: modelData.label; icon: modelData.id === "quit" ? "close" : "home"
                                     danger: modelData.id === "quit"; focus: ListView.isCurrentItem
                                     onClicked: { go.chosen = true; go.hide(); Shell.gameAction(modelData.id) } }
            }
        }
    }
    // Back out of the overlay without picking: the game comes back to the front.
    onClosed: { if (!chosen) Shell.gameAction("resume") }
}
