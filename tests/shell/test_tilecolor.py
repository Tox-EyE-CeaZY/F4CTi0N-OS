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


def test_round_icon_uses_its_own_edge(tmp_path):
    app = QGuiApplication.instance() or QGuiApplication([])
    from PySide6.QtGui import QPainter
    img = QImage(100, 100, QImage.Format_ARGB32)
    img.fill(QColor("#00000000"))
    q = QPainter(img)
    q.setBrush(QColor("#0064ff")); q.setPen(QColor("#0064ff")); q.drawEllipse(0, 0, 99, 99)
    q.setBrush(QColor("#ffffff")); q.drawEllipse(30, 30, 40, 40)
    q.end()
    p = tmp_path / "round.png"; img.save(str(p))
    c = edge_color(str(p))
    r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
    assert b > 200 and r < 40, c


def test_small_logo_on_transparent_has_no_edge_color(tmp_path):
    app = QGuiApplication.instance() or QGuiApplication([])
    img = QImage(100, 100, QImage.Format_ARGB32)
    img.fill(QColor("#00000000"))
    for x in range(40, 60):
        for y in range(40, 60):
            img.setPixelColor(x, y, QColor("#ff0000"))
    p = tmp_path / "logo.png"; img.save(str(p))
    assert edge_color(str(p)) == ""
