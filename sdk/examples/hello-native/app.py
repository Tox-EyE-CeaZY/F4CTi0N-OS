#!/usr/bin/env python3
"""Hello Native: minimal native F4CTi0N app (PySide6 / QML). Arrow keys + Enter + Esc work with every remote."""
import os
import sys

from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

QML = b"""
import QtQuick
import QtQuick.Window
Window {
  visible: true; visibility: Window.FullScreen; color: "#0b0d1a"; title: "Hello Native"
  Row {
    id: row; anchors.centerIn: parent; spacing: 40
    Repeater {
      model: ["One", "Two", "Three"]
      Rectangle {
        width: 320; height: 180; radius: 28
        color: activeFocus ? "#40ffffff" : "#1affffff"; border.color: "#60ffffff"
        scale: activeFocus ? 1.08 : 1.0; Behavior on scale { NumberAnimation { duration: 120 } }
        focus: index === 0
        KeyNavigation.right: row.children[index + 1] || null
        KeyNavigation.left: row.children[index - 1] || null
        Keys.onReturnPressed: label.text = modelData + " selected"
        Keys.onEscapePressed: Qt.quit()
        Text { anchors.centerIn: parent; text: modelData; color: "white"; font.pixelSize: 36 }
      }
    }
  }
  Text { id: label; anchors.top: row.bottom; anchors.topMargin: 40; anchors.horizontalCenter: parent.horizontalCenter
         color: "white"; font.pixelSize: 32; text: "Use your remote" }
}
"""

app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData(QML)
if not engine.rootObjects():
    sys.exit(1)
sys.exit(app.exec())
