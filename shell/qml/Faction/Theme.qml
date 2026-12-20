pragma Singleton
import QtQuick

// Design tokens. 1920x1080 logical canvas; Main.qml scales it to the output.
QtObject {
    id: t
    // set by Main.qml from the backend
    property bool lite: false
    property bool reduceMotion: false
    property color accent: "#7c5cff"

    readonly property string brand: "F4CTi0N"
    readonly property string brandPlain: "Faction"

    // color
    readonly property color bg0: "#05070f"
    readonly property color bg1: "#0d1328"
    readonly property color bg2: "#1a1240"
    readonly property color text: "#ffffff"
    readonly property color textDim: "#b9c1dc"
    readonly property color textFaint: "#7f88a8"
    readonly property color good: "#34d399"
    readonly property color warn: "#fbbf24"
    readonly property color bad: "#f43f5e"
    readonly property color glassTint: Qt.rgba(1, 1, 1, lite ? 0.13 : 0.08)
    readonly property color glassStroke: Qt.rgba(1, 1, 1, 0.20)
    readonly property color glassFill: lite ? Qt.rgba(0.11, 0.13, 0.22, 0.92) : Qt.rgba(0.06, 0.07, 0.14, 0.35)

    // metrics
    readonly property int margin: 96          // title-safe area
    readonly property int gap: 28
    readonly property int radius: 26
    readonly property int radiusSmall: 16
    readonly property real focusScale: 1.08

    // type (10-foot: nothing below 28 px except tertiary labels)
    readonly property string font: "Inter"
    readonly property int hero: 76
    readonly property int h1: 56
    readonly property int h2: 42
    readonly property int h3: 34
    readonly property int body: 30
    readonly property int small: 26

    // motion
    readonly property int fast: reduceMotion ? 0 : 140
    readonly property int normal: reduceMotion ? 0 : 240
    readonly property int slow: reduceMotion ? 0 : 420
    readonly property bool ambient: !lite && !reduceMotion

    function icon(name) { return Qt.resolvedUrl("icons/" + name + ".svg") }
    // Built-in avatars by name; a picture (file:// URL) is used as is.
    function isPicture(name) { return !!name && String(name).indexOf("file:") === 0 }
    function avatar(name) { return isPicture(name) ? name : Qt.resolvedUrl("avatars/" + (name || "fox") + ".svg") }

    function isSelect(k) { return k === Qt.Key_Return || k === Qt.Key_Enter || k === Qt.Key_Select }
    function isBack(k) { return k === Qt.Key_Escape || k === Qt.Key_Back || k === Qt.Key_Backspace }
    function isHome(k) { return k === Qt.Key_HomePage || k === Qt.Key_Home }
    function isMenu(k) { return k === Qt.Key_Menu || k === Qt.Key_Context1 }

    function duration(sec) {
        if (!sec) return ""
        var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60)
        return h > 0 ? h + "h " + m + "m" : m + " min"
    }
}
