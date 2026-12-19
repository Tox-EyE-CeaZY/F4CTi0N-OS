import QtQuick

// Titled horizontal row (Google TV). Keeps its own column index.
FocusScope {
    id: r
    property string title: ""
    property string style: "app"
    property var items: []
    property alias list: lv
    property alias currentIndex: lv.currentIndex
    signal activated(var item)
    signal menuRequested(var item)
    signal current(var item)
    readonly property var currentItemData: lv.currentIndex >= 0 && lv.currentIndex < items.length ? items[lv.currentIndex] : null
    width: parent ? parent.width : 1920
    height: header.height + 16 + lv.height

    Text {
        id: header
        x: Theme.margin
        text: r.title
        color: r.activeFocus ? Theme.text : Theme.textDim
        font.family: Theme.font; font.pixelSize: Theme.h3 - 4; font.weight: Font.DemiBold
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    ListView {
        id: lv
        y: header.height + 16
        width: r.width
        height: (r.style === "poster" ? 330 : r.style === "wide" ? 236 : r.style === "square" ? 240 : 180) + (r.style === "app" ? 30 : 110)
        orientation: ListView.Horizontal
        spacing: Theme.gap
        focus: true
        clip: false
        leftMargin: Theme.margin; rightMargin: Theme.margin
        model: r.items
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: Theme.margin
        preferredHighlightEnd: width - Theme.margin - 200
        highlightMoveDuration: Theme.normal
        highlightFollowsCurrentItem: true
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 1200
        reuseItems: true
        delegate: Card {
            item: modelData
            style: r.style
            y: 14
            onActivated: (it) => r.activated(it)
            onMenuRequested: (it) => r.menuRequested(it)
        }
        onCurrentIndexChanged: r.current(currentIndex >= 0 && currentIndex < r.items.length ? r.items[currentIndex] : null)
    }
    onActiveFocusChanged: if (activeFocus) r.current(r.currentItemData)
}
