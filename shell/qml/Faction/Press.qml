import QtQuick

// Press feedback as a transform, so it never fights an item's own focus-scale Behavior.
//   transform: Press { id: pr; target: tile }
// Select held down -> pr.down() (dip), released -> pr.up() (spring back). One-shot actions -> pr.tap().
Scale {
    id: p
    property Item target: null
    property real depth: 0.9
    property real k: 1
    origin.x: target ? target.width / 2 : 0
    origin.y: target ? target.height / 2 : 0
    xScale: k
    yScale: k

    function down() { if (Theme.reduceMotion) return; upAnim.stop(); tapAnim.stop(); downAnim.restart() }
    function up() { downAnim.stop(); tapAnim.stop(); if (Theme.reduceMotion) { k = 1; return } upAnim.restart() }
    function tap() { if (Theme.reduceMotion) return; downAnim.stop(); upAnim.stop(); tapAnim.restart() }

    property NumberAnimation downAnim: NumberAnimation { target: p; property: "k"; to: p.depth; duration: 80; easing.type: Easing.OutQuad }
    property NumberAnimation upAnim: NumberAnimation { target: p; property: "k"; to: 1; duration: 260; easing.type: Easing.OutBack; easing.overshoot: 2.4 }
    property SequentialAnimation tapAnim: SequentialAnimation {
        NumberAnimation { target: p; property: "k"; to: p.depth; duration: 70; easing.type: Easing.OutQuad }
        NumberAnimation { target: p; property: "k"; to: 1; duration: 240; easing.type: Easing.OutBack; easing.overshoot: 2.4 }
    }
}
