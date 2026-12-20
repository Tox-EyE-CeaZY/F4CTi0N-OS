import QtQuick

// Customize buttons for one remote/controller.
//  List: pick a function, then press the button you want for it. Tap = normal press; hold the
//        button about a second = that function only on a long press. The list keeps its place.
//  Sweep ("Set up all buttons"): walks through every common function in one go. Press the button
//        for each; hold for a long press; tap a button you already set (or wait) to skip.
// Backed by org.faction.Input ListActions / Bindings / StartLearn / StartLearnSkipping
// (+ Learned, LearnSkipped, Unbound signals).
Overlay {
    id: rs
    z: 70
    dimOpacity: 0.86
    closeOnBack: false
    property string device: ""
    property int keep: 0                 // list row to come back to after the rows reload
    // sweep state
    property bool sweeping: false
    property bool sweepDone: false
    property var steps: []
    property int step: 0
    property var sweepCodes: []          // buttons set (tap) during this sweep: tapping one skips
    property int setCount: 0
    property int skipCount: 0
    property string lastResult: ""
    readonly property int stepSeconds: 12
    property int secsLeft: stepSeconds

    function start(id) {
        device = id; keep = 0; sweeping = false; sweepDone = false
        Devices.loadRemap(id); show()
        Qt.callLater(function () { lv.currentIndex = 0; lv.forceActiveFocus() })
    }
    function startSweep(id) {
        if (id && id !== device) { device = id; Devices.loadRemap(id) }
        if (!open) show()
        steps = []; step = 0; sweepCodes = []; setCount = 0; skipCount = 0; lastResult = ""
        sweepDone = false; sweeping = true
        Qt.callLater(function () { stopBtn.forceActiveFocus() })
        sweepWait.restart()
    }
    function _beginStep() {
        if (step >= steps.length) { _finishSweep(); return }
        secsLeft = stepSeconds
        stepTimer.restart()
        Devices.startSweepLearn(steps[step].action, device, sweepCodes)
    }
    // the next step starts at once, so the remote stays in learn mode the whole sweep and a
    // press between steps can't land on the screen behind it
    function _next() { step += 1; _beginStep() }
    function skipStep() {
        if (!sweeping || sweepDone) return
        skipCount += 1
        lastResult = steps[step].label + ": skipped"
        _next()
    }
    function _finishSweep() {
        stepTimer.stop()
        if (Devices.learn.active) Devices.cancelLearn()
        sweepDone = true
        Qt.callLater(function () { doneBtn.forceActiveFocus() })
    }
    function stopSweep() {
        stepTimer.stop(); sweepWait.stop()
        if (Devices.learn.active) Devices.cancelLearn()
        sweeping = false; sweepDone = false
        Devices.loadRemap(device)
        Qt.callLater(function () { lv.forceActiveFocus() })
    }
    function _pretty(code) {
        var c = String(code)
        if (c.indexOf("scan:") === 0) return "IR " + c.substring(5)
        c = c.replace(/^(KEY_|BTN_)/, "").replace(/_/g, " ")
        return c.charAt(0) + c.substring(1).toLowerCase()
    }

    onClosed: { stepTimer.stop(); sweepWait.stop(); sweeping = false
                if (Devices.learn.active) Devices.cancelLearn() }

    // the steps come from the device's rows, which may still be loading when the sweep starts
    Timer { id: sweepWait; interval: 100; repeat: true
            onTriggered: { var s = Devices.remap.sweep || []
                           if (Devices.remap.device === rs.device && s.length) { stop(); rs.steps = s; rs._beginStep() } } }
    Timer { id: stepTimer; interval: 1000; repeat: true
            onTriggered: { rs.secsLeft -= 1; if (rs.secsLeft <= 0) rs.skipStep() } }

    Connections {
        target: Devices
        function onLearned(action, dev, code, hold) {
            if (!rs.sweeping || rs.sweepDone || dev !== rs.device || !rs.steps.length
                    || action !== rs.steps[rs.step].action) return
            stepTimer.stop()
            rs.setCount += 1
            if (!hold && rs.sweepCodes.indexOf(code) < 0) rs.sweepCodes = rs.sweepCodes.concat([code])
            rs.lastResult = rs.steps[rs.step].label + " → " + (hold ? "hold " : "") + rs._pretty(code)
            rs._next()
        }
        function onLearnSkipped(action, dev, code) {
            if (rs.sweeping && !rs.sweepDone && dev === rs.device) rs.skipStep()
        }
    }

    Keys.onPressed: (e) => {
        if (Theme.isBack(e.key)) {
            if (rs.sweeping) rs.stopSweep()
            else if (Devices.learn.active) Devices.cancelLearn()
            else rs.hide()
            e.accepted = true
        }
    }
    Glass {
        anchors.centerIn: parent
        width: 1160; height: 900; radius: 48
        Column {
            x: 56; y: 44; width: parent.width - 112; spacing: 8
            Text { text: rs.sweeping ? "Set up all buttons" : "Customize buttons"
                   color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h2; font.weight: Font.Bold }
            Text { width: parent.width; elide: Text.ElideRight; visible: !rs.sweeping
                   text: Devices.remap.name + (Devices.learn.active
                         ? "  ·  press the button (hold it for a long press) · Back to cancel"
                         : "  ·  pick a function, then press a button")
                   color: Devices.learn.active ? Theme.warn : Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
            Text { width: parent.width; elide: Text.ElideRight; visible: rs.sweeping
                   text: Devices.remap.name + (rs.sweepDone ? "" : rs.steps.length ? "  ·  step " + (rs.step + 1) + " of " + rs.steps.length : "")
                   color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
        }

        // ---------------------------------------------------------------- list
        ListView {
            id: lv
            visible: !rs.sweeping
            x: 40; y: 150; width: parent.width - 80; height: parent.height - 150 - 140
            clip: true; spacing: 8; model: Devices.remap.rows || []
            keyNavigationEnabled: true; focus: !rs.sweeping
            highlightMoveDuration: 0
            // the rows reload after every button learned: come back to the same row
            onCountChanged: Qt.callLater(restore)
            onModelChanged: Qt.callLater(restore)
            function restore() {
                if (count === 0 || rs.sweeping) return
                currentIndex = Math.max(0, Math.min(rs.keep, count - 1))
                positionViewAtIndex(currentIndex, ListView.Contain)
            }
            Keys.priority: Keys.AfterItem       // only keys the list didn't use: leave at either end
            Keys.onPressed: (e) => {
                if ((e.key === Qt.Key_Down && currentIndex === count - 1) || (e.key === Qt.Key_Up && currentIndex === 0)) {
                    sweepBtn.forceActiveFocus(); e.accepted = true
                }
            }
            delegate: SettingRow {
                width: lv.width
                focus: ListView.isCurrentItem
                label: modelData.label
                detail: modelData.system ? "Works on top of Steam and the desktop" : ""
                value: Devices.learn.active && Devices.learn.action === modelData.action ? "Press or hold a button…"
                     : (modelData.buttons || (modelData.action === "none" ? "" : "Unassigned"))
                onClicked: { rs.keep = index; Devices.startLearn(modelData.action, rs.device) }
            }
        }
        Row {
            visible: !rs.sweeping
            x: 56; anchors { bottom: parent.bottom; bottomMargin: 36 } spacing: 16
            TvButton { id: sweepBtn; text: "Set up all buttons"; icon: "remote"; primary: true
                       KeyNavigation.right: resetBtn
                       Keys.onUpPressed: lv.forceActiveFocus()
                       Keys.onDownPressed: lv.forceActiveFocus()
                       onClicked: rs.startSweep("") }
            TvButton { id: resetBtn; text: "Reset to defaults"; icon: "refresh"
                       KeyNavigation.left: sweepBtn; KeyNavigation.right: closeBtn
                       Keys.onUpPressed: lv.forceActiveFocus()
                       onClicked: { Devices.resetDevice(rs.device); Devices.loadRemap(rs.device) } }
            TvButton { id: closeBtn; text: "Done"; KeyNavigation.left: resetBtn
                       Keys.onUpPressed: lv.forceActiveFocus()
                       onClicked: rs.hide() }
        }

        // ---------------------------------------------------------------- sweep
        Column {
            visible: rs.sweeping
            x: 56; y: 190; width: parent.width - 112; spacing: 22
            Text { visible: !rs.sweepDone; text: rs.steps.length ? "Press the button for" : "Getting ready…"
                   color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body }
            Text { visible: !rs.sweepDone && rs.steps.length > 0
                   width: parent.width; elide: Text.ElideRight
                   text: rs.steps.length ? rs.steps[Math.min(rs.step, rs.steps.length - 1)].label : ""
                   color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }
            Text { visible: rs.sweepDone; text: "All done"
                   color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold }
            Text { visible: rs.sweepDone; width: parent.width; wrapMode: Text.WordWrap
                   text: rs.setCount + (rs.setCount === 1 ? " button" : " buttons") + " set, " + rs.skipCount + " skipped. "
                         + "You can change any of them in the list."
                   color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body }
            Column {
                visible: !rs.sweepDone && rs.steps.length > 0; spacing: 10; width: parent.width
                Text { width: parent.width; wrapMode: Text.WordWrap; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
                       text: "Tap it for a normal press, or hold it for about a second to use it only when held." }
                Text { width: parent.width; wrapMode: Text.WordWrap; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
                       text: "No button for this? Tap one you already set" + (rs.sweepCodes.length ? "" : " (from the next step on)")
                             + ", or wait. Skipping in " + rs.secsLeft + " s." }
                Rectangle {   // countdown bar
                    width: parent.width; height: 8; radius: 4; color: Qt.rgba(1, 1, 1, 0.12)
                    Rectangle { height: parent.height; radius: 4; color: Theme.accent
                                width: parent.width * rs.secsLeft / rs.stepSeconds
                                Behavior on width { NumberAnimation { duration: 900 } } }
                }
            }
            Text { visible: rs.lastResult !== ""; text: rs.lastResult; width: parent.width; elide: Text.ElideRight
                   color: rs.lastResult.indexOf("skipped") >= 0 ? Theme.textFaint : Theme.good
                   font.family: Theme.font; font.pixelSize: Theme.body }
        }
        Row {
            visible: rs.sweeping
            x: 56; anchors { bottom: parent.bottom; bottomMargin: 36 } spacing: 16
            TvButton { id: skipBtn; visible: !rs.sweepDone; text: "Skip"
                       KeyNavigation.right: stopBtn; onClicked: rs.skipStep() }
            TvButton { id: stopBtn; visible: !rs.sweepDone; text: "Stop"
                       KeyNavigation.left: skipBtn; onClicked: rs.stopSweep() }
            TvButton { id: doneBtn; visible: rs.sweepDone; text: "Done"; primary: true; onClicked: rs.stopSweep() }
        }
    }
}
