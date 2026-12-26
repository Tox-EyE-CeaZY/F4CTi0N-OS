import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QColor, QGuiApplication, QImage

from faction_shell.tilecolor import TileColor, edge_color


def _icon(tmp_path, edge, center, name="i.png", alpha=255):
    app = QGuiApplication.instance() or QGuiApplication([])
    img = QImage(100, 100, QImage.Format_ARGB32)
    img.fill(QColor(edge))
    for x in range(30, 70):
        for y in range(30, 70):
            img.setPixelColor(x, y, QColor(center))
    p = tmp_path / name
    img.save(str(p))
    return str(p), app


def test_edge_color_uses_border_not_center(tmp_path):
    path, _ = _icon(tmp_path, "#ffd800", "#000000")
    assert edge_color(path) == "#ffd800"
    assert TileColor().edge(path) == "#ffd800"


def test_transparent_border_has_no_edge_color(tmp_path):
    path, _ = _icon(tmp_path, "#00000000", "#ff0000")
    assert edge_color(path) == ""
    assert edge_color(str(tmp_path / "missing.png")) == ""
