"""Remote helper for Desktop mode (faction-desktop-remote, XDG autostart in the desktop).

The TV shell isn't running in Desktop mode, so the remote's signal-only buttons (Input =
mode_switch, hold Home = quick_menu) had nobody listening. This shows a small menu for them:
Back to F4CTi0N, Steam Big Picture, Stay on the desktop.

It follows org.faction.Input's Action signals on the system bus through `gdbus monitor` and
moves through the menu with them too, so it works even when the desktop didn't give the menu
keyboard focus. Arrow/OK key presses that reach the menu window are swallowed to avoid moving twice.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

SIGNAL_RE = re.compile(r"org\.faction\.Input\.Action \('([^']*)', '([^']*)'\)")
OPEN_ACTIONS = {"mode_switch": "Switch mode", "quick_menu": "Quick menu"}
NAV = {"up": -1, "down": 1, "left": -1, "right": 1}
MONITOR = ["gdbus", "monitor", "--system", "--dest", "org.faction.Input",
           "--object-path", "/org/faction/Input"]


def parse_action(line: str) -> str | None:
    """'/org/faction/Input: org.faction.Input.Action ('mode_switch', 'dev')' -> 'mode_switch'."""
    m = SIGNAL_RE.search(line)
    return m.group(1) if m else None


def items(steam: bool | None = None) -> list[dict]:
    steam = shutil.which("steam") is not None if steam is None else steam
    out = [{"id": "tv", "label": "Back to F4CTi0N", "sub": "Leave the desktop, TV mode opens"}]
    if steam:
        out.append({"id": "steam", "label": "Steam Big Picture", "sub": "Stay on the desktop, open Steam"})
    out.append({"id": "stay", "label": "Stay on the desktop", "sub": "Close this menu"})
    return out


def command_for(item_id: str) -> list[str] | None:
    if item_id == "tv":
        return ["faction-switch", "tv"]
    if item_id == "steam":
        return ["steam", "steam://open/bigpicture"]
    return None


class MenuState:
    """Pure menu logic: which action opens/moves/chooses, so it's testable without Qt."""

    def __init__(self, steam: bool | None = None):
        self.items = items(steam)
        self.open = False
        self.title = ""
        self.index = 0

    def feed(self, action: str) -> str | None:
        """Apply one remote action. Returns the chosen item id when one is picked, "" on close."""
        if action in OPEN_ACTIONS:
            if self.open:              # pressing Input again closes it, like the TV switcher
                self.open = False
                return ""
            self.open, self.title, self.index = True, OPEN_ACTIONS[action], 0
            return None
        if not self.open:
            return None
        if action in NAV:
            self.index = max(0, min(len(self.items) - 1, self.index + NAV[action]))
        elif action == "select":
            self.open = False
            return self.items[self.index]["id"]
        elif action in ("back", "home"):
            self.open = False
            return ""
        return None


def main() -> int:
    if os.environ.get("FACTION_DESKTOP") != "1":
        return 0                       # only in F4CTi0N's Desktop mode, never in TV mode
    from PySide6.QtCore import QProcess, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    state = MenuState()

    class Menu(QWidget):
        def __init__(self):
            super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setWindowTitle("F4CTi0N")
            outer = QVBoxLayout(self)
            outer.setAlignment(Qt.AlignCenter)
            self.panel = QWidget()
            self.panel.setObjectName("panel")
            self.panel.setStyleSheet("#panel{background:rgba(14,16,24,235);border-radius:28px}")
            self.lay = QVBoxLayout(self.panel)
            self.lay.setContentsMargins(48, 40, 48, 40)
            self.lay.setSpacing(14)
            outer.addWidget(self.panel)
            self.head = QLabel()
            self.head.setStyleSheet("color:white;font-size:40px;font-weight:700")
            self.lay.addWidget(self.head)
            self.rows = []
            for it in state.items:
                lab = QLabel()
                lab.setTextFormat(Qt.RichText)
                lab.setText(f"<div style='font-size:30px;font-weight:600'>{it['label']}</div>"
                            f"<div style='font-size:20px;opacity:.7'>{it['sub']}</div>")
                lab.setMinimumWidth(620)
                self.lay.addWidget(lab)
                self.rows.append(lab)
            hint = QLabel("Arrows to move, OK to choose, Back to close")
            hint.setStyleSheet("color:#9aa0b4;font-size:18px")
            self.lay.addWidget(hint)

        def refresh(self):
            self.head.setText(state.title)
            for i, lab in enumerate(self.rows):
                on = i == state.index
                lab.setStyleSheet("color:%s;background:%s;border-radius:16px;padding:14px 22px"
                                  % ("#0e1018" if on else "white", "white" if on else "rgba(255,255,255,20)"))

        def keyPressEvent(self, e):      # remote keys arrive here too: D-Bus already moved us
            e.accept()

    menu = Menu()

    def apply(action: str):
        chosen = state.feed(action)
        if state.open:
            menu.refresh()
            if not menu.isVisible():
                menu.showFullScreen()
                menu.raise_()
                menu.activateWindow()
            return
        if menu.isVisible():
            menu.hide()
        cmd = command_for(chosen) if chosen else None
        if cmd:
            try:
                subprocess.Popen(cmd, start_new_session=True)
            except OSError as e:
                print(f"faction-desktop-remote: {cmd[0]}: {e}", file=sys.stderr)

    mon = QProcess()
    buf = {"s": ""}

    def read():
        buf["s"] += bytes(mon.readAllStandardOutput()).decode(errors="replace")
        *lines, buf["s"] = buf["s"].split("\n")
        for line in lines:
            a = parse_action(line)
            if a:
                apply(a)

    def start():
        mon.start(MONITOR[0], MONITOR[1:])

    mon.readyReadStandardOutput.connect(read)
    mon.finished.connect(lambda *_: QTimer.singleShot(2000, start))   # inputd restarted, etc.
    start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
