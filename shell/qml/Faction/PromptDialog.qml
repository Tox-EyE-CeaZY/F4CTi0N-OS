import QtQuick

// Install prompts (risk-aware) and generic org.faction.Shell.Prompt dialogs.
Overlay {
    id: pd
    z: 80
    closeOnBack: false
    readonly property var p: Prompts.current
    readonly property bool isInstall: p.kind === "install"
    readonly property string risk: isInstall ? (p.risk || "safe") : "safe"
    readonly property bool unsafe: risk === "unsafe"
    property real hold: 0

    Connections {
        target: Prompts
        function onCurrentChanged() {
            if (Prompts.current && Prompts.current.pid) { pd.hold = 0; pd.show(); Qt.callLater(function () { buttons.currentIndex = pd.unsafe ? 1 : 0; buttons.forceActiveFocus() }) }
            else pd.hide()
        }
    }
    function answer(choice) { Prompts.answer(choice) }

    // unsafe: red full-screen wash
    Rectangle {
        anchors.fill: parent
        visible: pd.unsafe
        gradient: Gradient {
            GradientStop { position: 0; color: "#3b0610" }
            GradientStop { position: 1; color: "#12020a" }
        }
        opacity: 0.96
    }

    Glass {
        id: card
        anchors.centerIn: parent
        width: pd.unsafe ? 1300 : 1080
        height: body.height + 120
        tintColor: pd.risk === "caution" ? "#fbbf24" : (pd.unsafe ? "#f43f5e" : "white")
        tint: pd.risk === "safe" ? 1 : 2.2
        Column {
            id: body
            x: 56; y: 56; width: parent.width - 112
            spacing: 22
            Row {
                spacing: 28
                Rectangle {
                    visible: pd.isInstall
                    width: 140; height: 140; radius: 32
                    color: pd.unsafe ? Theme.bad : Theme.accent
                    Image { anchors.fill: parent; anchors.margins: 0; visible: status === Image.Ready; fillMode: Image.PreserveAspectCrop
                            source: pd.p.manifest && pd.p.manifest.icon_url ? pd.p.manifest.icon_url : "" }
                    Icon { anchors.centerIn: parent; size: 72; name: pd.unsafe ? "warning" : "download" }
                }
                Column {
                    width: body.width - 170; spacing: 6
                    anchors.verticalCenter: parent.verticalCenter
                    Text { text: pd.p.title || ""; width: parent.width; wrapMode: Text.WordWrap
                           color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.h2; font.weight: Font.Bold }
                    Text { visible: pd.isInstall
                           text: [pd.p.manifest ? "Version " + (pd.p.manifest.version || "?") : "", pd.p.origin || "",
                                  pd.p.verified ? "Verified" : "Unverified source"].filter(function (x) { return x }).join("  ·  ")
                           color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
                }
            }
            Text { visible: !!pd.p.body; text: pd.p.body || ""; width: parent.width; wrapMode: Text.WordWrap; maximumLineCount: 5; elide: Text.ElideRight
                   color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.body }
            // risk notices (docs/PACKAGE-FORMAT.md)
            Rectangle {
                visible: pd.isInstall && (pd.risk !== "safe" || (pd.p.warnings || []).length > 0)
                width: parent.width; height: riskText.height + 40; radius: 20
                color: pd.unsafe ? Qt.rgba(0.96, 0.25, 0.37, 0.22) : Qt.rgba(0.98, 0.75, 0.14, 0.18)
                border.color: pd.unsafe ? Theme.bad : Theme.warn; border.width: 2
                Row {
                    x: 22; y: 20; spacing: 16
                    Icon { name: "warning"; size: 40 }
                    Text {
                        id: riskText
                        width: body.width - 110; wrapMode: Text.WordWrap
                        color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.small + 2
                        // The package service's own warnings (src/faction/pkg/risk.py), else a summary.
                        text: (pd.p.warnings || []).length ? pd.p.warnings.join("\n")
                              : pd.unsafe
                              ? "This can break " + Theme.brand + " or change it in ways that stop it working. Updates to " + Theme.brand + " may also break it."
                              : "This add-on runs code in the background and can change what you see."
                    }
                }
            }
            // release notes on updates
            Text { visible: !!pd.p.notes; text: "What’s new: " + (pd.p.notes || ""); width: parent.width; wrapMode: Text.WordWrap; maximumLineCount: 6; elide: Text.ElideRight
                   color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.small }
            ListView {
                id: buttons
                width: parent.width; height: 92
                orientation: ListView.Horizontal; spacing: 18; interactive: false
                model: pd.p.options || []
                keyNavigationEnabled: true
                delegate: TvButton {
                    property bool confirm: pd.isInstall && index === 0
                    text: confirm && pd.unsafe ? (pd.hold > 0 ? "Keep holding…" : "Hold Select to install anyway") : modelData
                    primary: index === 0
                    danger: confirm && pd.unsafe
                    progress: confirm && pd.unsafe ? pd.hold : -1
                    focus: ListView.isCurrentItem
                    onClicked: if (!(confirm && pd.unsafe)) pd.answer(modelData)
                    Keys.onPressed: (e) => {
                        if (confirm && pd.unsafe && Theme.isSelect(e.key)) { if (!e.isAutoRepeat) holdAnim.restart(); e.accepted = true }
                        else if (Theme.isBack(e.key)) { pd.answer(pd.isInstall ? "Not now" : ""); e.accepted = true }
                    }
                    Keys.onReleased: (e) => { if (confirm && pd.unsafe && Theme.isSelect(e.key) && !e.isAutoRepeat) { holdAnim.stop(); pd.hold = 0 } }
                }
            }
            Text { visible: pd.unsafe; text: "Shown again whenever this add-on updates. Hold Back + Home for 10 s to start in Safe Mode."
                   color: Theme.textFaint; font.family: Theme.font; font.pixelSize: 22 }
        }
    }
    NumberAnimation {
        id: holdAnim
        target: pd; property: "hold"; from: 0; to: 1; duration: 2000
        onFinished: if (pd.hold >= 1) pd.answer("Install")
    }
}
