import QtQuick

Overlay {
    id: iv
    z: 85
    property var items: []
    property int index: 0
    readonly property var cur: items[index] || null
    function view(item) {
        items = Media.items.filter(function (x) { return x.kind === "image" })
        index = Math.max(0, items.map(function (x) { return x.path }).indexOf(item.path))
        show()
    }
    Rectangle { anchors.fill: parent; color: "black" }
    Image {
        anchors.fill: parent
        source: iv.cur ? "file://" + iv.cur.path : ""
        fillMode: Image.PreserveAspectFit
        asynchronous: true; autoTransform: true
        sourceSize.width: 1920 * 2
    }
    Text {
        anchors { left: parent.left; bottom: parent.bottom; margins: 60 }
        text: iv.cur ? iv.cur.title + "   " + (iv.index + 1) + " / " + iv.items.length : ""
        color: "white"; font.family: Theme.font; font.pixelSize: Theme.small; style: Text.Outline; styleColor: "#000"
    }
    Keys.onLeftPressed: index = (index - 1 + items.length) % Math.max(1, items.length)
    Keys.onRightPressed: index = (index + 1) % Math.max(1, items.length)
}
