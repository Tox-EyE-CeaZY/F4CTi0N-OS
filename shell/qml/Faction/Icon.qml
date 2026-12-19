import QtQuick
import QtQuick.Effects

Image {
    property string name
    property int size: 40
    property bool dark: false          // draw dark (on white focused surfaces)
    source: name ? Theme.icon(name) : ""
    sourceSize: Qt.size(size * 2, size * 2)
    width: size; height: size
    smooth: true
    layer.enabled: dark
    layer.effect: MultiEffect { brightness: -1.0 }
}
