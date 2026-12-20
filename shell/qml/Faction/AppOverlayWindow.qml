import QtQuick
import QtQuick.Window

// Menus asked for while an app is showing (Input -> Switch to, hold Home -> quick menu, Home -> the
// Back to Faction / Quit sidebar). Under gamescope this transparent window is an overlay (STEAM_OVERLAY,
// the same mechanism as Steam's in-game overlay): it is drawn on top of the running app and takes the
// remote only while a menu is open, so the app stays on screen behind the menu instead of being sent
// behind Faction. Shell.showAppOverlay sets the X properties; app.py tags the window once at start.
Window {
    id: ow
    objectName: "appOverlay"
    flags: Qt.FramelessWindowHint
    color: "transparent"
    x: 0; y: 0
    width: Launch.windowed ? Launch.width : Screen.width
    height: Launch.windowed ? Launch.height : Screen.height
    title: "Faction overlay"
    property alias stage: stage
    readonly property bool busy: quick.open || switcher.open || sidebar.open

    function showQuick() { _up(); quick.show() }
    function showSwitcher() { _up(); switcher.popup() }
    function showSidebar(acts) { _up(); sidebar.popup(acts) }
    // quiet: leave the app where it is (the recents switcher is about to bring Faction forward)
    function closeAll(quiet) { if (quiet) sidebar.chosen = true; sidebar.hide(); quick.hide(); switcher.hide() }

    function _up() {
        hideLater.stop()
        if (!visible) {
            Shell.showAppOverlay(true)          // opaque + input focus in gamescope, then map
            visibility = Launch.windowed ? Window.Windowed : Window.FullScreen
        }
        requestActivate()
    }
    // after the last menu's fade-out: give the keys back to the app and unmap
    onBusyChanged: if (busy) hideLater.stop(); else hideLater.restart()
    Timer {
        id: hideLater
        interval: Theme.normal + 60
        onTriggered: if (!ow.busy && ow.visible) { Shell.showAppOverlay(false); ow.visible = false }
    }

    // same 1080p logical stage as the shell, scaled to the output
    Item {
        id: stage
        width: 1920; height: 1080
        anchors.centerIn: parent
        scale: Math.min(ow.width / 1920, ow.height / 1080)
        FocusScope {
            anchors.fill: parent
            focus: true
            GameOverlay { id: sidebar }
            QuickMenu { id: quick; overApp: true }
            ModeSwitcher { id: switcher }
        }
    }
}
