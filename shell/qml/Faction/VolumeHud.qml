import QtQuick

// Volume HUD: a glass capsule that slides in at the top right when a remote's volume button is
// pressed, wherever you are (shell, an app, a game). Never takes focus. Shown in the shell window,
// or in AppOverlayWindow when an app is in front (Shell.volumeHud tells Main.qml which).
Item {
    id: hud
    property bool shown: false
    readonly property int level: Volume.level
    readonly property bool muted: Volume.muted
    readonly property bool silent: muted || level === 0
    width: 520; height: 104
    anchors { top: parent.top; right: parent.right; topMargin: 56; rightMargin: Theme.margin - 24 }
    z: 999
    enabled: false                      // never grabs the remote or the mouse

    function poke() {
        shown = true
        hideTimer.restart()
        bump.restart()
    }
    Timer { id: hideTimer; interval: 2200; onTriggered: hud.shown = false }

    opacity: shown ? 1 : 0
    visible: opacity > 0.01
    Behavior on opacity { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
    transform: Translate {
        x: hud.shown ? 0 : 60
        Behavior on x { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
    }

    // backing so nothing under the capsule (clock, avatar, a bright frame) shows through
    Rectangle { anchors.fill: capsule; radius: height / 2; color: Theme.bg0; opacity: 0.7; scale: capsule.scale }
    Glass {
        id: capsule
        anchors.fill: parent
        radius: height / 2
        eatClicks: false
        live: false                     // solid: it sits over the top bar and over bright video
        tint: 1.4
        // a small press-in on every step, like the button itself was pushed
        SequentialAnimation on scale {
            id: bump
            running: false
            NumberAnimation { to: 1.035; duration: Theme.fast / 2; easing.type: Easing.OutQuad }
            NumberAnimation { to: 1.0; duration: Theme.fast; easing.type: Easing.OutBack }
        }

        Icon {
            id: icon
            x: 34; anchors.verticalCenter: parent.verticalCenter
            size: 44
            name: hud.silent ? "volume-mute" : (hud.level < 50 ? "volume-low" : "volume")
            opacity: hud.silent ? 0.7 : 1
        }

        // track + accent fill with a soft glow
        Item {
            id: track
            anchors { left: icon.right; leftMargin: 26; right: num.left; rightMargin: 24; verticalCenter: parent.verticalCenter }
            height: 14
            Rectangle { anchors.fill: parent; radius: height / 2; color: Qt.rgba(1, 1, 1, 0.16) }
            Rectangle {
                id: glow
                anchors.verticalCenter: parent.verticalCenter
                x: -4; height: parent.height + 14; radius: height / 2
                width: fill.width > 0 ? fill.width + 8 : 0
                color: Theme.accent
                opacity: hud.muted ? 0 : 0.28
            }
            Rectangle {
                id: fill
                height: parent.height; radius: height / 2
                width: Math.max(hud.level > 0 ? height : 0, parent.width * hud.level / 100)
                Behavior on width { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                opacity: hud.muted ? 0.32 : 1
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Qt.lighter(Theme.accent, 1.15) }
                    GradientStop { position: 1; color: "white" }
                }
            }
        }

        Text {
            id: num
            anchors { right: parent.right; rightMargin: 38; verticalCenter: parent.verticalCenter }
            width: 84; horizontalAlignment: Text.AlignRight
            text: hud.muted ? "Muted" : hud.level
            color: hud.muted ? Theme.textDim : Theme.text
            font.family: Theme.font; font.pixelSize: hud.muted ? Theme.small : Theme.h3
            font.weight: Font.DemiBold
        }
    }
}
