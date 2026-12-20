import QtQuick

// Profile picker ("Who's watching?") for greetd, plus first-run setup when there are no profiles.
FocusScope {
    id: gv
    anchors.fill: parent
    property string preselect: ""
    property bool setup: false
    property string phase: setup ? "setup" : "pick"       // pick | passkey | setup | add | signing
    property var chosen: null
    property var autoPasskey: null
    property int fails: 0
    property bool cooling: false
    readonly property var tiles: Profiles.profiles.filter(function (p) { return !p.guest })
                                .concat([{user: "__add", name: "Add", avatar: "", add: true}, {user: "__guest", name: "Guest", avatar: "ghost", guest: true}])

    function needsPasskey(p) {
        if (!p.has_pin) return false
        var pol = p.pin_policy || "always"
        return pol === "always" || (pol === "switch" && gv.preselect !== "")
    }
    function choose(p) {
        if (gv.cooling) return
        if (p.add) { phase = "add"; return }
        if (p.guest) { Profiles.create({name: "Guest", avatar: "ghost", guest: true}); guestPending = true; return }
        chosen = p
        phase = "signing"
        Greeter.login(p.user, needsPasskey(p))
    }
    property bool guestPending: false
    Connections {
        target: Profiles
        function onCreated(u) { if (gv.guestPending) { gv.guestPending = false; gv.chosen = {user: u, name: "Guest", avatar: "ghost"}; gv.phase = "signing"; Greeter.login(u, false) } }
        function onProfilesChanged() {
            if (gv.preselect && gv.phase === "pick") {
                var p = Profiles.profiles.filter(function (x) { return x.user === gv.preselect })[0]
                if (p) { gv.preselect = gv.preselect; Qt.callLater(function () { gv.choose(p) }) }
            }
        }
        function onGuideSelected(user) {
            var p = Profiles.profiles.filter(function (x) { return x.user === user })[0]
            if (p && gv.phase === "pick") gv.choose(p)
        }
        function onSetupChanged() { gv.maybeSetup() }
    }
    Connections {
        target: Greeter
        function onSecretRequested(prompt, secret) {
            if (gv.autoPasskey) { var k = gv.autoPasskey; gv.autoPasskey = null; Greeter.answer(k.join(" ")); return }
            gv.phase = "passkey"; entry.reset(""); Qt.callLater(function () { entry.forceActiveFocus() })
        }
        function onFailed(msg) {
            gv.fails++
            // Say why (PAM/greetd message) instead of silently going back to the picker.
            if (msg && msg !== "Wrong passkey") Shell.toast("Couldn't sign in", msg, "warning")
            if (gv.fails >= 5) { gv.cooling = true; cool.restart(); entry.reset("Too many tries. Wait 30 seconds."); gv.phase = "pick"; Qt.callLater(gv.focusPick); return }
            if (gv.phase === "passkey" || gv.chosen && needsPasskey(gv.chosen)) { gv.phase = "passkey"; entry.reset(msg || "Wrong passkey"); entry.forceActiveFocus() }
            else { gv.phase = "pick"; Qt.callLater(gv.focusPick) }
        }
        function onStarted(user) {
            gv.fails = 0
            gv.phase = "signing"
            zoom.start()
        }
    }
    Timer { id: cool; interval: 30000; onTriggered: { gv.cooling = false; gv.fails = 0 } }

    function focusPick() { list.forceActiveFocus() }
    onActiveFocusChanged: if (activeFocus) Qt.callLater(function () {
        if (phase === "pick") focusPick(); else if (phase === "passkey") entry.forceActiveFocus(); else if (wizLoader.item) wizLoader.item.forceActiveFocus() })

    // ---- picker ----
    Item {
        anchors.fill: parent
        visible: gv.phase === "pick" || gv.phase === "signing"
        Text { y: 250; width: parent.width; horizontalAlignment: Text.AlignHCenter
               text: gv.cooling ? "Try again in a moment" : "Who’s watching?"
               color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1 + 10; font.weight: Font.Bold }
        ListView {
            id: list
            anchors.horizontalCenter: parent.horizontalCenter
            y: 400
            width: Math.min(contentWidth, 1800); height: 360
            orientation: ListView.Horizontal; spacing: 50; interactive: false
            focus: true
            model: gv.tiles
            keyNavigationEnabled: true
            delegate: FocusScope {
                id: tile
                width: 240; height: 340
                property bool cur: activeFocus
                focus: ListView.isCurrentItem
                opacity: gv.phase === "signing" && gv.chosen && gv.chosen.user !== modelData.user ? 0 : 1
                Behavior on opacity { NumberAnimation { duration: Theme.normal } }
                Item {
                    id: face
                    width: 220; height: 220; anchors.horizontalCenter: parent.horizontalCenter
                    scale: tile.cur ? 1.12 : 1
                    Behavior on scale { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutBack } }
                    transform: Press { id: pr; target: face }
                    Rectangle { anchors.centerIn: parent; width: 236; height: 236; radius: 118; color: "transparent"
                                border.width: 5; border.color: modelData.accent || "white"; opacity: tile.cur ? 1 : 0 }
                    Avatar { visible: !modelData.add; anchors.fill: parent; size: 220; avatar: modelData.avatar; accent: modelData.accent || Theme.accent }
                    Rectangle { visible: !!modelData.add; anchors.fill: parent; radius: 110; color: Qt.rgba(1, 1, 1, 0.08); border.color: Theme.glassStroke; border.width: 2
                        Icon { anchors.centerIn: parent; name: "plus"; size: 90 } }
                    Rectangle { visible: !!modelData.has_pin; width: 56; height: 56; radius: 28; color: "#0b0f1d"; border.color: Theme.glassStroke
                                anchors { right: parent.right; bottom: parent.bottom }
                        Icon { anchors.centerIn: parent; name: "lock"; size: 30 } }
                }
                Text { anchors { top: face.bottom; topMargin: 34; horizontalCenter: parent.horizontalCenter }
                       text: modelData.name; color: tile.cur ? Theme.text : Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.DemiBold }
                Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; pr.tap(); gv.choose(modelData); e.accepted = true } }
                MouseArea { anchors.fill: parent; onClicked: { pr.tap(); gv.choose(modelData) } }
            }
        }
        Text { anchors { bottom: parent.bottom; bottomMargin: 80 } width: parent.width; horizontalAlignment: Text.AlignHCenter
               text: "Press the Guide button on your controller to jump to your profile"
               color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small }
    }
    ParallelAnimation {
        id: zoom
        NumberAnimation { target: list; property: "scale"; to: 1.25; duration: 450; easing.type: Easing.InCubic }
        NumberAnimation { target: list; property: "opacity"; to: 0; duration: 450 }
        onFinished: { if (Greeter.isFake()) { Shell.toast("Signed in", (gv.chosen ? gv.chosen.name : "") + " (mock: greetd would start the TV session)", "user"); list.scale = 1; list.opacity = 1; gv.phase = "pick"; gv.focusPick() } else Qt.quit() }
    }

    // ---- passkey ----
    Item {
        anchors.fill: parent
        visible: gv.phase === "passkey"
        Avatar { x: 960 - 70; y: 80; size: 140; avatar: gv.chosen ? gv.chosen.avatar : "fox"; accent: gv.chosen ? gv.chosen.accent : Theme.accent; ring: true }
        PasskeyEntry {
            id: entry
            anchors.horizontalCenter: parent.horizontalCenter; y: 270
            title: "Hi " + (gv.chosen ? gv.chosen.name : "")
            onEntered: (t) => Greeter.answer(t.join(" "))
            onCancelled: { Greeter.cancel(); gv.phase = "pick"; gv.focusPick() }
        }
    }

    // ---- first-run setup / add profile ----
    Loader {
        id: wizLoader
        anchors.fill: parent
        active: gv.phase === "setup" || gv.phase === "add"
        sourceComponent: ProfileWizard {
            mode: gv.phase === "setup" ? "setup" : "add"
            onFinished: (user, passkey) => {
                gv.autoPasskey = passkey
                gv.chosen = {user: user, name: name, avatar: avatar, accent: accent, has_pin: !!passkey}
                gv.phase = "signing"
                Greeter.login(user, !!passkey)
            }
            onCancelled: { gv.phase = "pick"; gv.focusPick() }
        }
        onLoaded: item.forceActiveFocus()
    }
    // No profiles yet: first-time setup (its first step pairs a remote), not the empty picker.
    function maybeSetup() { if (Profiles.setup.known && Profiles.setup.profiles === 0 && gv.phase === "pick") gv.phase = "setup" }
    Component.onCompleted: { maybeSetup(); Profiles.refreshSetup() }
}
