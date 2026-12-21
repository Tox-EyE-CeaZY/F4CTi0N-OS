import QtQuick

// First-run setup and profile flows, all remote/controller/phone driven.
//  mode "setup":   pair -> language -> network -> name -> look -> passkey -> services -> done
//  mode "add":     name -> look -> passkey -> done
//  mode "edit":    name -> look (updates `user`)
//  mode "passkey": passkey (sets it on `user`)
FocusScope {
    id: wz
    property string mode: "setup"
    property string user: ""                 // edit/passkey target
    property var steps: mode === "setup" ? ["pair", "language", "network", "name", "look", "passkey", "services", "done"]
                      : mode === "add" ? ["name", "look", "passkey", "done"]
                      : mode === "edit" ? ["name", "look"]
                      : ["passkey"]
    property int stepIndex: 0
    readonly property string step: steps[stepIndex]
    // collected
    property string name: ""
    property string avatar: "fox"
    property string initialAvatar: ""        // edit: the avatar the profile had (may be a picture)
    property string accent: "#7c5cff"
    property var passkey: null
    property string language: "en"
    signal finished(string user, var passkey)
    signal cancelled()
    anchors.fill: parent

    function next() {
        if (step === "network" || step === "pair") Net.stopHotspot()
        if (stepIndex < steps.length - 1) { stepIndex++; Qt.callLater(focusStep) }
        else finish()
    }
    function back() { if (stepIndex > 0) { stepIndex--; Qt.callLater(focusStep) } else cancelled() }
    // Never pull focus back from the on-screen keyboard (it would stop taking keys).
    function focusStep() { if (loader.item && !Osk.open) loader.item.forceActiveFocus() }
    function finish() {
        if (mode === "edit") { Profiles.update(user, {name: name, avatar: avatar, accent: accent}); finished(user, null); return }
        if (mode === "passkey") { if (passkey) Profiles.setPasskey(user, passkey, "always"); finished(user, passkey); return }
        creating = true
        Profiles.create({name: name || "Player", avatar: avatar, accent: accent, passkey: passkey || undefined})
    }
    property bool creating: false
    Connections {
        target: Profiles
        function onCreated(u) { if (wz.creating) { wz.creating = false; if (wz.mode === "setup") Profiles.finishSetup(); wz.finished(u, wz.passkey) } }
    }
    Component.onCompleted: {
        if (mode === "edit" && Profiles.me) { name = Profiles.me.name || ""; avatar = Profiles.me.avatar || "fox"; initialAvatar = avatar; accent = Profiles.me.accent || accent }
        Qt.callLater(focusStep)
    }
    onActiveFocusChanged: if (activeFocus) Qt.callLater(focusStep)

    // progress dots
    Row {
        visible: wz.steps.length > 1
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 70 }
        spacing: 12
        Repeater { model: wz.steps.length
            Rectangle { width: index === wz.stepIndex ? 44 : 14; height: 14; radius: 7
                        color: index <= wz.stepIndex ? "white" : Qt.rgba(1, 1, 1, 0.25)
                        Behavior on width { NumberAnimation { duration: Theme.normal } } } }
    }

    Loader {
        id: loader
        anchors.fill: parent
        anchors.topMargin: 140
        focus: true
        sourceComponent: ({ pair: pairStep, language: langStep, network: netStep, name: nameStep, look: lookStep,
                            passkey: passkeyStep, services: servicesStep, done: doneStep })[wz.step]
        onLoaded: if (wz.activeFocus || loader.activeFocus) item.forceActiveFocus()
    }

    component StepTitle: Column {
        property string title
        property string sub
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 14
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: title; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1 + 6; font.weight: Font.Bold }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: sub; visible: sub !== ""; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
               horizontalAlignment: Text.AlignHCenter; width: 1300; wrapMode: Text.WordWrap }
    }
    component NavRow: Row {
        id: nr
        property alias primaryText: primaryBtn.text
        property bool canNext: true
        property bool showBack: wz.stepIndex > 0 || wz.mode !== "setup"
        property alias primary: primaryBtn
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 20
        TvButton { id: backBtn; visible: nr.showBack; text: "Back"; icon: "back"; onClicked: wz.back(); KeyNavigation.right: primaryBtn }
        TvButton { id: primaryBtn; text: "Continue"; primary: true; enabled: nr.canNext; opacity: enabled ? 1 : 0.4; onClicked: wz.next()
                   KeyNavigation.left: backBtn }
    }

    // ---- 1. pair a remote or controller (always first) ----
    Component {
        id: pairStep
        FocusScope {
            // Keyboards, mice and the laptop's own touchpad don't count: a TV needs a remote or
            // controller, so look for one unless one is already connected.
            readonly property bool hasRemote: Devices.devices.some(function (d) { return d.usable !== false && ["remote", "gamepad", "ir"].indexOf(d.kind) >= 0 })
            id: pairPage
            property bool seeking: false
            // The QR holds this TV's LAN address; before Wi-Fi is up it would point at 127.0.0.1
            // ("site can't be reached"), so refresh it and hide it until there's a real address.
            readonly property bool phoneReady: !!Remote.info.qr && !!Remote.info.url && !/\/\/(127\.|\[::1\])/.test(Remote.info.url)
            Timer { interval: 4000; repeat: true; running: true; onTriggered: Remote.refresh() }
            Component.onCompleted: { if (!hasRemote) { seeking = true; Devices.startSeeking("setup") } Remote.refresh() }
            Component.onDestruction: if (seeking && Devices.pairing.state === "seeking" && Devices.pairing.reason === "setup") Devices.stopSeeking()
            Column {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 34
                StepTitle { title: "Welcome to " + Theme.brand; sub: "First, connect a remote or controller. Put it in pairing mode and it connects automatically." }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 22
                    Repeater {
                        model: [
                            {t: "Xbox controller", d: "Hold the pair button until the logo flashes", i: "gamepad"},
                            {t: "PlayStation", d: "Hold Create + PS until the light blinks", i: "gamepad"},
                            {t: "Apple TV remote", d: "Hold Back + Volume Up for 5 s", i: "remote"},
                            {t: "Google TV / onn", d: "Hold Back + Home until it blinks", i: "remote"}
                        ]
                        Glass { width: 360; height: 190; radius: 24
                            Column { x: 24; y: 22; width: parent.width - 48; spacing: 8
                                Icon { name: modelData.i; size: 44 }
                                Text { text: modelData.t; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.Bold }
                                Text { text: modelData.d; width: parent.width; wrapMode: Text.WordWrap; color: Theme.textDim; font.family: Theme.font; font.pixelSize: 22 } } }
                    }
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: (Devices.pairing.ir ? "IR remotes work right away: press any button. " : "")
                          + (pairPage.phoneReady ? "No remote? Scan this with your phone (same Wi-Fi):" : "No remote? The phone remote works once this TV is on Wi-Fi.")
                    color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter; spacing: 40
                    Column { spacing: 8; visible: pairPage.phoneReady
                        Rectangle { width: 220; height: 220; radius: 20; color: "white"
                            Image { anchors.fill: parent; anchors.margins: 12; source: Remote.info.qr || ""; smooth: false } }
                        Text { width: 220; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
                               text: (Remote.info.url || "").replace(/^https:\/\//, "").replace(/\/\?.*$/, "")
                               color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 20 } }
                    Column {
                        anchors.verticalCenter: parent.verticalCenter; spacing: 14
                        Repeater {
                            model: Devices.devices.filter(function (d) { return d.kind !== "keyboard" || true })
                            Row { spacing: 12
                                Icon { name: "check"; size: 30 }
                                Text { text: modelData.name + " connected"; color: Theme.good; font.family: Theme.font; font.pixelSize: Theme.body } }
                        }
                        Repeater {
                            model: (Devices.pairing.candidates || []).filter(function (c) { return c.rssi < -60 })
                            TvButton { compact: true; text: "Connect " + modelData.name; icon: "bluetooth"; onClicked: Devices.pair(modelData.address) }
                        }
                    }
                }
                NavRow { id: nav; primaryText: hasRemote ? "Continue" : "Skip for now" }
            }
            onActiveFocusChanged: if (activeFocus) nav.primary.forceActiveFocus()
        }
    }

    // ---- 2. language ----
    Component {
        id: langStep
        FocusScope {
            Column {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 30
                StepTitle { title: "Language" }
                ListView {
                    id: langs
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 700; height: 6 * 94; spacing: 8; interactive: false; focus: true
                    model: [{c: "en", l: "English"}, {c: "es", l: "Español"}, {c: "fr", l: "Français"}, {c: "de", l: "Deutsch"}, {c: "pt", l: "Português"}, {c: "ja", l: "日本語"}]
                    keyNavigationEnabled: true
                    delegate: SettingRow { width: 700; label: modelData.l; value: wz.language === modelData.c ? "✓" : ""; focus: ListView.isCurrentItem
                                           onClicked: { wz.language = modelData.c; Settings.set("locale", modelData.c); wz.next() } }
                    Keys.onDownPressed: (e) => { if (currentIndex === count - 1) nav.primary.forceActiveFocus(); else incrementCurrentIndex() }
                }
                NavRow { id: nav }
            }
            onActiveFocusChanged: if (activeFocus) langs.forceActiveFocus()
        }
    }

    // ---- 3. network (skipped when wired) ----
    Component {
        id: netStep
        FocusScope {
            id: ns
            property string pending: ""
            property bool phoneMode: false
            Component.onCompleted: { Net.refresh(); Net.scan() }
            Connections { target: Net; function onConnected(n) { if (Net.state.connected && Net.state.connected.kind === "ethernet") wz.next() } }
            Column {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 26
                StepTitle { title: "Connect to the internet"
                            sub: Net.state.connected ? "Connected to " + Net.state.connected.ssid + "." : "Pick your Wi-Fi. You can type the password on your phone." }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter; spacing: 50
                    ListView {
                        id: aps
                        visible: !ns.phoneMode
                        width: 820; height: 6 * 94; spacing: 8; clip: true; focus: true
                        model: Net.state.aps || []
                        keyNavigationEnabled: true
                        delegate: SettingRow {
                            width: 820; focus: ListView.isCurrentItem
                            label: modelData.ssid; icon: modelData.secure ? "lock" : "wifi"
                            value: modelData.active ? "Connected" : modelData.strength + "%"
                            onClicked: {
                                if (modelData.active) { wz.next(); return }
                                if (modelData.secure) { ns.pending = modelData.ssid; pw.hint = "Password for " + modelData.ssid; pw.text = ""; pw.edit() }
                                else Net.connectTo(modelData.ssid, "")
                            }
                        }
                        Keys.onRightPressed: phoneBtn.forceActiveFocus()
                        Keys.onDownPressed: (e) => { if (currentIndex === count - 1 || count === 0) nav.primary.forceActiveFocus(); else incrementCurrentIndex() }
                    }
                    Column {
                        spacing: 18; width: 500
                        Text { text: Net.busy ? "Connecting…" : ""; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body }
                        TvButton { id: phoneBtn; text: ns.phoneMode ? "Pick from the list" : "Use my phone"; icon: "phone"
                                   onClicked: { ns.phoneMode = !ns.phoneMode; if (ns.phoneMode) Net.startHotspot(); else Net.stopHotspot() }
                                   Keys.onLeftPressed: aps.forceActiveFocus(); Keys.onDownPressed: nav.primary.forceActiveFocus() }
                        TvButton { text: "Scan again"; icon: "refresh"; visible: !ns.phoneMode; onClicked: Net.scan()
                                   Keys.onLeftPressed: aps.forceActiveFocus() }
                    }
                }
                // phone setup: join the TV's setup hotspot, then open the setup page and send your Wi-Fi details
                Row {
                    visible: ns.phoneMode
                    anchors.horizontalCenter: parent.horizontalCenter; spacing: 60
                    Repeater {
                        model: [{q: Net.hotspot.wifi_qr, t: "1. Scan to join “" + (Net.hotspot.ssid || "…") + "”", s: Net.hotspot.password ? "Password " + Net.hotspot.password : ""},
                                {q: Net.hotspot.url_qr, t: "2. Scan to pick your Wi-Fi", s: Net.hotspot.url || ""}]
                        Column { spacing: 14; width: 360
                            Rectangle { width: 300; height: 300; radius: 22; color: "white"; anchors.horizontalCenter: parent.horizontalCenter
                                Image { anchors.fill: parent; anchors.margins: 16; source: modelData.q || ""; smooth: false }
                                Text { anchors.centerIn: parent; visible: !modelData.q; text: Net.hotspot.error || "Starting…"; color: "#333"; font.pixelSize: 24 } }
                            Text { text: modelData.t; width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small; font.weight: Font.DemiBold }
                            Text { text: modelData.s; width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WrapAnywhere; color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22 } }
                    }
                }
                TvField { id: pw; visible: false; mode: "password"; onAccepted: (t) => Net.connectTo(ns.pending, t) }
                NavRow { id: nav; primaryText: Net.state.connected ? "Continue" : "Skip for now" }
            }
            Connections { target: Net; function onConnected(n) { if (ns.phoneMode) { Net.stopHotspot(); ns.phoneMode = false } } }
            onActiveFocusChanged: if (activeFocus) (aps.count ? aps : phoneBtn).forceActiveFocus()
        }
    }

    // ---- 4. name ----
    Component {
        id: nameStep
        FocusScope {
            Column {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 40
                StepTitle { title: wz.mode === "edit" ? "Your name" : "Who’s watching?"; sub: "Type it here, or on your phone." }
                TvField { id: field; anchors.horizontalCenter: parent.horizontalCenter; width: 800; hint: "Name"; text: wz.name
                          onAccepted: (t) => { wz.name = t.trim(); if (wz.name) nav.primary.forceActiveFocus() }
                          Keys.onDownPressed: nav.primary.forceActiveFocus() }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter; spacing: 16
                    visible: wz.mode === "setup"
                    Text { text: "Sharing the TV? You can add more people later, or use Guest."; color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 24 }
                }
                NavRow { id: nav; canNext: wz.name.length > 0; Keys.onUpPressed: field.forceActiveFocus() }
            }
            // Open the keyboard after this focus change finishes; opening it inside the handler let
            // the outer forceActiveFocus() pull focus back to the field, so no key reached it.
            onActiveFocusChanged: if (activeFocus) { field.forceActiveFocus(); if (!wz.name) Qt.callLater(field.edit) }
        }
    }

    // ---- 5. avatar + accent ----
    Component {
        id: lookStep
        FocusScope {
            Column {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 34
                StepTitle { title: "Pick your look"; sub: wz.name + (av.count > Profiles.avatars.length ? "  ·  Your own pictures are after the avatars" : "") }
                Avatar { anchors.horizontalCenter: parent.horizontalCenter; size: 170; avatar: wz.avatar; accent: wz.accent; ring: true }
                // Built-in avatars, then the profile's own pictures (Downloads / Pictures, newest
                // first; a picture already in use leads them). Scrolls past two rows.
                GridView {
                    id: av
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 6 * 150; height: 2 * 150; cellWidth: 150; cellHeight: 150
                    interactive: false; focus: true; clip: true
                    property var choices: {
                        var pics = Profiles.pictures()
                        var cur = Theme.isPicture(wz.initialAvatar) && pics.indexOf(wz.initialAvatar) < 0 ? [wz.initialAvatar] : []
                        return Profiles.avatars.concat(cur, pics)
                    }
                    model: choices
                    keyNavigationEnabled: true
                    currentIndex: Math.max(0, choices.indexOf(wz.avatar))
                    delegate: FocusScope {
                        id: avCell
                        width: 150; height: 150
                        transform: Press { id: avPr; target: avCell }
                        Avatar { anchors.centerIn: parent; size: 110; avatar: modelData; accent: wz.accent; ring: parent.activeFocus
                                 scale: parent.activeFocus ? 1.12 : 1; Behavior on scale { NumberAnimation { duration: Theme.fast } } }
                        Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; avPr.tap(); wz.avatar = modelData; colors.forceActiveFocus(); e.accepted = true } }
                        MouseArea { anchors.fill: parent; onClicked: wz.avatar = modelData }
                    }
                    onCurrentIndexChanged: if (activeFocus) wz.avatar = choices[currentIndex]
                    Keys.onDownPressed: (e) => { if (currentIndex + 6 >= count) colors.forceActiveFocus(); else moveCurrentIndexDown() }
                }
                ListView {
                    id: colors
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: contentWidth; height: 90; orientation: ListView.Horizontal; spacing: 20; interactive: false
                    model: Profiles.accents; keyNavigationEnabled: true
                    currentIndex: Math.max(0, Profiles.accents.indexOf(wz.accent))
                    delegate: Rectangle {
                        width: 72; height: 72; radius: 36; color: modelData; y: 9
                        border.width: ListView.isCurrentItem && colors.activeFocus ? 5 : (wz.accent === modelData ? 3 : 0); border.color: "white"
                        scale: ListView.isCurrentItem && colors.activeFocus ? 1.15 : 1
                        MouseArea { anchors.fill: parent; onClicked: wz.accent = modelData }
                    }
                    onCurrentIndexChanged: if (activeFocus) wz.accent = Profiles.accents[currentIndex]
                    Keys.onUpPressed: av.forceActiveFocus()
                    Keys.onDownPressed: nav.primary.forceActiveFocus()
                    Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; nav.primary.forceActiveFocus(); e.accepted = true } }
                }
                NavRow { id: nav; primaryText: wz.mode === "edit" ? "Save" : "Continue"; Keys.onUpPressed: colors.forceActiveFocus() }
            }
            onActiveFocusChanged: if (activeFocus) av.forceActiveFocus()
        }
    }

    // ---- 6. passkey (optional) ----
    Component {
        id: passkeyStep
        FocusScope {
            id: ps
            property bool entering: wz.mode === "passkey"
            Column {
                visible: !ps.entering
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 34
                StepTitle { title: "Add a passkey?"; sub: "Optional. 6 presses on your controller (like A B X Y ↑ ↓), remote or phone. Others can’t sign in as you without it." }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter; spacing: 20
                    TvButton { id: yes; text: wz.passkey ? "Change passkey" : "Add a passkey"; icon: "lock"; primary: true
                               onClicked: { ps.entering = true; Qt.callLater(function () { entry.forceActiveFocus() }) }
                               KeyNavigation.right: skip }
                    TvButton { id: skip; text: wz.passkey ? "Continue" : "No passkey"; onClicked: wz.next(); KeyNavigation.left: yes }
                }
                Text { anchors.horizontalCenter: parent.horizontalCenter; visible: !!wz.passkey; text: "Passkey set ✓"; color: Theme.good; font.family: Theme.font; font.pixelSize: Theme.body }
            }
            PasskeyEntry {
                id: entry
                visible: ps.entering
                anchors.horizontalCenter: parent.horizontalCenter
                title: "Create your passkey"; confirmMode: true; allowSkip: true
                onEntered: (t) => { wz.passkey = t; if (wz.mode === "passkey") wz.finish(); else { ps.entering = false; wz.next() } }
                onCancelled: { if (wz.mode === "passkey") wz.cancelled(); else { ps.entering = false; yes.forceActiveFocus() } }
            }
            onActiveFocusChanged: if (activeFocus) (ps.entering ? entry : yes).forceActiveFocus()
        }
    }

    // ---- 7. services (optional) ----
    Component {
        id: servicesStep
        FocusScope {
            Column {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 30
                StepTitle { title: "Sign in to your services"; sub: "Optional. Each profile keeps its own sign-ins. You can do this later from each app." }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter; spacing: 20
                    TvButton { id: jf; text: "Jellyfin"; icon: "media"; onClicked: Nav.go("jellyfinSignIn"); KeyNavigation.right: st }
                    TvButton { id: st; text: "Steam"; icon: "gamepad"; visible: !Shell.lite; onClicked: Shell.launch({action: {type: "builtin", id: "steam"}, name: "Steam"}); KeyNavigation.left: jf; KeyNavigation.right: yt }
                    TvButton { id: yt; text: "YouTube"; icon: "play"; onClicked: Shell.launch({action: {type: "builtin", id: "youtube"}, name: "YouTube"}); KeyNavigation.left: st }
                }
                NavRow { id: nav; primaryText: "Skip"; showBack: true }
            }
            onActiveFocusChanged: if (activeFocus) nav.primary.forceActiveFocus()
        }
    }

    // ---- 8. done ----
    Component {
        id: doneStep
        FocusScope {
            Column {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 36
                Avatar { anchors.horizontalCenter: parent.horizontalCenter; size: 200; avatar: wz.avatar; accent: wz.accent; ring: true }
                StepTitle { title: "You’re all set, " + (wz.name || "friend"); sub: "Hold Home any time for the quick menu." }
                TvButton { id: go; anchors.horizontalCenter: parent.horizontalCenter; text: wz.creating ? "Setting up…" : "Start watching"; primary: true; icon: "play"
                           onClicked: if (!wz.creating) wz.finish() }
            }
            onActiveFocusChanged: if (activeFocus) go.forceActiveFocus()
        }
    }
}
