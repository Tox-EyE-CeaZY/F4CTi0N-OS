import QtQuick

GridView {
    id: grid
    required property int columns
    signal upOut()
    anchors.horizontalCenter: parent.horizontalCenter
    width: columns * cellWidth
    height: parent.height - y
    clip: true
    keyNavigationEnabled: true

    // Shift only the incomplete last row. Match vertical navigation to its visual columns.
    function rowSize(i) {
        return Math.min(columns, count - Math.floor(i / columns) * columns)
    }
    function rowInset(i) {
        return (columns - rowSize(i)) * cellWidth / 2
    }
    function verticalStep(direction) {
        const start = (Math.floor(currentIndex / columns) + direction) * columns
        if (start < 0) { upOut(); return }
        if (start >= count) return
        const target = currentIndex % columns + (rowSize(start) - rowSize(currentIndex)) / 2
        currentIndex = start + Math.max(0, Math.min(rowSize(start) - 1, Math.round(target)))
    }
    Keys.onUpPressed: verticalStep(-1)
    Keys.onDownPressed: verticalStep(1)
}
