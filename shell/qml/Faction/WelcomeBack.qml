import QtQuick

// After a wake: covers everything until OK. Looks like a greeting, works as a "the TV really is on" check.
// Input is routed by the shell (InputWatcher / Input actions), not by focus: OK continues, Power resends
// On to the TV, nothing else gets through. No OK in time -> back to sleep (Power.welcomeLeft counts down).
Item {
    id: wb
    anchors.fill: parent
    z: 990
    visible: opacity > 0.01
    opacity: Power.welcoming ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
    property bool retried: false
    Connections {
        target: Power
        function onWelcomeRetried() { wb.retried = true; retryHint.restart() }
    }
    Timer { id: retryHint; interval: 3000; onTriggered: wb.retried = false }

    Rectangle {
        anchors.fill: parent; anchors.margins: -1200
        color: "#060810"          // opaque: a clean greeting, not a dimmed app
    }
    MouseArea { anchors.fill: parent; anchors.margins: -1200; hoverEnabled: true; onClicked: Power.confirmWake() }

    Column {
        anchors.centerIn: parent
        spacing: 34
        Avatar {
            anchors.horizontalCenter: parent.horizontalCenter
            size: 170; ring: true
            avatar: Profiles.me.avatar || "fox"; accent: Profiles.me.accent || Theme.accent
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: Profiles.me.name && !Profiles.me.guest ? "Welcome back, " + Profiles.me.name : "Welcome back"
            color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h1 + 16; font.weight: Font.Bold
        }
        // Drawn as a focused button without taking focus, so whatever had focus keeps it after OK.
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: label.implicitWidth + 120; height: 84; radius: height / 2
            color: "white"
            Rectangle {
                anchors.fill: parent; anchors.margins: -6; radius: height / 2
                color: "transparent"; border.width: 3; border.color: Theme.accent; opacity: 0.9
            }
            Text {
                id: label
                anchors.centerIn: parent
                text: "Continue"
                color: "#0b0f1d"; font.family: Theme.font; font.pixelSize: Theme.body; font.weight: Font.DemiBold
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: wb.retried ? "Sent power to the TV again" : "TV still off? Press Power again."
            color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Going back to sleep in " + Power.welcomeLeft + " s"
            color: Theme.textDim; opacity: 0.7; font.family: Theme.font; font.pixelSize: Theme.small - 2
        }
    }
}
