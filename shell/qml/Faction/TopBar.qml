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
            text: Theme.brand
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.text; font.family: Theme.font; font.pixelSize: 30; font.weight: Font.Bold; font.letterSpacing: 1
        }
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
                text: Qt.formatTime(new Date(), Locale.ShortFormat)
                Timer { interval: 10000; running: true; repeat: true; triggeredOnStart: true
                        onTriggered: clock.text = Qt.formatTime(new Date(), Qt.locale().timeFormat(Locale.ShortFormat)) }
            }
            TvButton { id: qrBtn; compact: true; icon: "phone"; focus: true; onClicked: bar.openQr()
                       KeyNavigation.right: avatarBtn
                       Keys.onLeftPressed: tabsRow.forceActiveFocus()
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
