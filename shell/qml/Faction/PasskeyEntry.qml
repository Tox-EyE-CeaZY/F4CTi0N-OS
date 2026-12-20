import QtQuick

// Xbox-style passkey: 6 inputs from whatever is in your hand.
//  controller: A B X Y LB RB and d-pad (raw buttons via org.faction.Input.Button), shown as glyphs
//  remote: d-pad + Select on the number pad, or number keys; phone: number pad (arrives as typed digits)
FocusScope {
    id: pk
    property string title: "Enter your passkey"
    property string subtitle: ""
    property bool allowSkip: false
    property bool confirmMode: false          // creating: enter twice
    property int length: 6
    property var tokens: []
    property bool controller: false           // switched on by the first raw controller button
    property int cursor: 4                    // numpad index ("5")
    property string error: ""
    property var firstPass: null
    signal entered(var tokens)
    signal cancelled()
    signal skipped()
    width: 1100; height: 760

    function reset(msg) { tokens = []; error = msg || ""; if (msg) shake.restart() }
    function add(tok) {
        if (tokens.length >= length) return
        var t = tokens.slice(); t.push(tok); tokens = t
        error = ""
        if (t.length === length) Qt.callLater(complete)
    }
    function complete() {
        if (confirmMode) {
            if (!firstPass) { firstPass = tokens; tokens = []; subtitle = "Enter it once more to confirm"; return }
            if (firstPass.join(" ") !== tokens.join(" ")) { firstPass = null; subtitle = ""; reset("Those didn’t match. Start again."); return }
        }
        entered(tokens)
    }
    onCursorChanged: if (activeFocus) Sfx.play("move")
    property bool tapping: false
    Timer { id: tapTimer; interval: 90; onTriggered: pk.tapping = false }
    function backspace() { if (tokens.length) { var t = tokens.slice(); t.pop(); tokens = t } }

    // Raw controller buttons. Keys that the same press also produced are dropped (see pending).
    Connections {
        target: Shell
        function onButton(name, device) {
            if (!pk.visible || !pk.activeFocus) return
            if (name === "select" || name === "start") { pendingKey.stop(); if (name === "select") pk.cancelled(); return }
            if (["a", "b", "x", "y", "lb", "rb", "up", "down", "left", "right"].indexOf(name) < 0) return
            pendingKey.stop()
            pk.controller = true
            pk.add(name)
        }
    }
    // Remote keys wait 90 ms: a controller press arrives both as a key and as Button(); Button wins.
    Timer { id: pendingKey; interval: 90; property int key: 0; property string text: ""; onTriggered: pk.handleKey(key, text) }
    function handleKey(k, text) {
        if (/^[0-9]$/.test(text)) { add(text); return }
        if (controller) return
        if (k === Qt.Key_Left) cursor = cursor % 3 === 0 ? cursor + 2 : cursor - 1
        else if (k === Qt.Key_Right) cursor = cursor % 3 === 2 ? cursor - 2 : cursor + 1
        else if (k === Qt.Key_Up) cursor = cursor >= 3 ? cursor - 3 : cursor + 9
        else if (k === Qt.Key_Down) cursor = cursor + 3 <= 11 ? cursor + 3 : cursor % 3
        else if (Theme.isSelect(k)) pressPad(pad[cursor])
        else if (k === Qt.Key_Backspace) backspace()
        else if (k === Qt.Key_Escape || k === Qt.Key_Back) pk.cancelled()
    }
    readonly property var pad: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "✓"]
    function pressPad(v) { if (!Theme.reduceMotion) { tapping = true; tapTimer.restart() }; pressPadNow(v) }
    function pressPadNow(v) { if (v === "⌫") backspace(); else if (v === "✓") { if (tokens.length === length) complete() } else add(v) }
    Keys.onPressed: (e) => {
        if (e.isAutoRepeat) { e.accepted = true; return }
        pendingKey.key = e.key; pendingKey.text = e.text; pendingKey.restart()
        e.accepted = true
    }

    Column {
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 26
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: pk.title; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: pk.error || pk.subtitle || (pk.controller ? "Press 6 buttons: A B X Y, bumpers or the d-pad" : "Use your controller buttons, the number pad, or your phone")
               color: pk.error ? "#ffb3c0" : Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body }
        Row {
            id: slots
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 18
            SequentialAnimation on x { id: shake; running: false
                NumberAnimation { to: 20; duration: 50 } NumberAnimation { to: -20; duration: 50 }
                NumberAnimation { to: 12; duration: 50 } NumberAnimation { to: 0; duration: 50 } }
            Repeater {
                model: pk.length
                Rectangle {
                    property string tok: pk.tokens[index] || ""
                    width: 120; height: 120; radius: 60
                    color: tok ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(1, 1, 1, 0.06)
                    border.width: index === pk.tokens.length ? 3 : 1.5
                    border.color: index === pk.tokens.length ? Theme.accent : Theme.glassStroke
                    scale: tok ? 1 : 0.92
                    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutBack } }
                    Rectangle {   // glyph
                        visible: tok !== ""
                        anchors.centerIn: parent
                        width: ["a", "b", "x", "y"].indexOf(tok) >= 0 ? 76 : (tok === "lb" || tok === "rb" ? 86 : 70)
                        height: ["a", "b", "x", "y"].indexOf(tok) >= 0 ? 76 : (tok === "lb" || tok === "rb" ? 52 : 70)
                        radius: tok === "lb" || tok === "rb" ? 14 : width / 2
                        color: ({a: "#16a34a", b: "#dc2626", x: "#2563eb", y: "#ca8a04"})[tok] || "transparent"
                        Text {
                            anchors.centerIn: parent
                            text: ({up: "↑", down: "↓", left: "←", right: "→", lb: "LB", rb: "RB"})[tok] || (pk.confirmMode || /[0-9]/.test(tok) ? (/[0-9]/.test(tok) ? "•" : tok.toUpperCase()) : tok.toUpperCase())
                            color: "white"; font.family: Theme.font; font.pixelSize: tok.length > 1 ? 30 : 46; font.weight: Font.Bold
                        }
                    }
                }
            }
        }
        // remote number pad (hidden once a controller is used)
        Grid {
            visible: !pk.controller
            anchors.horizontalCenter: parent.horizontalCenter
            columns: 3; spacing: 14
            Repeater {
                model: pk.pad
                Rectangle {
                    width: 130; height: 84; radius: 22
                    property bool cur: pk.cursor === index && pk.activeFocus
                    color: cur ? "white" : Qt.rgba(1, 1, 1, 0.09)
                    scale: cur ? (pk.tapping ? 0.94 : 1.08) : 1
                    Behavior on scale { NumberAnimation { duration: 90 } }
                    Text { anchors.centerIn: parent; text: modelData; color: parent.cur ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.DemiBold }
                    MouseArea { anchors.fill: parent; onClicked: { pk.cursor = index; pk.pressPad(modelData) } }
                }
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: pk.controller ? "View button: cancel" + (pk.allowSkip ? "" : "") : (pk.allowSkip ? "Back: skip" : "Back: cancel")
            color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22
        }
    }
}
