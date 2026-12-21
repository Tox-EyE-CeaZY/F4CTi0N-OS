import QtQuick

// Little "now playing" equalizer: bounces while playing, flat when paused.
Row {
    id: eq
    property bool playing: false
    property color color: Theme.accent
    property int barHeight: 26
    spacing: 4
    height: barHeight
    Repeater {
        model: 3
        Rectangle {
            id: bar
            width: 5; radius: 2.5; color: eq.color
            anchors.bottom: parent.bottom
            height: eq.barHeight * 0.3
            SequentialAnimation on height {
                running: eq.playing && Theme.ambient; loops: Animation.Infinite
                NumberAnimation { to: eq.barHeight * [0.95, 0.6, 0.8][index]; duration: [380, 300, 450][index]; easing.type: Easing.InOutSine }
                NumberAnimation { to: eq.barHeight * [0.35, 0.9, 0.3][index]; duration: [420, 340, 360][index]; easing.type: Easing.InOutSine }
            }
            states: State { when: !eq.playing || !Theme.ambient
                            PropertyChanges { target: bar; height: eq.barHeight * (eq.playing ? [0.8, 0.55, 0.7][index] : 0.3) } }
        }
    }
}
