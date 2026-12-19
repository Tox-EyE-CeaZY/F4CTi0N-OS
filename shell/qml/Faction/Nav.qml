pragma Singleton
import QtQuick

// Overlay stack + focus restore + cross-component requests.
QtObject {
    id: nav
    property var stack: []
    property Window window
    signal request(string what, var arg)       // handled by Main.qml: "qr", "pairing", "quick", "page", ...

    function push(ov) {
        var s = stack.slice()
        ov.restoreFocus = window ? window.activeFocusItem : null
        s.push(ov)
        stack = s
        ov.open = true
        ov.forceActiveFocus()
    }
    function pop(ov) {
        var i = stack.indexOf(ov)
        if (i < 0) { ov.open = false; return }
        var s = stack.slice()
        s.splice(i, 1)
        stack = s
        ov.open = false
        var f = ov.restoreFocus
        if (f && f.visible !== false) f.forceActiveFocus()
        else if (s.length) s[s.length - 1].forceActiveFocus()
    }
    function top() { return stack.length ? stack[stack.length - 1] : null }
    function go(what, arg) { request(what, arg === undefined ? null : arg) }
}
