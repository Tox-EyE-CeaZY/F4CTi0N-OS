import QtQuick
import QtQuick.Effects

// Now Playing: full-screen player for music (and controls for a video playing in mpv).
// Back closes it and the music keeps playing; the top bar shows it and Select there reopens this.
Overlay {
    id: np
    z: 70
    dim: false
    readonly property bool isVideo: Player.kind === "video" || Player.kind === "web"
    onOpenChanged: if (open) Qt.callLater(function () { playBtn.forceActiveFocus() })
    // nothing left to show (stopped / the video closed): get out of the way
    Timer { interval: 300; running: np.open && !Player.active; onTriggered: np.hide() }

    function clock(s) {
        s = Math.max(0, Math.floor(s || 0))
        var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60
        return (h ? h + ":" + (m < 10 ? "0" : "") : "") + m + ":" + (sec < 10 ? "0" : "") + sec
    }

    // ---- backdrop: the art, blurred and darkened ----
    Rectangle { anchors.fill: parent; anchors.margins: -1200; color: "#05070f" }   // bleeds past the scaled stage
    Image {
        id: bgArt
        anchors.fill: parent
        visible: !Theme.lite && status === Image.Ready
        source: Player.art ? (Player.art.indexOf("/") === 0 ? "file://" + Player.art : Player.art) : ""
        fillMode: Image.PreserveAspectCrop
        sourceSize: Qt.size(320, 180)
        asynchronous: true
        layer.enabled: visible
        layer.effect: MultiEffect { blurEnabled: true; blur: 1.0; blurMax: 64; saturation: 0.2; brightness: -0.35 }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0.02, 0.03, 0.07, bgArt.visible ? 0.35 : 0) }
            GradientStop { position: 0.55; color: Qt.rgba(Theme.accent.r * 0.25, Theme.accent.g * 0.25, Theme.accent.b * 0.35, bgArt.visible ? 0.55 : 0.9) }
            GradientStop { position: 1; color: Qt.rgba(0.01, 0.02, 0.05, 0.95) }
        }
    }

    // ---- art ----
    ArtFrame {
        id: art
        x: 170; y: 190
        width: 600; height: np.isVideo ? 338 : 600
        radius: 32
        source: Player.art
        color: Theme.accent
        glyph: np.isVideo ? "video" : "music"
        scale: Player.playing ? 1 : 0.94
        Behavior on scale { NumberAnimation { duration: Theme.slow; easing.type: Easing.OutBack } }
    }

    // ---- text ----
    Column {
        x: 860; y: 230
        width: 1920 - x - 170
        spacing: 14
        Row {
            spacing: 14
            EqBars { playing: Player.playing; barHeight: 24; anchors.verticalCenter: parent.verticalCenter }
            Text {
                text: np.isVideo ? "PLAYING VIDEO" : (Player.playing ? "NOW PLAYING" : "PAUSED")
                color: Theme.textDim; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.Bold; font.letterSpacing: 3
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Text {
            width: parent.width
            text: Player.title
            color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.hero; font.weight: Font.Bold
            wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight; lineHeight: 0.95
        }
        Text {
            width: parent.width; visible: text !== ""
            text: Player.artist
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Medium; elide: Text.ElideRight
        }
        Text {
            width: parent.width; visible: text !== ""
            text: Player.album
            color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small; elide: Text.ElideRight
        }
    }

    // ---- progress (focus it and Left/Right seeks 10 s) ----
    FocusScope {
        id: progress
        x: 860; y: 600
        width: 1920 - x - 170; height: 70
        readonly property real frac: Player.duration > 0 ? Math.min(1, Player.position / Player.duration) : 0
        Rectangle {
            id: track
            y: 14; width: parent.width; height: progress.activeFocus ? 14 : 8; radius: height / 2
            anchors.verticalCenter: undefined
            color: Qt.rgba(1, 1, 1, 0.18)
            Behavior on height { NumberAnimation { duration: Theme.fast } }
            Rectangle { width: parent.width * progress.frac; height: parent.height; radius: parent.radius; color: progress.activeFocus ? "white" : Theme.accent }
            Rectangle {
                visible: progress.activeFocus
                width: 28; height: 28; radius: 14; color: "white"
                x: parent.width * progress.frac - 14; anchors.verticalCenter: parent.verticalCenter
            }
        }
        Text { x: 0; y: 36; text: np.clock(Player.position); color: Theme.textDim; font.family: Theme.font; font.pixelSize: 24; font.features: {"tnum": 1} }
        Text { anchors.right: parent.right; y: 36; text: Player.duration > 0 ? "-" + np.clock(Player.duration - Player.position) : ""
               color: Theme.textDim; font.family: Theme.font; font.pixelSize: 24; font.features: {"tnum": 1} }
        Keys.onLeftPressed: Player.seek(-10)
        Keys.onRightPressed: Player.seek(10)
        Keys.onDownPressed: playBtn.forceActiveFocus()
        Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (!e.isAutoRepeat) Player.toggle() } }
        MouseArea { anchors.fill: parent; onClicked: (m) => { progress.forceActiveFocus(); if (Player.duration) Player.seekTo(Player.duration * m.x / width) } }
    }

    // ---- controls ---- (KeyNavigation skips the hidden shuffle/repeat while a video plays)
    Row {
        id: controls
        x: 860; y: 720
        spacing: 30
        MediaButton { id: shuffleBtn; icon: "shuffle"; lit: Player.shuffle; visible: !np.isVideo; anchors.verticalCenter: parent.verticalCenter
                      KeyNavigation.right: prevBtn; onClicked: Player.toggleShuffle() }
        MediaButton { id: prevBtn; icon: np.isVideo ? "back" : "prev"; anchors.verticalCenter: parent.verticalCenter
                      KeyNavigation.left: shuffleBtn; KeyNavigation.right: playBtn
                      onClicked: np.isVideo ? Player.seek(-10) : Player.prev() }
        MediaButton { id: playBtn; icon: Player.playing ? "pause" : "play"; big: true; size: 120; focus: true
                      KeyNavigation.left: prevBtn; KeyNavigation.right: nextBtn
                      onClicked: Player.toggle() }
        MediaButton { id: nextBtn; icon: "next"; anchors.verticalCenter: parent.verticalCenter
                      opacity: np.isVideo || Player.hasNext ? 1 : 0.4
                      KeyNavigation.left: playBtn; KeyNavigation.right: repeatBtn
                      onClicked: np.isVideo ? Player.seek(10) : Player.next() }
        MediaButton { id: repeatBtn; icon: Player.repeat === "one" ? "repeat-one" : "repeat"; lit: Player.repeat !== "off"; visible: !np.isVideo
                      anchors.verticalCenter: parent.verticalCenter
                      KeyNavigation.left: nextBtn; KeyNavigation.right: stopBtn; onClicked: Player.cycleRepeat() }
        MediaButton { id: stopBtn; icon: "stop"; anchors.verticalCenter: parent.verticalCenter
                      KeyNavigation.left: repeatBtn
                      onClicked: { Player.stop(); np.hide() } }
        Keys.onUpPressed: progress.forceActiveFocus()
        Keys.onDownPressed: if (upNext.count > 0) upNext.forceActiveFocus()
    }

    // ---- up next ----
    Text {
        visible: upNext.count > 0
        x: 170; y: 870
        text: "Up next"
        color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold
    }
    ListView {
        id: upNext
        x: 170; y: 912
        width: 1920 - 2 * 170; height: 110
        orientation: ListView.Horizontal; spacing: 18
        clip: true
        model: np.isVideo ? [] : Player.queue.slice(Player.index + 1).map(function (it, n) { return {it: it, at: Player.index + 1 + n} })
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange; preferredHighlightBegin: 0; preferredHighlightEnd: width - 420
        delegate: FocusScope {
            id: nx
            width: 400; height: 96
            focus: ListView.isCurrentItem
            transform: Press { id: nxPress; target: nx }
            Rectangle { anchors.fill: parent; radius: 22; color: nx.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.08) }
            ArtFrame { x: 12; y: 12; width: 72; height: 72; radius: 14; source: modelData.it.thumb || ""; color: Theme.accent; glyph: "music" }
            Text {
                x: 100; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 116
                text: modelData.it.title || ""; elide: Text.ElideRight
                color: nx.activeFocus ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: 26; font.weight: Font.DemiBold
            }
            Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; nxPress.tap(); Player.jump(modelData.at); playBtn.forceActiveFocus() } }
            MouseArea { anchors.fill: parent; onClicked: { nxPress.tap(); Player.jump(modelData.at) } }
        }
        Keys.onUpPressed: playBtn.forceActiveFocus()
    }

    Text {
        anchors { right: parent.right; rightMargin: 170; top: parent.top; topMargin: 80 }
        text: "Back: keep playing in the background"
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22
    }
}
