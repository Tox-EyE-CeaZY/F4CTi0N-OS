import QtQuick

// Pluto TV live guide: categories on the left, channels x time grid, the focused show on top.
// D-pad: Up/Down channel, Left/Right show (Left past "now" -> categories), OK watch, Menu more.
Overlay {
    id: g
    z: 60
    dim: false
    property real now: Date.now() / 1000
    property string cat: ""                       // "" = all channels
    property var chans: []
    property real cursor: now                     // time the focus sits on (seconds)
    readonly property real span: 9000             // 2.5 h visible
    readonly property real winStart: Math.max(slot(now), slot(cursor) - 3600)   // keeps an hour before the focus in view
    readonly property real winEnd: winStart + span
    readonly property int chanW: 280
    readonly property real pps: (grid.width - chanW) / span
    readonly property var cur: chans.length ? chans[Math.max(0, Math.min(rows.currentIndex, chans.length - 1))] : null
    readonly property var prog: progAt(cur, Math.max(cursor, now))

    function slot(t) { return t - t % 1800 }
    function hm(t) { return Qt.formatTime(new Date(t * 1000), "h:mm AP") }
    function progAt(ch, t) {
        if (!ch) return null
        var ps = ch.programs || []
        for (var i = 0; i < ps.length; i++) if (ps[i].start <= t && t < ps[i].stop) return ps[i]
        return null
    }
    function filtered() {
        var all = LiveTV.channels
        return g.cat ? all.filter(function (c) { return c.category === g.cat }) : all
    }
    function setCat(c) {
        var id = cur ? cur.id : ""
        cat = c
        chans = filtered()
        var i = chans.map(function (x) { return x.id }).indexOf(id)
        rows.currentIndex = i >= 0 ? i : 0
        cursor = now
    }
    function watch() {
        if (!cur) return
        var p = prog
        if (p && p.start > now + 30) { Shell.toast(p.title, "Starts at " + hm(p.start) + " on " + cur.name, "tv"); return }
        LiveTV.watch(cur.id, chans.map(function (c) { return c.id }))
    }
    function step(dir) {
        var p = progAt(cur, Math.max(cursor, now))
        if (dir > 0) {
            if (p) cursor = p.stop + 1
            else cursor = Math.max(cursor, now) + 1800
            if (cursor > now + 6 * 3600) cursor = now + 6 * 3600
        } else {
            var t = p ? p.start - 1 : Math.max(cursor, now) - 1800
            if (t < now) { cursor = now; cats.forceActiveFocus(); return }
            cursor = t
        }
    }

    onOpenChanged: if (open) {
        now = Date.now() / 1000
        LiveTV.open()
        chans = filtered()
        cursor = now
        Qt.callLater(function () { rows.forceActiveFocus() })
    }
    Connections {
        target: LiveTV
        function onGuideChanged() {
            var keep = rows.currentIndex
            g.chans = g.filtered()
            rows.currentIndex = Math.max(0, Math.min(keep, g.chans.length - 1))
            if (!g.open) return
            if (!g.chans.length && rows.activeFocus) retry.forceActiveFocus()
            else if (g.chans.length && retry.activeFocus) rows.forceActiveFocus()
        }
    }
    Timer { interval: 30000; repeat: true; running: g.open; onTriggered: { g.now = Date.now() / 1000; if (g.cursor < g.now) g.cursor = g.now } }

    Rectangle { anchors.fill: parent; anchors.margins: -1200; color: "#070915" }   // bleeds past the scaled stage
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0.22, 0.16, 0.48, 0.55) }
            GradientStop { position: 0.45; color: "transparent" }
        }
    }

    // ---- focused show ----
    Item {
        id: hero
        x: Theme.margin; y: 56
        width: parent.width - 2 * Theme.margin; height: 330
        Rectangle {
            id: art
            anchors { right: parent.right; top: parent.top }
            width: 520; height: 292; radius: Theme.radiusSmall; clip: true
            color: Qt.rgba(1, 1, 1, 0.06)
            visible: !!(g.prog && g.prog.image) || !!(g.cur && g.cur.logo)
            Image {
                anchors.fill: parent
                source: g.prog && g.prog.image ? g.prog.image : ""
                fillMode: Image.PreserveAspectCrop; asynchronous: true; cache: true
                sourceSize: Qt.size(520, 292)
            }
            Image {
                anchors.centerIn: parent
                visible: !(g.prog && g.prog.image)
                source: g.cur && g.cur.logo ? g.cur.logo : ""
                width: 300; height: 150; fillMode: Image.PreserveAspectFit; asynchronous: true
            }
        }
        Column {
            width: parent.width - (art.visible ? art.width + 60 : 0)
            spacing: 12
            Row {
                spacing: 14
                Rectangle {
                    visible: !!g.prog && g.prog.start <= g.now
                    width: liveTxt.implicitWidth + 24; height: 40; radius: 10; color: "#e11d48"
                    anchors.verticalCenter: parent.verticalCenter
                    Text { id: liveTxt; anchors.centerIn: parent; text: "LIVE"; color: "white"; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.Bold }
                }
                Text {
                    text: g.cur ? (g.cur.number ? g.cur.number + "  " : "") + g.cur.name : "Pluto TV"
                    color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.Medium
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Text {
                width: parent.width; elide: Text.ElideRight
                text: g.prog ? g.prog.title : (g.cur ? g.cur.name : (LiveTV.loading ? "Loading the guide…" : "Live TV"))
                color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1; font.weight: Font.Bold
            }
            Text {
                width: parent.width; elide: Text.ElideRight
                visible: !!g.prog
                text: g.prog ? [g.prog.episode, g.hm(g.prog.start) + " – " + g.hm(g.prog.stop), g.prog.rating, g.prog.genre]
                               .filter(function (x) { return !!x }).join("   ·   ") : ""
                color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
            }
            Text {
                width: parent.width; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
                text: g.prog ? (g.prog.description || "") : (g.cur ? g.cur.summary || "" : "")
                color: Theme.textFaint; font.family: Theme.font; font.pixelSize: Theme.small; lineHeight: 1.1
            }
        }
    }

    // ---- categories ----
    ListView {
        id: cats
        x: Theme.margin - 20; y: 420
        width: 300; height: parent.height - y - 90
        clip: true; spacing: 6
        keyNavigationEnabled: true
        model: [""].concat(LiveTV.categories)
        highlightRangeMode: ListView.ApplyRange; preferredHighlightBegin: 80; preferredHighlightEnd: height - 80
        delegate: FocusScope {
            width: cats.width; height: 62
            Rectangle {
                anchors.fill: parent; radius: 16
                color: parent.activeFocus ? "white" : (g.cat === modelData ? Qt.rgba(1, 1, 1, 0.14) : "transparent")
            }
            Text {
                x: 20; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 40; elide: Text.ElideRight
                text: modelData || "All channels"
                color: parent.activeFocus ? "#0b0f1d" : (g.cat === modelData ? Theme.text : Theme.textDim)
                font.family: Theme.font; font.pixelSize: 26; font.weight: Font.Medium
            }
            Keys.onPressed: (e) => {
                if (Theme.isSelect(e.key)) { e.accepted = true; if (!e.isAutoRepeat) { g.setCat(modelData); rows.forceActiveFocus() } }
            }
            MouseArea { anchors.fill: parent; onClicked: { g.setCat(modelData); rows.forceActiveFocus() } }
        }
        Keys.onRightPressed: rows.forceActiveFocus()
    }

    // ---- grid ----
    Item {
        id: grid
        x: cats.x + cats.width + 30; y: 420
        width: parent.width - x - Theme.margin + 20; height: parent.height - y - 90

        // time header
        Item {
            id: header
            width: parent.width; height: 44
            Repeater {
                model: 5
                Text {
                    x: g.chanW + index * 1800 * g.pps + 10
                    text: g.hm(g.winStart + index * 1800)
                    color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.Medium
                }
            }
        }
        // "now" line
        Rectangle {
            x: g.chanW + (g.now - g.winStart) * g.pps - 1
            y: header.height - 8; width: 3; height: parent.height - y; radius: 1.5
            color: "#e11d48"; opacity: 0.6
            visible: g.now >= g.winStart && g.now <= g.winEnd && g.chans.length > 0
        }
        ListView {
            id: rows
            y: header.height
            width: parent.width; height: parent.height - y
            clip: true; spacing: 8
            model: g.chans
            keyNavigationEnabled: true
            highlightMoveDuration: Theme.fast
            highlightRangeMode: ListView.ApplyRange; preferredHighlightBegin: 92; preferredHighlightEnd: height - 184
            cacheBuffer: 400
            delegate: Item {
                id: row
                width: rows.width; height: 84
                readonly property bool sel: ListView.isCurrentItem && rows.activeFocus
                readonly property var shown: (modelData.programs || []).filter(function (p) { return p.stop > g.winStart && p.start < g.winEnd })
                // channel cell
                Rectangle {
                    width: g.chanW - 10; height: parent.height; radius: 14
                    color: row.ListView.isCurrentItem ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(1, 1, 1, 0.05)
                    Text {
                        id: num
                        x: 16; anchors.verticalCenter: parent.verticalCenter; width: 62
                        text: modelData.number || ""
                        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.DemiBold
                    }
                    Image {
                        id: logo
                        x: 78; anchors.verticalCenter: parent.verticalCenter
                        width: 170; height: 56; fillMode: Image.PreserveAspectFit; asynchronous: true
                        source: modelData.logo || ""; sourceSize: Qt.size(340, 112)
                        visible: status === Image.Ready
                    }
                    Text {
                        x: 78; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 90
                        visible: !logo.visible; elide: Text.ElideRight; maximumLineCount: 2; wrapMode: Text.WordWrap
                        text: modelData.name
                        color: Theme.text; font.family: Theme.font; font.pixelSize: 22; font.weight: Font.Medium
                    }
                }
                // shows
                Repeater {
                    model: row.shown
                    Rectangle {
                        readonly property real s: Math.max(modelData.start, g.winStart)
                        readonly property real e: Math.min(modelData.stop, g.winEnd)
                        readonly property bool foc: row.sel && g.prog && g.prog.start === modelData.start
                        readonly property bool airing: modelData.start <= g.now
                        x: g.chanW + (s - g.winStart) * g.pps
                        width: Math.max(8, (e - s) * g.pps - 6); height: row.height; radius: 14
                        color: foc ? "white" : (airing ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.06))
                        border.width: foc ? 0 : 1; border.color: Qt.rgba(1, 1, 1, 0.06)
                        clip: true
                        Column {
                            x: 16; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 28; spacing: 2
                            Text { width: parent.width; elide: Text.ElideRight; text: modelData.title
                                   color: foc ? "#0b0f1d" : Theme.text; font.family: Theme.font; font.pixelSize: 24; font.weight: Font.DemiBold }
                            Text { width: parent.width; elide: Text.ElideRight
                                   text: modelData.episode || (g.hm(modelData.start) + " – " + g.hm(modelData.stop))
                                   color: foc ? "#3b4256" : Theme.textFaint; font.family: Theme.font; font.pixelSize: 19 }
                        }
                        // how far into the show we are
                        Rectangle {
                            visible: airing; anchors.bottom: parent.bottom; height: 4; radius: 2
                            width: parent.width * Math.min(1, (g.now - modelData.start) / (modelData.stop - modelData.start))
                            color: foc ? Theme.accent : Qt.rgba(1, 1, 1, 0.5)
                        }
                    }
                }
                Text {
                    visible: row.shown.length === 0
                    x: g.chanW + 16; anchors.verticalCenter: parent.verticalCenter
                    text: "No listings"; color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22
                }
                MouseArea { anchors.fill: parent; onClicked: { rows.currentIndex = index; rows.forceActiveFocus(); g.watch() } }
            }
            Keys.onPressed: (e) => {
                if (Theme.isSelect(e.key)) { e.accepted = true; if (!e.isAutoRepeat) g.watch() }
                else if (Theme.isMenu(e.key)) { e.accepted = true; more.popup(g.cur, [
                    {id: "watch", label: "Watch " + (g.cur ? g.cur.name : ""), icon: "play"},
                    {id: "web", label: "Open Pluto TV in the browser", icon: "browser"},
                    {id: "refresh", label: "Refresh the guide", icon: "refresh"}], g.prog ? g.prog.title : "Pluto TV") }
                else if (e.key === Qt.Key_PageDown) { e.accepted = true; currentIndex = Math.min(count - 1, currentIndex + 6) }
                else if (e.key === Qt.Key_PageUp) { e.accepted = true; currentIndex = Math.max(0, currentIndex - 6) }
            }
            Keys.onLeftPressed: g.step(-1)
            Keys.onRightPressed: g.step(1)
        }
    }

    // ---- empty / error ----
    Column {
        anchors.centerIn: grid
        spacing: 24
        visible: g.chans.length === 0
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: LiveTV.loading ? "Loading channels from Pluto TV…" : (LiveTV.error || "No channels")
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body
            width: Math.min(implicitWidth, grid.width - 80); wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
        }
        TvButton {
            id: retry
            visible: !LiveTV.loading
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Try again"; icon: "refresh"
            onClicked: LiveTV.refresh(true)
        }
    }

    // ---- footer ----
    Text {
        x: Theme.margin; y: parent.height - 66
        text: (LiveTV.error && g.chans.length ? "Showing a saved guide: " + LiveTV.error + "     " : "")
              + "OK  Watch     ·     Menu  More     ·     While watching: Up/Down or CH+/CH− change channel, Back returns here"
        color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22
        width: parent.width - 2 * Theme.margin; elide: Text.ElideRight
    }

    ContextMenu {
        id: more
        onChosen: (id, t) => {
            if (id === "watch") g.watch()
            else if (id === "web") LiveTV.openWeb()
            else if (id === "refresh") LiveTV.refresh(true)
        }
    }
}
