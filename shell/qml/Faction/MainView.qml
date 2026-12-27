import QtQuick

FocusScope {
    id: mv
    anchors.fill: parent
    property bool revealed: true
    readonly property var tabs: [{id: "home", label: "Home"}, {id: "apps", label: "Apps"}, {id: "media", label: "Media"}]
                                .concat(Shell.lite ? [] : [{id: "games", label: "Games"}]).concat([{id: "search", label: "Search"}, {id: "settings", label: "Settings"}])
    property int tab: 0
    readonly property string page: tabs[tab].id
    readonly property var pageItem: ({home: home, apps: apps, media: media, games: games, search: finder, settings: settings})[page]

    function goTab(id, focusContent) {
        for (var i = 0; i < tabs.length; i++) if (tabs[i].id === id) tab = i
        if (focusContent) Qt.callLater(function () { pageItem.focusContent() })
    }
    function goHome() { tab = 0; topBar.focusTabs() }
    function menuFor(item) {
        if (!item || !item.id) return
        var acts = []
        var isApp = item.action && (item.action.type === "app" || item.action.type === "builtin" || item.action.type === "navigate")
        if (AppUpdates.has(item.id)) {
            var steam = String(item.id).indexOf("steam:") === 0
            acts.push({id: "update", label: steam ? "Update in Steam" : "Update now", icon: "download"})
        }
        if (AppUpdates.canCheck(item)) acts.push({id: "check", label: "Check for update", icon: "refresh"})
        if (isApp) {
            acts.push(Apps.isPinned(item.id) ? {id: "unpin", label: "Remove from Home", icon: "pin"} : {id: "pin", label: "Pin to Home", icon: "pin"})
            if (Apps.isPinned(item.id)) { acts.push({id: "left", label: "Move left", icon: "back"}); acts.push({id: "right", label: "Move right", icon: "play"}) }
            if (!item.builtin && item.action.type === "app") acts.push({id: "remove", label: "Uninstall", icon: "trash", danger: true})
        }
        acts.push({id: "open", label: "Open", icon: "play"})
        cmenu.popup(item, acts, item.name || item.title)
    }

    TopBar {
        id: topBar
        y: mv.revealed ? 36 : -140
        Behavior on y { NumberAnimation { duration: Theme.slow; easing.type: Easing.OutCubic } }
        tabs: mv.tabs
        currentIndex: mv.tab
        logoVisible: true
        z: 5
        focus: true
        onTabChosen: (i) => mv.tab = i
        onEnterPage: mv.pageItem.focusContent()
        onOpenQr: Nav.go("qr")
        onOpenNotifications: Nav.go("notifications")
        onOpenProfile: Nav.go("settings", "profile")
    }

    Item {
        id: pages
        anchors.fill: parent
        opacity: mv.revealed ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.slow } }
        transform: Translate { y: mv.revealed ? 0 : 60; Behavior on y { NumberAnimation { duration: Theme.slow; easing.type: Easing.OutCubic } } }
        HomePage { id: home; anchors.fill: parent; visible: mv.page === "home"; onUpOut: topBar.focusTabs(); onMenuFor: (it) => mv.menuFor(it) }
        AppsPage { id: apps; anchors.fill: parent; visible: mv.page === "apps"; onUpOut: topBar.focusTabs(); onMenuFor: (it) => mv.menuFor(it) }
        MediaPage { id: media; anchors.fill: parent; visible: mv.page === "media"; onUpOut: topBar.focusTabs() }
        GamesPage { id: games; anchors.fill: parent; visible: mv.page === "games"; onUpOut: topBar.focusTabs(); onMenuFor: (it) => mv.menuFor(it) }
        SearchPage { id: finder; anchors.fill: parent; visible: mv.page === "search"; onUpOut: topBar.focusTabs(); onMenuFor: (it) => mv.menuFor(it) }
        SettingsPage { id: settings; anchors.fill: parent; visible: mv.page === "settings"; onUpOut: topBar.focusTabs() }
    }

    ContextMenu {
        id: cmenu
        onChosen: (id, it) => {
            if (id === "pin") Apps.pin(it.id)
            else if (id === "unpin") Apps.unpin(it.id)
            else if (id === "left") Apps.movePin(it.id, -1)
            else if (id === "right") Apps.movePin(it.id, 1)
            else if (id === "remove") Apps.remove(it.id)
            else if (id === "open") Shell.launch(it)
            else if (id === "update") AppUpdates.update(it)
            else if (id === "check") AppUpdates.check(it)
        }
    }

    // "Who's this?" when an unlinked controller connects (Xbox-style)
    Overlay {
        id: who
        dim: false
        property string device: ""
        property string devName: ""
        Timer { id: whoTimer; interval: 12000; onTriggered: who.hide() }
        onOpenChanged: if (open) { whoTimer.restart(); Qt.callLater(function () { whoList.forceActiveFocus() }) }
        Glass {
            anchors { right: parent.right; bottom: parent.bottom; margins: 60 }
            width: Math.max(560, whoList.contentWidth + 60); height: 300
            Text { x: 30; y: 24; text: "Who’s this?"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h3; font.weight: Font.Bold }
            Text { x: 30; y: 70; text: who.devName; color: Theme.textDim; font.family: Theme.font; font.pixelSize: 22 }
            ListView {
                id: whoList
                x: 30; y: 120; height: 160; width: contentWidth
                orientation: ListView.Horizontal; spacing: 20; interactive: false; keyNavigationEnabled: true
                model: Profiles.profiles.filter(function (p) { return !p.guest }).concat([{user: "", name: "Guest", avatar: "ghost"}])
                delegate: FocusScope {
                    width: 120; height: 160; focus: ListView.isCurrentItem
                    Avatar { anchors.horizontalCenter: parent.horizontalCenter; size: 100; avatar: modelData.avatar; accent: modelData.accent || Theme.accent; ring: parent.activeFocus }
                    Text { anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter } text: modelData.name; color: Theme.text; font.family: Theme.font; font.pixelSize: 22 }
                    Keys.onPressed: (e) => {
                        if (!Theme.isSelect(e.key)) return
                        e.accepted = true
                        if (e.isAutoRepeat) return
                        who.hide()
                        if (!modelData.user) return
                        Profiles.link(modelData.user, who.device)
                        if (modelData.user !== Profiles.active) switchAsk.ask(modelData)
                    }
                }
            }
        }
    }
    ContextMenu {
        id: switchAsk
        function ask(p) { popup(p, [{id: "switch", label: "Switch to " + p.name, icon: "user"}, {id: "stay", label: "Stay as " + (Profiles.me.name || "me")}], "Switch profile?") }
        onChosen: (id, p) => { if (id === "switch") Profiles.switchTo(p.user) }
    }
    Connections {
        target: Profiles
        function onWhoIsThis(dev, name) { who.device = dev; who.devName = name; who.show() }
        function onSwitchOffer(user) {
            var p = Profiles.profiles.filter(function (x) { return x.user === user })[0]
            if (p) switchAsk.ask(p)
        }
    }
    Component.onCompleted: topBar.focusTabs()
}
