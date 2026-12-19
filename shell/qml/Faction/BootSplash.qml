import QtQuick
import QtQuick.Effects

// Boot handoff (image/plymouth/SPEC.md): continue plymouth's wing spin exactly,
// then merge into the logo and shrink into the top-bar logo slot.
Item {
    id: boot
    anchors.fill: parent
    z: 1000
    property bool ready: false               // set when Home/picker data is in
    property point logoTarget: Qt.point(140, 78)   // top-bar logo centre (canvas coords)
    property real logoTargetScale: 0.28
    property string assetDir: "file:///usr/share/plymouth/themes/faction/"
    property bool useSystemAssets: false
    readonly property bool done: phase === "done"
    property string phase: "spin"            // spin -> merge -> word -> hold -> fly -> done
    signal revealed()                         // Home panels may slide in now
    signal handoff()                          // first frame mapped: quit plymouth

    function asset(n) { return useSystemAssets ? assetDir + n : Qt.resolvedUrl("boot/" + n) }

    property real t: 0                        // seconds since mapping
    property real angleA: 300 * t
    property real angleB: angleA + 180 + 40 * Math.sin(2 * Math.PI * t / 1.4)
    property real mergeA: 0
    property real mergeB: 0
    property real pull: 0

    property real minEnd: 0.6
    property bool canMerge: ready && t >= minEnd

    Rectangle { id: bgfill; anchors.fill: parent; color: "#060810" }

    FrameAnimation {
        id: clock
        running: boot.phase === "spin"
        onTriggered: boot.t += frameTime
    }
    onCanMergeChanged: if (canMerge && phase === "spin") startMerge()

    function nearestForward(cur, rest) {
        var a = rest
        while (a < cur) a += 360
        if (a - cur < 120) a += 360           // keep a short glide, never snap backwards
        return a
    }
    function startMerge() {
        phase = "merge"
        mergeA = angleA; mergeB = angleB
        mergeAnim.toA = nearestForward(angleA, 270)
        mergeAnim.toB = nearestForward(angleB, 270)   // wing-b is drawn at the bottom: 270 puts it on the right
        mergeAnim.start()
    }

    Item {
        id: emblem
        x: 960 - 104; y: 480 - 104
        width: 208; height: 208
        transformOrigin: Item.Center
        Image {
            id: wa
            source: boot.asset("wing-a.png")
            width: 208; height: 208
            x: boot.pull * 10
            rotation: boot.phase === "spin" ? boot.angleA : boot.mergeA
            smooth: true; antialiasing: true
        }
        Image {
            id: wb
            source: boot.asset("wing-b.png")
            width: 208; height: 208
            x: -boot.pull * 10
            rotation: boot.phase === "spin" ? boot.angleB : boot.mergeB
            smooth: true; antialiasing: true
        }
    }
    Image {
        id: word
        source: boot.asset("wordmark.png")
        x: 960 - width / 2
        y: 620 + 12 * (1 - opacity)
        opacity: 0
    }

    ParallelAnimation {
        id: mergeAnim
        property real toA: 270
        property real toB: 90
        NumberAnimation { target: boot; property: "mergeA"; to: mergeAnim.toA; duration: 700; easing.type: Easing.OutBack }
        NumberAnimation { target: boot; property: "mergeB"; to: mergeAnim.toB; duration: 700; easing.type: Easing.OutBack }
        NumberAnimation { target: boot; property: "pull"; from: 0; to: 1; duration: 700; easing.type: Easing.OutCubic }
        onFinished: { boot.phase = "word"; wordAnim.start() }
    }
    SequentialAnimation {
        id: wordAnim
        NumberAnimation { target: word; property: "opacity"; to: 1; duration: 300; easing.type: Easing.OutCubic }
        PauseAnimation { duration: 250 }
        ScriptAction { script: { boot.phase = "fly"; boot.revealed() } }
        ParallelAnimation {
            NumberAnimation { target: emblem; property: "x"; to: boot.logoTarget.x - 104; duration: 400; easing.type: Easing.InOutCubic }
            NumberAnimation { target: emblem; property: "y"; to: boot.logoTarget.y - 104; duration: 400; easing.type: Easing.InOutCubic }
            NumberAnimation { target: emblem; property: "scale"; to: boot.logoTargetScale; duration: 400; easing.type: Easing.InOutCubic }
            NumberAnimation { target: word; property: "opacity"; to: 0; duration: 220 }
            NumberAnimation { target: bgfill; property: "opacity"; to: 0; duration: 400; easing.type: Easing.InCubic }
        }
        NumberAnimation { target: emblem; property: "opacity"; to: 0; duration: 160 }
        ScriptAction { script: boot.phase = "done" }
    }

    // skip everything (dev screenshots, reduce-motion)
    function finishNow() {
        clock.running = false
        mergeAnim.stop(); wordAnim.stop()
        phase = "done"
        revealed()
    }
    visible: phase !== "done"
    Component.onCompleted: Qt.callLater(boot.handoff)
}
