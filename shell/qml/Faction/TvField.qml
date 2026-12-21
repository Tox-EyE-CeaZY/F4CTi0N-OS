import QtQuick

// Text field for a TV: Select opens the on-screen keyboard (phones get it too).
FocusScope {
    id: f
    property string text: ""
    property bool centered: false
    property string hint: ""
    property string mode: "text"         // text|search|url|email|number|password|pin
    readonly property string token: "field-" + Math.random().toString(36).slice(2)
    signal accepted(string text)
    width: 700; height: 88
    activeFocusOnTab: true
    Rectangle {
        anchors.fill: parent; radius: 22
        color: Qt.rgba(1, 1, 1, f.activeFocus ? 0.18 : 0.08)
        border.width: f.activeFocus ? 3 : 1.5
        border.color: f.activeFocus ? Theme.accent : Qt.rgba(1, 1, 1, 0.18)
    }
    Text {
        horizontalAlignment: f.centered ? Text.AlignHCenter : Text.AlignLeft
        x: 28; anchors.verticalCenter: parent.verticalCenter
        width: parent.width - 56; elide: Text.ElideRight
        text: f.text ? (f.mode === "password" || f.mode === "pin" ? "•".repeat(f.text.length) : f.text) : f.hint
        color: f.text ? Theme.text : Theme.textFaint
        font.family: Theme.font; font.pixelSize: Theme.body
    }
    function edit() { Osk.request(f.hint, f.text, f.token, f.mode) }
    Connections {
        target: Osk
        function onDone(token, text, ok) { if (token === f.token && ok) { f.text = text; f.accepted(text) } }
    }
    Keys.onPressed: (e) => {
        if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; f.edit(); e.accepted = true }
        else if (e.text && e.text.length === 1 && e.text.charCodeAt(0) >= 32) { Osk.request(f.hint, f.text + e.text, f.token, f.mode); e.accepted = true }
    }
    MouseArea { anchors.fill: parent; onClicked: { f.forceActiveFocus(); f.edit() } }
}
