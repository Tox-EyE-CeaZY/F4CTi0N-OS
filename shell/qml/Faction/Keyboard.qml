import QtQuick

// On-screen keyboard. D-pad grid + physical/phone typing. Bound to the Osk backend object.
Overlay {
    id: kb
    dim: false
    closeOnBack: false
    property bool modalKeys: true
    z: 90
    property string value: ""
    property bool shift: false
    property string kbLayer: "abc"            // abc | sym
    property int r: 0
    property int c: 0
    readonly property string mode: Osk.mode
    readonly property bool numeric: mode === "pin" || mode === "number"

    readonly property var layout: numeric ? [
        [k("1"), k("2"), k("3")], [k("4"), k("5"), k("6")], [k("7"), k("8"), k("9")],
        [k("⌫", "bksp", 1), k("0"), k("Done", "done", 1)]
    ] : kbLayer === "abc" ? [
        "qwertyuiop".split("").map(function (x) { return k(x) }),
        "asdfghjkl'".split("").map(function (x) { return k(x) }),
        [k("⇧", "shift", 1)].concat("zxcvbnm".split("").map(function (x) { return k(x) })).concat([k("-"), k(".")]),
        bottomRow()
    ] : [
        "1234567890".split("").map(function (x) { return k(x) }),
        "@#$%&*()_+".split("").map(function (x) { return k(x) }),
        "!?:;\"/,=~".split("").map(function (x) { return k(x) }).concat([k("⌫", "bksp", 1.4)]),
        bottomRow()
    ]
    function k(label, act, w) { return { label: label, act: act || "char", w: w || 1 } }
    function bottomRow() {
        var row = [k(kbLayer === "abc" ? "123" : "abc", "layer", 1.4)]
        if (mode === "email") row.push(k("@"))
        if (mode === "url") row.push(k("/"))
        row.push(k("space", "space", mode === "url" || mode === "email" ? 3.0 : 5.4))
        if (mode === "url" || mode === "email") row.push(k(".com", "text", 1.4))
        row.push(k("⌫", "bksp", 1.4))
        row.push(k(mode === "search" ? "Search" : "Done", "done", 1.8))
        return row
    }

    Connections {
        target: Osk
        function onChanged() {
            if (Osk.open && !kb.open) { kb.value = Osk.value; kb.r = 0; kb.c = 0; kb.kbLayer = "abc"; kb.shift = false; kb.show() }
            else if (Osk.open && kb.open && !kb.activeFocus) { Nav.raise(kb); kb.forceActiveFocus() }   // re-requested: come up and take keys back
            else if (!Osk.open && kb.open) kb.hide()
        }
    }
    function setValue(v) { value = v; Osk.edit(v) }
    // the cursor moves without moving focus, so the move tick is played here; tapping = key dip
    onRChanged: if (open) Sfx.play("move")
    onCChanged: if (open) Sfx.play("move")
    property bool tapping: false
    Timer { id: tapTimer; interval: 90; onTriggered: kb.tapping = false }
    function press(key) {
        if (!Theme.reduceMotion) { tapping = true; tapTimer.restart() }
        switch (key.act) {
        case "char": setValue(value + (shift ? key.label.toUpperCase() : key.label)); if (shift) shift = false; break
        case "text": setValue(value + key.label); break
        case "space": setValue(value + " "); break
        case "bksp": setValue(value.slice(0, -1)); break
        case "shift": shift = !shift; break
        case "layer": kbLayer = kbLayer === "abc" ? "sym" : "abc"; c = Math.min(c, layout[r].length - 1); break
        case "done": Osk.finish(value, true); break
        }
    }
    function cancel() { Osk.finish("", false) }
    // column under a given x position when moving between rows of different widths
    function colAt(row, x) {
        var acc = 0, keys = layout[row]
        for (var i = 0; i < keys.length; i++) { acc += keys[i].w; if (x < acc) return i }
        return keys.length - 1
    }
    function xOf(row, col) { var acc = 0; for (var i = 0; i < col; i++) acc += layout[row][i].w; return acc + layout[row][col].w / 2 }

    Keys.onPressed: (e) => {
        var k = e.key
        if (k === Qt.Key_Left) { c = (c - 1 + layout[r].length) % layout[r].length }
        else if (k === Qt.Key_Right) { c = (c + 1) % layout[r].length }
        else if (k === Qt.Key_Up) { if (r > 0) { var x = xOf(r, c); r--; c = colAt(r, x) } }
        else if (k === Qt.Key_Down) { if (r < layout.length - 1) { var x2 = xOf(r, c); r++; c = colAt(r, x2) } }
        else if (k === Qt.Key_Return || k === Qt.Key_Enter) {
            // physical Enter while typing on a keyboard/phone = submit; remote Select = press key
            if (e.text === "\r" && e.modifiers === Qt.NoModifier && lastWasTyping) Osk.finish(value, true)
            else press(layout[r][c])
        }
        else if (k === Qt.Key_Select) press(layout[r][c])
        else if (k === Qt.Key_Backspace) { setValue(value.slice(0, -1)); lastWasTyping = true }
        else if (k === Qt.Key_Escape || k === Qt.Key_Back) cancel()
        else if (e.text && e.text.length && e.text.charCodeAt(0) >= 32) { setValue(value + e.text); lastWasTyping = true; e.accepted = true; return }
        else return
        if (k !== Qt.Key_Backspace) lastWasTyping = false
        e.accepted = true
    }
    property bool lastWasTyping: false

    Glass {
        id: panel
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: kb.open ? 40 : -height }
        Behavior on anchors.bottomMargin { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        width: kb.numeric ? 640 : 1500
        height: keysCol.height + 190
        radius: 36

        // field
        Rectangle {
            x: 36; y: 30; width: parent.width - 72; height: 84; radius: 22
            color: Qt.rgba(1, 1, 1, 0.10); border.color: Theme.accent; border.width: 2
            Text {
                x: 26; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 52; elide: Text.ElideLeft
                text: kb.value ? (Osk.password ? "•".repeat(kb.value.length) : kb.value) + "▏" : Osk.hint
                color: kb.value ? Theme.text : Theme.textFaint
                font.family: Theme.font; font.pixelSize: Theme.h3
            }
        }
        Text {
            x: 36; y: 124
            text: kb.numeric ? "Or use the number pad on your phone" : "Typing is easier on your phone: Settings › Phone Remote"
            color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22
        }
        Column {
            id: keysCol
            x: 36; y: 164
            spacing: 10
            property real unit: kb.numeric ? (panel.width - 72 - 2 * 10) / 3 : (panel.width - 72 - 9 * 10) / 10
            Repeater {
                model: kb.layout.length
                Row {
                    id: rowItem
                    property int ri: index
                    spacing: 10
                    Repeater {
                        model: kb.layout[rowItem.ri]
                        Rectangle {
                            property bool cur: kb.r === rowItem.ri && kb.c === index
                            width: keysCol.unit * modelData.w + 10 * (modelData.w - 1)
                            height: kb.numeric ? 96 : 80
                            radius: 18
                            color: cur ? "white" : (modelData.act === "done" ? Theme.accent
                                   : (modelData.act === "shift" && kb.shift) ? Qt.rgba(1, 1, 1, 0.35) : Qt.rgba(1, 1, 1, modelData.act === "char" ? 0.12 : 0.07))
                            scale: cur ? (kb.tapping ? 0.94 : 1.08) : 1
                            z: cur ? 2 : 0
                            Behavior on scale { NumberAnimation { duration: 90 } }
                            Text {
                                anchors.centerIn: parent
                                text: modelData.act === "char" && kb.shift ? modelData.label.toUpperCase() : modelData.label
                                color: parent.cur ? "#0b0f1d" : Theme.text
                                font.family: Theme.font; font.pixelSize: modelData.label.length > 1 ? Theme.small : Theme.h3; font.weight: Font.Medium
                            }
                            MouseArea { anchors.fill: parent; onClicked: { kb.r = rowItem.ri; kb.c = index; kb.press(modelData) } }
                        }
                    }
                }
            }
        }
    }
}
