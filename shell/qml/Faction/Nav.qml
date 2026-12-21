pragma Singleton
import QtQuick

// Overlay stack + focus restore + cross-component requests.
// The newest overlay is always drawn on top and always owns the remote: push() lifts it above
// everything already open (each overlay's own z is only its minimum), and guardFocus() hands the
// keys back to the top one if a panel buried under it grabs focus.
QtObject {
    id: nav
    property var stack: []
    property Window window
    // toasts (95), the launch splash (98) and the safe-mode hint (99) stay above every overlay
    readonly property real ceiling: 94
    signal request(string what, var arg)       // handled by Main.qml: "qr", "pairing", "quick", "page", ...

    function _lift(ov) {
        if (ov.baseZ < 0) ov.baseZ = ov.z
        var z = ov.baseZ
        for (var i = 0; i < stack.length; i++)
            if (stack[i] !== ov) z = Math.max(z, stack[i].z + 0.1)
        ov.z = Math.min(z, ceiling)
    }
    function push(ov) {
        ov.restoreFocus = window ? window.activeFocusItem : null
        _lift(ov)
        var s = stack.slice()
        s.push(ov)
        stack = s
        ov.open = true
        ov.forceActiveFocus()
    }
    // an overlay that's already open but buried (e.g. the quick menu asked for again): bring it up
    function raise(ov) {
        var i = stack.indexOf(ov)
        if (i < 0 || i === stack.length - 1) return
        _lift(ov)
        var s = stack.slice()
        s.splice(i, 1)
        s.push(ov)
        stack = s
        ov.forceActiveFocus()
    }
    function pop(ov) {
        var i = stack.indexOf(ov)
        if (i < 0) { ov.open = false; return }
        var wasTop = i === stack.length - 1
        var s = stack.slice()
        s.splice(i, 1)
        stack = s
        ov.open = false
        // whatever was going to return focus into the closed panel returns it where that panel would have
        for (var j = 0; j < s.length; j++)
            if (s[j].restoreFocus && contains(ov, s[j].restoreFocus)) s[j].restoreFocus = ov.restoreFocus
        if (!wasTop && !(window && contains(ov, window.activeFocusItem))) return   // the one above keeps the keys
        var f = ov.restoreFocus
        if (f && f.visible !== false && (!s.length || contains(s[s.length - 1], f))) f.forceActiveFocus()
        else if (s.length) s[s.length - 1].forceActiveFocus()
        else if (f && f.visible !== false) f.forceActiveFocus()
    }
    function contains(ov, item) {
        for (var p = item; p; p = p.parent) if (p === ov) return true
        return false
    }
    // called whenever the window's focus moves: a panel under the top one must not take the remote
    function guardFocus() {
        var t = top()
        if (!t || !window || !t.open) return
        var f = window.activeFocusItem
        if (!f || contains(t, f)) return
        if (t.modalKeys) { t.forceActiveFocus(); return }   // e.g. the keyboard: nothing else may hold the remote
        for (var i = 0; i < stack.length - 1; i++)
            if (contains(stack[i], f)) { t.forceActiveFocus(); return }
    }
    function top() { return stack.length ? stack[stack.length - 1] : null }
    function go(what, arg) { request(what, arg === undefined ? null : arg) }
}
