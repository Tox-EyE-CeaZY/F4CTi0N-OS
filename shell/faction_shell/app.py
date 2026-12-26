"""Entry point: `python3 -m faction_shell [--mock] [--greeter] [--tier full|lite] [--windowed]`."""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
QML_DIR = Path(os.environ.get("FACTION_SHELL_QML", HERE.parent / "qml"))

# Dev checkout: make `faction` (src/) importable.
_src = HERE.parent.parent / "src"
if (_src / "faction").is_dir() and str(_src) not in sys.path:
    sys.path.insert(0, str(_src))


def parse(argv):
    p = argparse.ArgumentParser(prog="faction-shell")
    p.add_argument("--mock", action="store_true", default=os.environ.get("FACTION_SHELL_MOCK") == "1",
                   help="serve absent daemons with mock data")
    p.add_argument("--greeter", action="store_true", help="profile picker mode (greetd)")
    p.add_argument("--setup", action="store_true", help="force the first-boot setup wizard")
    p.add_argument("--tier", choices=("full", "lite"))
    p.add_argument("--windowed", action="store_true", help="window instead of fullscreen (dev)")
    p.add_argument("--size", default="1280x720", help="window size with --windowed")
    p.add_argument("--no-dbus", action="store_true", help="don't connect to D-Bus (tests)")
    p.add_argument("--screenshot", help="save a PNG after --screenshot-delay ms and quit (dev/CI)")
    p.add_argument("--screenshot-delay", type=int, default=2500)
    p.add_argument("--page", default="", help="open this page/overlay first (dev): home apps media games settings "
                                                 "qr pairing osk install whatsnew quick")
    p.add_argument("--keys", default="", help="dev: comma list of keys to press after start "
                                              "(up,down,left,right,enter,esc,home,menu,text:abc)")
    p.add_argument("--session-cmd", default="faction-session", help="greeter: command greetd starts")
    return p.parse_args(argv[1:])


def _log_to_file():
    """The TV session sends the shell's stderr to tty1, where nobody can read it after a freeze. Keep a copy
    in ~/.local/state/faction/shell.log (five 2 MB files, so a capture after a restart still finds the
    earlier session), QML warnings included."""
    from logging.handlers import RotatingFileHandler
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "faction"
    try:
        state.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(state / "shell.log", maxBytes=2 << 20, backupCount=4, encoding="utf-8")
    except OSError:
        return
    h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(h)
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except ImportError:
        return
    qt = logging.getLogger("qt")
    levels = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}

    def handler(kind, ctx, msg):
        qt.log(levels.get(kind, logging.WARNING), "%s", msg)
    qInstallMessageHandler(handler)


def main(argv=None) -> int:
    args = parse(argv or sys.argv)
    args.greeter = args.greeter or os.environ.get("FACTION_GREETER") == "1"
    logging.basicConfig(level=os.environ.get("FACTION_LOG", "INFO"),
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    _log_to_file()
    from . import tier as tiermod
    from .profiles import safe_mode_requested
    tier = tiermod.detect(args.tier)
    if tier == "lite":
        # nouveau on old Macs: basic render loop, no MSAA, fewer threads
        os.environ.setdefault("QSG_RENDER_LOOP", "basic")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

    from PySide6.QtCore import QUrl, QTimer, Qt
    from PySide6.QtGui import QGuiApplication, QFontDatabase, QFont
    from PySide6.QtQml import QQmlApplicationEngine

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("faction-shell")
    app.setOrganizationName("F4CTi0N")
    fonts = QML_DIR / "Faction" / "fonts"
    if fonts.is_dir():
        for f in fonts.glob("*.[ot]tf"):
            QFontDatabase.addApplicationFont(str(f))

    from .bus import Bus
    from .providers import Providers
    from .backend import Shell
    from .greetd import Greeter

    bus = Bus(mock=args.mock, connect=not args.no_dbus)
    providers = Providers(use_mock=args.mock)
    shell = Shell(bus, tier, args.mock, providers, greeter=args.greeter,
                  safe_mode=safe_mode_requested())
    greeter = Greeter(cmd=args.session_cmd.split(), sock_path=None if not args.mock else "")
    if not args.greeter and not args.no_dbus:
        bus.export_shell(shell)

    from .sfx import Sfx
    sfx = Sfx(shell.settings, shell.power_, QML_DIR / "Faction" / "sounds", app)

    engine = QQmlApplicationEngine()
    engine.addImportPath(str(QML_DIR))
    from .pip import PipImages
    engine.addImageProvider("pip", PipImages(shell.pip))
    ctx = engine.rootContext()
    from .tilecolor import TileColor
    tilecolor = TileColor(app)
    for name, obj in {
        "Shell": shell, "Apps": shell.apps, "Media": shell.media, "Devices": shell.devices,
        "Prompts": shell.prompts, "Remote": shell.remote, "Updates": shell.updates, "Osk": shell.osk,
        "Net": shell.network, "Settings": shell.settings, "Profiles": shell.profiles,
        "Changelog": shell.changelog, "Greeter": greeter, "Modes": shell.modes, "Power": shell.power_, "Clock": shell.clock,
        "Jellyfin": shell.jellyfin, "Sfx": sfx, "Player": shell.player, "Volume": shell.volume, "LiveTV": shell.livetv, "Store": shell.store, "AppUpdates": shell.app_updates,
        "Pip": shell.pip, "TileColor": tilecolor, "Notifs": shell.notifications,
    }.items():
        ctx.setContextProperty(name, obj)
    w, h = (int(x) for x in args.size.lower().split("x"))
    ctx.setContextProperty("Launch", {
        "windowed": args.windowed, "width": w, "height": h, "page": args.page,
        "setup": args.setup, "screenshot": bool(args.screenshot),
        "preselect": os.environ.get("FACTION_GREETER_PRESELECT", "")})
    from .backend import InputWatcher
    watcher = InputWatcher(shell.power_, app)
    app.installEventFilter(sfx)        # installed first = runs last (after the watcher and the focus rescue)
    from .focusfix import install as install_focus_rescue
    _focus_rescue = install_focus_rescue(app)   # keys at a window Qt hasn't activated: refocus, replay
    app.installEventFilter(watcher)    # runs first: it swallows wake presses
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    if not engine.rootObjects():
        logging.error("failed to load QML")
        return 1
    window = engine.rootObjects()[0]
    sfx.attach(window)
    if not args.screenshot:
        QTimer.singleShot(1500, sfx.preload)

    if args.page in ("pip", "quickpip"):
        shell.pip.demo(os.environ.get("FACTION_PIP_DEMO", ""))
    # Fill data after the first frame so the boot handoff frame is never delayed.
    QTimer.singleShot(0, shell.start)
    from PySide6.QtQuick import QQuickWindow
    overlay = window.findChild(QQuickWindow, "appOverlay")
    if overlay is not None:
        # menus over a running app: per-pixel alpha so the app shows around them (set before it exists)
        fmt = overlay.format()
        fmt.setAlphaBufferSize(8)
        overlay.setFormat(fmt)
    else:
        logging.warning("app overlay window missing: menus will raise the shell over apps")
    if _focus_rescue is not None:
        _focus_rescue.attach(window, overlay, None if args.no_dbus else bus,
                             on_lost=lambda: providers.focus_shell(),
                             app_in_front=providers.front_known)
    if app.platformName() == "xcb" and tier == "full":
        providers.tag_shell(int(window.winId()))
        if overlay is not None and not args.greeter:
            shell.set_app_overlay(int(overlay.winId()))

    if args.keys:
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        names = {"up": Qt.Key_Up, "down": Qt.Key_Down, "left": Qt.Key_Left, "right": Qt.Key_Right,
                 "enter": Qt.Key_Return, "esc": Qt.Key_Escape, "home": Qt.Key_HomePage, "menu": Qt.Key_Menu,
                 "bksp": Qt.Key_Backspace}

        def press(k):
            if k.startswith("text:"):
                for ch in k[5:]:
                    for t in (QEvent.KeyPress, QEvent.KeyRelease):
                        QGuiApplication.sendEvent(window, QKeyEvent(t, 0, Qt.NoModifier, ch))
                return
            if k.startswith("action:"):   # org.faction.Input.Action, as inputd would send it
                bus.factionSignal.emit("Input", "Action", [k[7:], "dev:remote"])
                return
            if k.startswith("btn:"):   # raw controller button (passkeys)
                shell.button.emit(k[4:], "dev:pad")
                return
            code = names[k]
            for t in (QEvent.KeyPress, QEvent.KeyRelease):
                QGuiApplication.sendEvent(window, QKeyEvent(t, code, Qt.NoModifier))
        for i, k in enumerate(x for x in args.keys.split(",") if x):
            QTimer.singleShot(1200 + i * 220, lambda k=k: press(k))

    if args.screenshot:
        # QML grabs its own content (works offscreen too) and quits
        QTimer.singleShot(args.screenshot_delay, lambda: window.setProperty("screenshotPath", args.screenshot))
        QTimer.singleShot(args.screenshot_delay + 8000, app.quit)

    app.aboutToQuit.connect(shell.pip.stop)            # stop the screencast in the YouTube app
    app.aboutToQuit.connect(shell.player.shutdown)     # music stops with the shell (profile switch)
    return app.exec()
