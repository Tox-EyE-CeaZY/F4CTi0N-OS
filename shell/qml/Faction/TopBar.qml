import QtQuick

// Glass tab pill (tvOS) + profile/clock/phone on the right.
FocusScope {
    id: bar
    property var tabs: []                 // [{id, label}]
    property int currentIndex: 0
    property bool logoVisible: true
    signal tabChosen(int index)
    signal enterPage()                    // Down pressed
    signal openQr()
    signal openNotifications()
    signal openProfile()
    height: 96
    width: parent ? parent.width : 1920

    // logo slot (boot emblem lands here)
    Row {
        id: logo
        x: Theme.margin - 20; anchors.verticalCenter: parent.verticalCenter
        spacing: 12
        opacity: bar.logoVisible ? 1 : 0
        Item {
            width: 60; height: 60
            Image { source: Qt.resolvedUrl("boot/wing-a.png"); width: 60; height: 60; rotation: 270; x: 3; smooth: true }
            Image { source: Qt.resolvedUrl("boot/wing-b.png"); width: 60; height: 60; rotation: 270; x: -3; smooth: true }
        }
        Text {
            visible: !npChip.visible        // the wordmark makes room for what's playing
            text: Theme.brand
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.text; font.family: Theme.font; font.pixelSize: 30; font.weight: Font.Bold; font.letterSpacing: 1
        }
    }

    // now playing: what's on, play state, progress. Select opens the player.
    FocusScope {
        id: npChip
        visible: Player.active
        x: logo.x + 72
        // fills the gap between the logo and the tab pill, never under it
        width: Math.min(22 + npText.x + npText.implicitWidth + 26, pill.x - 24 - x)
        height: 64
        anchors.verticalCenter: parent.verticalCenter
        transform: Press { id: npPress; target: npChip }
        scale: activeFocus ? 1.06 : 1
        Behavior on scale { NumberAnimation { duration: Theme.fast } }
        Rectangle { anchors.fill: parent; radius: 32
                    color: npChip.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.10)
                    border.width: npChip.activeFocus ? 0 : 1.5; border.color: Theme.glassStroke }
        Row {
            id: npRow
            x: 22; anchors.verticalCenter: parent.verticalCenter; spacing: 14
            EqBars { playing: Player.playing; barHeight: 22; anchors.verticalCenter: parent.verticalCenter
                     color: npChip.activeFocus ? "#0b0f1d" : Theme.accent }
            Icon { visible: !Player.playing; name: "pause"; size: 26; dark: npChip.activeFocus; anchors.verticalCenter: parent.verticalCenter }
            Text {
                id: npText
                anchors.verticalCenter: parent.verticalCenter
                width: Math.max(40, Math.min(implicitWidth, npChip.width - 44 - x)); elide: Text.ElideRight
                text: Player.title + (Player.artist && Player.kind === "audio" ? "  ·  " + Player.artist : "")
                color: npChip.activeFocus ? "#0b0f1d" : Theme.text
                font.family: Theme.font; font.pixelSize: 24; font.weight: Font.DemiBold
            }
        }
        Rectangle {   // progress hairline
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 26; rightMargin: 26; bottomMargin: 6 }
            height: 3; radius: 1.5; color: Qt.rgba(1, 1, 1, 0.15); visible: Player.duration > 0
            Rectangle { height: parent.height; radius: 1.5; color: npChip.activeFocus ? "#0b0f1d" : Theme.accent
                        width: parent.width * Math.min(1, Player.position / Math.max(1, Player.duration)) }
        }
        Keys.onRightPressed: tabsRow.forceActiveFocus()
        Keys.onDownPressed: bar.enterPage()
        Keys.onPressed: (e) => {
            if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; npPress.tap(); Nav.go("nowPlaying") }
            else if (Theme.isMenu(e.key)) { e.accepted = true; Player.toggle() }      // Menu = quick play/pause
        }
        MouseArea { anchors.fill: parent; onClicked: { npPress.tap(); Nav.go("nowPlaying") } }
    }

    Glass {
        id: pill
        anchors.centerIn: parent
        height: 76
        width: tabsRow.width + 24
        radius: 38
        ListView {
            id: tabsRow
            anchors.centerIn: parent
            height: 60
            width: contentWidth
            orientation: ListView.Horizontal
            spacing: 6
            interactive: false
            focus: true
            model: bar.tabs
            currentIndex: bar.currentIndex
            keyNavigationEnabled: true
            highlightMoveDuration: Theme.normal
            highlightResizeDuration: Theme.normal
            highlight: Rectangle {
                radius: 30
                color: tabsRow.activeFocus ? "white" : Qt.rgba(1, 1, 1, 0.16)
                Behavior on color { ColorAnimation { duration: Theme.fast } }
            }
            delegate: Item {
                id: tabItem
                width: lbl.implicitWidth + 56; height: 60
                property bool cur: ListView.isCurrentItem
                Text {
                    id: lbl
                    anchors.centerIn: parent
                    text: modelData.label
                    color: tabItem.cur && tabsRow.activeFocus ? "#0b0f1d" : (tabItem.cur ? Theme.text : Theme.textDim)
                    font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold
                }
                MouseArea { anchors.fill: parent; onClicked: { tabsRow.currentIndex = index; bar.tabChosen(index) } }
            }
            onCurrentIndexChanged: if (activeFocus && currentIndex !== bar.currentIndex) bar.tabChosen(currentIndex)
            Keys.onRightPressed: (e) => { if (currentIndex === count - 1) right.forceActiveFocus(); else incrementCurrentIndex() }
            Keys.onLeftPressed: (e) => { if (currentIndex === 0 && npChip.visible) npChip.forceActiveFocus(); else decrementCurrentIndex() }
            Keys.onDownPressed: bar.enterPage()
        }
    }

    FocusScope {
        id: right
        anchors { right: parent.right; rightMargin: Theme.margin - 20; verticalCenter: parent.verticalCenter }
        width: rightRow.width; height: 76
        Row {
            id: rightRow
            spacing: 18
            anchors.verticalCenter: parent.verticalCenter
            Text {
                id: clock
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.Medium
                text: Clock.text()
                Timer { interval: 10000; running: true; repeat: true; triggeredOnStart: true
                        onTriggered: clock.text = Clock.text() }
            }
            TvButton {
                id: bellBtn; compact: true; icon: "bell"; focus: true; onClicked: bar.openNotifications()
                KeyNavigation.right: qrBtn
                Keys.onLeftPressed: tabsRow.forceActiveFocus()
                Keys.onDownPressed: bar.enterPage()
                Rectangle {     // unread marker
                    visible: Notifs.unread > 0
                    width: 20; height: 20; radius: 10; color: Theme.accent
                    border.width: 3; border.color: bellBtn.focused ? "white" : "#0b0f1d"
                    anchors { right: parent.right; top: parent.top; rightMargin: 14; topMargin: 12 }
                }
            }
            TvButton { id: qrBtn; compact: true; icon: "phone"; onClicked: bar.openQr()
                       KeyNavigation.left: bellBtn; KeyNavigation.right: avatarBtn
                       Keys.onDownPressed: bar.enterPage() }
            FocusScope {
                id: avatarBtn
                width: 72; height: 72
                Avatar {
                    anchors.centerIn: parent
                    size: 60; ring: avatarBtn.activeFocus
                    avatar: Profiles.me.avatar || "fox"; accent: Profiles.me.accent || Theme.accent
                    scale: avatarBtn.activeFocus ? 1.1 : 1
                    Behavior on scale { NumberAnimation { duration: Theme.fast } }
                    transform: Press { id: avPress; target: avatarBtn }
                }
                KeyNavigation.left: qrBtn
                Keys.onDownPressed: bar.enterPage()
                Keys.onPressed: (e) => { if (Theme.isSelect(e.key)) { e.accepted = true; if (e.isAutoRepeat) return; avPress.tap(); bar.openProfile(); e.accepted = true } }
                MouseArea { anchors.fill: parent; onClicked: { avPress.tap(); bar.openProfile() } }
            }
        }
    }
    function focusTabs() { tabsRow.forceActiveFocus() }
}
