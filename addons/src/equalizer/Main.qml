import QtQuick
import QtQuick.Window

// Equalizer: top row (switch, presets, leveling) and ten band sliders. Arrow keys, Enter and
// Esc/Back work with every F4CTi0N remote and controller.
Window {
    id: win
    visible: true
    visibility: Window.FullScreen
    width: 1920; height: 1080
    color: "#0b0d1a"
    title: "Equalizer"

    readonly property real k: Math.min(width / 1920, height / 1080)
    readonly property color accent: "#7c5cff"
    readonly property color text: "#f4f6fb"
    readonly property color dim: "#9aa3b8"

    function dbText(v) { return (v > 0 ? "+" : "") + Math.round(v) + " dB" }

    Rectangle {   // soft glow behind everything
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Vertical
            GradientStop { position: 0; color: "#1b1845" }
            GradientStop { position: 1; color: "#0b0d1a" }
        }
    }

    Item {
        id: page
        anchors.fill: parent
        anchors.margins: 96 * win.k

        Column {
            id: header
            spacing: 8 * win.k
            Text { text: "Equalizer"; color: win.text; font.pixelSize: 64 * win.k; font.weight: Font.DemiBold }
            Text {
                text: Eq.available ? "Shapes the sound of everything on this TV: apps, shows and games."
                                   : "This needs a newer F4CTi0N update. Open Settings > Updates, then try again."
                color: Eq.available ? win.dim : "#ffb3c0"; font.pixelSize: 28 * win.k
            }
        }

        // ---------------- top row ----------------
        FocusScope {
            id: topRow
            anchors.top: header.bottom; anchors.topMargin: 48 * win.k
            width: parent.width; height: 84 * win.k
            focus: true
            Keys.onDownPressed: bands.forceActiveFocus()
            Keys.onEscapePressed: Qt.quit()
            Keys.onBackPressed: Qt.quit()

            Row {
                id: chips
                spacing: 14 * win.k
                property int cur: 0
                readonly property var items: [{id: "_onoff"}].concat(Eq.presets).concat([{id: "_level"}])

                Repeater {
                    id: chipRep
                    model: chips.items
                    delegate: Rectangle {
                        required property var modelData
                        required property int index
                        readonly property bool focused: topRow.activeFocus && chips.cur === index
                        readonly property bool selected: modelData.id === "_onoff" ? Eq.enabled
                                                       : modelData.id === "_level" ? Eq.leveling !== "off"
                                                       : (Eq.enabled && Eq.preset === modelData.id)
                        height: 84 * win.k; radius: height / 2
                        width: label.implicitWidth + 44 * win.k
                        color: focused ? "white" : (selected ? Qt.rgba(0.49, 0.36, 1, 0.45) : Qt.rgba(1, 1, 1, 0.08))
                        border.width: selected && !focused ? 2 : 0; border.color: win.accent
                        scale: focused ? 1.06 : 1
                        Behavior on scale { NumberAnimation { duration: 120 } }
                        Text {
                            id: label
                            anchors.centerIn: parent
                            text: modelData.id === "_onoff" ? (Eq.enabled ? "Equalizer On" : "Equalizer Off")
                                : modelData.id === "_level" ? "Leveling: " + ({normal: "On", night: "Night", off: "Off"})[Eq.leveling]
                                : modelData.name
                            color: parent.focused ? "#0b0f1d" : win.text
                            font.pixelSize: 26 * win.k; font.weight: Font.Medium
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: { chips.cur = index; topRow.forceActiveFocus(); topRow.activate() }
                        }
                    }
                }
            }
            function activate() {
                const it = chips.items[chips.cur]
                if (!Eq.available) return
                if (it.id === "_onoff") Eq.toggle()
                else if (it.id === "_level") Eq.cycleLeveling()
                else Eq.usePreset(it.id)
            }
            Keys.onLeftPressed: chips.cur = Math.max(0, chips.cur - 1)
            Keys.onRightPressed: chips.cur = Math.min(chips.items.length - 1, chips.cur + 1)
            Keys.onReturnPressed: activate()
            Keys.onEnterPressed: activate()
        }

        // ---------------- bands ----------------
        FocusScope {
            id: bands
            anchors.top: topRow.bottom; anchors.topMargin: 64 * win.k
            anchors.bottom: hint.top; anchors.bottomMargin: 40 * win.k
            width: parent.width
            property int cur: 5
            opacity: Eq.enabled ? 1 : 0.45
            Behavior on opacity { NumberAnimation { duration: 160 } }

            function nudge(d) { if (Eq.available) Eq.setGain(cur, Eq.gains[cur] + d) }
            Keys.onLeftPressed: cur = Math.max(0, cur - 1)
            Keys.onRightPressed: cur = Math.min(9, cur + 1)
            Keys.onUpPressed: nudge(1)
            Keys.onDownPressed: nudge(-1)
            Keys.onReturnPressed: if (Eq.available) Eq.setGain(cur, 0)
            Keys.onEnterPressed: if (Eq.available) Eq.setGain(cur, 0)
            Keys.onEscapePressed: topRow.forceActiveFocus()
            Keys.onBackPressed: topRow.forceActiveFocus()

            Rectangle {   // 0 dB line
                x: 0; width: parent.width; height: 2
                y: track.y0 + track.h / 2; color: Qt.rgba(1, 1, 1, 0.12)
            }
            QtObject { id: track; readonly property real y0: 60 * win.k; readonly property real h: bands.height - 140 * win.k }

            Row {
                anchors.fill: parent
                Repeater {
                    model: 10
                    delegate: Item {
                        id: band
                        required property int index
                        readonly property real gain: Eq.gains[index] || 0
                        readonly property bool focused: bands.activeFocus && bands.cur === index
                        width: bands.width / 10; height: bands.height

                        Text {   // value
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 0; text: win.dbText(band.gain)
                            color: band.focused ? win.text : win.dim; font.pixelSize: 28 * win.k
                            font.weight: band.focused ? Font.DemiBold : Font.Normal
                        }
                        Rectangle {   // track
                            id: rail
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: track.y0; height: track.h; width: 14 * win.k; radius: width / 2
                            color: Qt.rgba(1, 1, 1, band.focused ? 0.22 : 0.1)
                        }
                        Rectangle {   // fill from 0 dB to the knob
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: rail.width; radius: width / 2; color: win.accent
                            readonly property real mid: track.y0 + track.h / 2
                            readonly property real ky: track.y0 + track.h * (1 - (band.gain + 12) / 24)
                            y: Math.min(mid, ky); height: Math.abs(ky - mid)
                        }
                        Rectangle {   // knob
                            width: (band.focused ? 64 : 48) * win.k; height: width; radius: width / 2
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: track.y0 + track.h * (1 - (band.gain + 12) / 24) - height / 2
                            color: "white"
                            border.width: band.focused ? 6 * win.k : 0; border.color: win.accent
                            Behavior on y { NumberAnimation { duration: 90 } }
                            Behavior on width { NumberAnimation { duration: 120 } }
                        }
                        Text {   // frequency
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            text: Eq.freqs[band.index] + " Hz"
                            color: band.focused ? win.text : win.dim; font.pixelSize: 26 * win.k
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: (m) => {
                                bands.cur = band.index; bands.forceActiveFocus()
                                const t = 1 - (m.y - track.y0) / track.h
                                if (Eq.available) Eq.setGain(band.index, Math.max(-12, Math.min(12, t * 24 - 12)))
                            }
                        }
                    }
                }
            }
        }

        Text {
            id: hint
            anchors.bottom: parent.bottom
            color: win.dim; font.pixelSize: 26 * win.k
            text: bands.activeFocus ? "Left/Right: band   ·   Up/Down: adjust   ·   OK: reset band   ·   Back: presets"
                                    : "OK: choose   ·   Down: adjust the bands yourself   ·   Back: close"
        }
    }
}
