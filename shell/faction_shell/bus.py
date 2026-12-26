"""D-Bus bridge for the shell.

dbus-fast (same API as dbus-next, which is used as a fallback) runs on an
asyncio loop in a background thread; replies and signals are handed to the Qt
main thread through queued Qt signals. An async library is needed because
org.faction.Shell.Prompt must reply only after the user answers.

Device daemons (Input, Pairing, Media, Remote, Updater, Accounts, Packages) live
on the SYSTEM bus; per-profile ones (Shell, Downloads) on the SESSION bus
(docs/USERS.md §4). Components that are not on their bus are served by mocks
(faction_shell.mock) in mock mode, otherwise calls fail softly with an error.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import threading
import time
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal, Slot, QTimer

log = logging.getLogger("faction.shell.bus")

PREFIX = "org.faction."
FIRST_TIMEOUT_S = 2.0                       # per bus, before the shell's first frame
RETRY_TIMEOUT_S = 10.0
RETRY_MIN_S, RETRY_MAX_S = 1.0, 30.0
try:
    from faction.common.bus import SYSTEM_COMPONENTS
except Exception:  # keep the shell importable without src/ (or without dbus-fast)
    SYSTEM_COMPONENTS = {"Input", "Pairing", "Media", "Remote", "Updater", "Accounts", "Packages", "Network"}
SYSTEM_COMPONENTS = set(SYSTEM_COMPONENTS) | {"Accounts", "Network", "Power", "Clock", "Console", "Desktop"}

HAVE_DBUS = True
try:
    from dbus_fast import BusType, Message, MessageType, Variant
    from dbus_fast.aio import MessageBus
    from dbus_fast.service import ServiceInterface, method, signal as dbus_signal
except ImportError:  # pragma: no cover
    try:
        from dbus_next import BusType, Message, MessageType, Variant
        from dbus_next.aio import MessageBus
        from dbus_next.service import ServiceInterface, method, signal as dbus_signal
    except ImportError:
        HAVE_DBUS = False


def bus_kind(comp: str) -> str:
    return "system" if comp in SYSTEM_COMPONENTS else "session"


def signature_of(args) -> str:
    sig = ""
    for a in args:
        if isinstance(a, bool):
            sig += "b"
        elif isinstance(a, int):
            sig += "i"
        elif isinstance(a, float):
            sig += "d"
        else:
            sig += "s"
    return sig


def unvariant(v):
    if HAVE_DBUS and isinstance(v, Variant):
        return unvariant(v.value)
    if isinstance(v, dict):
        return {k: unvariant(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unvariant(x) for x in v]
    return v


class Bus(QObject):
    """Single gateway for every D-Bus interaction of the shell."""

    factionSignal = Signal(str, str, list)          # (component, member, args) real or mocked
    availabilityChanged = Signal(str, bool)       # (component, up)
    callFailed = Signal(str, str)                 # (comp.member, error) for calls nobody waits on
    systemSignal = Signal(str, str, str, list)    # (path, interface, member, args) non-faction system signals
    _reply = Signal(int, object, str)
    _sig = Signal(str, str, list)
    _sys = Signal(str, str, str, list)
    _avail = Signal(str, bool)

    def __init__(self, mock: bool = False, connect: bool = True, parent=None):
        super().__init__(parent)
        self.mock_enabled = mock
        self.available: set[str] = set()
        self._callbacks: dict[int, Callable] = {}
        self._unwatched: dict[int, str] = {}
        self._ids = itertools.count(1)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._buses: dict[str, Any] = {}
        self._shell_iface = None
        self._mocks = {}
        self._reply.connect(self._on_reply)
        self._sig.connect(self.factionSignal)
        self._sys.connect(self.systemSignal)
        self._avail.connect(self._on_avail)
        if mock:
            from . import mock as mockmod
            self._mocks = mockmod.build_all(self._emit_mock)
        if connect and HAVE_DBUS:
            self._ready = threading.Event()
            threading.Thread(target=self._thread, name="faction-dbus", daemon=True).start()
            self._ready.wait(3.0)

    # ---------- thread / connection ----------
    def _thread(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        kinds = (("session", BusType.SESSION), ("system", BusType.SYSTEM))
        for kind, bt in kinds:
            self._loop.run_until_complete(self._try_connect(kind, bt, FIRST_TIMEOUT_S))
        self._ready.set()
        # A slow first boot can miss the first try; without a bus every device service reads as
        # "unavailable" for the whole session (e.g. "Couldn't create profile: Accounts unavailable").
        for kind, bt in kinds:
            if kind not in self._buses:
                self._loop.create_task(self._keep_trying(kind, bt))
        self._loop.run_forever()

    async def _try_connect(self, kind, bus_type, timeout) -> bool:
        try:
            await asyncio.wait_for(self._connect(kind, bus_type), timeout)
            return True
        except Exception as e:
            bus = self._buses.pop(kind, None)
            if bus is not None:
                try:
                    bus.disconnect()
                except Exception:
                    pass
            log.warning("%s bus unavailable: %s", kind, e or type(e).__name__)
            return False

    async def _keep_trying(self, kind, bus_type):
        delay = RETRY_MIN_S
        while kind not in self._buses:
            await asyncio.sleep(delay)
            if await self._try_connect(kind, bus_type, RETRY_TIMEOUT_S):
                log.info("%s bus connected", kind)
                return
            delay = min(delay * 2, RETRY_MAX_S)

    async def _connect(self, kind, bus_type):
        bus = await MessageBus(bus_type=bus_type).connect()
        self._buses[kind] = bus
        bus.add_message_handler(self._message_handler(kind))
        await self._dbus(bus, "AddMatch", "s", ["type='signal',path_namespace='/org/faction'"])
        await self._dbus(bus, "AddMatch", "s", [
            "type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0namespace='org.faction'"])
        names = await self._dbus(bus, "ListNames", "", [])
        for n in (names or [[]])[0]:
            if n.startswith(PREFIX) and bus_kind(n[len(PREFIX):]) == kind:
                self._avail.emit(n[len(PREFIX):], True)

    def _message_handler(self, kind):
        # dbus-fast >= 5 rejects handlers with more than one parameter (even a defaulted one,
        # as in `lambda m, k=kind: ...`); that left the shell with no bus at all, so every
        # device service read as "unavailable" ("Couldn't create profile: Accounts unavailable").
        def handler(msg):
            self._on_message(kind, msg)
        return handler

    async def _dbus(self, bus, member, sig, body):
        reply = await bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                       interface="org.freedesktop.DBus", member=member,
                                       signature=sig, body=body))
        return reply.body if reply and reply.message_type == MessageType.METHOD_RETURN else None

    def _on_message(self, kind, msg):
        if msg.message_type != MessageType.SIGNAL:
            return
        if msg.member == "NameOwnerChanged" and msg.interface == "org.freedesktop.DBus":
            name, _old, new = msg.body
            if name.startswith(PREFIX) and bus_kind(name[len(PREFIX):]) == kind:
                self._avail.emit(name[len(PREFIX):], bool(new))
            return
        body = [unvariant(b) for b in msg.body]
        if msg.path and msg.path.startswith("/org/faction/"):
            comp = msg.path.rsplit("/", 1)[-1]
            if comp == "Input" and msg.member == "Action":
                # When it arrived, taken here on the bus thread: the Qt thread can be busy for a
                # moment (a page switch on Home), and timing presses there missed double-taps.
                body.append(time.monotonic())
            if comp != "Shell":
                self._sig.emit(comp, msg.member, body)
        elif kind == "system":
            self._sys.emit(msg.path or "", msg.interface or "", msg.member or "", body)

    @Slot(str, bool)
    def _on_avail(self, comp, up):
        was = comp in self.available
        (self.available.add if up else self.available.discard)(comp)
        if was != up:
            self.availabilityChanged.emit(comp, up)

    def _emit_mock(self, comp, member, *args):
        if comp not in self.available:
            QTimer.singleShot(0, lambda: self.factionSignal.emit(comp, member, list(args)))

    # ---------- calls ----------
    def call(self, comp: str, member: str, *args, cb: Callable[[Any, str], None] | None = None):
        """Call org.faction.<comp>.<member>(*args) on the right bus. cb(result, error) runs on the Qt thread."""
        token = self._register(cb, f"{comp}.{member}")
        bus = self._buses.get(bus_kind(comp))
        if comp in self.available and bus is not None:
            name = PREFIX + comp
            msg = Message(destination=name, path="/org/faction/" + comp, interface=name, member=member,
                          signature=signature_of(args), body=list(args))
            asyncio.run_coroutine_threadsafe(self._send(token, bus, msg), self._loop)
        elif comp in self._mocks:
            try:
                res, err = self._mocks[comp].handle(member, list(args)), ""
            except Exception as e:
                res, err = None, str(e)
            QTimer.singleShot(0, lambda: self._on_reply(token, res, err))
        else:
            QTimer.singleShot(0, lambda: self._on_reply(token, None, f"{comp} unavailable"))
        return token

    def call_json(self, comp, member, *args, cb=None, default=None):
        def done(res, err):
            if cb is None:
                return
            if err or res is None:
                cb(default, err or "")
                return
            try:
                cb(json.loads(res) if isinstance(res, str) else res, "")
            except ValueError as e:
                cb(default, f"bad JSON from {comp}.{member}: {e}")
        return self.call(comp, member, *args, cb=done)

    def has_system(self) -> bool:
        return "system" in self._buses

    def call_system(self, dest, path, iface, member, signature="", body=(), cb=None):
        """Raw call on the system bus (logind etc.)."""
        token = self._register(cb)
        bus = self._buses.get("system")
        if bus is None:
            QTimer.singleShot(0, lambda: self._on_reply(token, None, "system bus unavailable"))
        else:
            msg = Message(destination=dest, path=path, interface=iface, member=member,
                          signature=signature, body=list(body))
            asyncio.run_coroutine_threadsafe(self._send(token, bus, msg), self._loop)
        return token

    def submit(self, coro_factory, cb=None):
        """Run coro_factory(system_bus) on the D-Bus loop; cb(result, error) on the Qt thread."""
        token = self._register(cb)
        bus = self._buses.get("system")
        if bus is None or self._loop is None:
            QTimer.singleShot(0, lambda: self._on_reply(token, None, "system bus unavailable"))
            return token

        async def run():
            try:
                self._reply.emit(token, await coro_factory(bus), "")
            except Exception as e:
                self._reply.emit(token, None, str(e) or type(e).__name__)
        asyncio.run_coroutine_threadsafe(run(), self._loop)
        return token

    def _register(self, cb, label=""):
        token = next(self._ids)
        if cb:
            self._callbacks[token] = cb
        elif label:
            self._unwatched[token] = label
        return token

    async def _send(self, token, bus, msg):
        try:
            reply = await bus.call(msg)
            if reply.message_type == MessageType.ERROR:
                self._reply.emit(token, None, f"{reply.error_name}: {reply.body[0] if reply.body else ''}")
            else:
                body = [unvariant(b) for b in reply.body]
                self._reply.emit(token, body[0] if len(body) == 1 else (body or None), "")
        except Exception as e:
            self._reply.emit(token, None, str(e))

    @Slot(int, object, str)
    def _on_reply(self, token, res, err):
        cb = self._callbacks.pop(token, None)
        label = self._unwatched.pop(token, "")
        if label and err:   # fire-and-forget button actions used to fail with no sign at all
            log.warning("%s failed: %s", label, err)
            self.callFailed.emit(label, err)
        if cb:
            try:
                cb(res, err)
            except Exception:
                log.exception("callback failed")

    def has_system(self) -> bool:
        return "system" in self._buses

    def is_live(self, comp):
        return comp in self.available

    def is_reachable(self, comp):
        return comp in self.available or comp in self._mocks

    # ---------- org.faction.Shell export (session bus) ----------
    def export_shell(self, handler) -> bool:
        """handler: notify(t,b,i), show_osk(ctx), hide_osk(), prompt(json, resolve), switch_to_desktop()."""
        if "session" not in self._buses:
            return False
        fut = asyncio.run_coroutine_threadsafe(self._export(handler), self._loop)
        try:
            return fut.result(3.0)
        except Exception as e:
            log.warning("could not export org.faction.Shell: %s", e)
            return False

    async def _export(self, handler):
        bus = self._buses["session"]
        iface = make_shell_interface(handler, self._loop)
        bus.export("/org/faction/Shell", iface)
        await bus.request_name("org.faction.Shell")
        self._shell_iface = iface
        await self._export_notifications(bus, handler)
        return True

    async def _export_notifications(self, bus, handler):
        """Own org.freedesktop.Notifications in the TV session: app notifications -> toasts."""
        from . import notifications
        if not notifications.wanted():
            return
        try:
            try:
                from dbus_fast.constants import NameFlag, RequestNameReply
            except ImportError:  # pragma: no cover
                from dbus_next.constants import NameFlag, RequestNameReply
            from PySide6.QtCore import QMetaObject, Qt, QCoreApplication

            def show(t, b, i):
                helper = _Invoker(handler.notify, (t, b, i))
                helper.moveToThread(QCoreApplication.instance().thread())
                _Invoker.keep.add(helper)
                QMetaObject.invokeMethod(helper, "run", Qt.QueuedConnection)
            iface = notifications.make_interface(show, self._loop)
            bus.export(notifications.PATH, iface)
            # REPLACE_EXISTING: a leftover server from Desktop mode doesn't get the TV session's
            # notifications. ALLOW_REPLACEMENT: a desktop's own server can still take the name.
            reply = await bus.request_name(
                notifications.NAME,
                NameFlag.ALLOW_REPLACEMENT | NameFlag.REPLACE_EXISTING | NameFlag.DO_NOT_QUEUE)
            if reply in (RequestNameReply.PRIMARY_OWNER, RequestNameReply.ALREADY_OWNER):
                log.info("serving %s: app notifications show as toasts", notifications.NAME)
            else:
                log.warning("%s is owned by another server (%s); app notifications won't be toasts",
                            notifications.NAME, reply)
        except Exception as e:
            log.warning("could not serve %s: %s", "org.freedesktop.Notifications", e)

    def emit_shell(self, member: str, *args):
        """Emit a signal on org.faction.Shell (e.g. OSKChanged)."""
        if self._shell_iface is not None and self._loop:
            self._loop.call_soon_threadsafe(lambda: getattr(self._shell_iface, member)(*args))


def make_shell_interface(handler, loop):
    from PySide6.QtCore import QMetaObject, Qt, QCoreApplication

    def on_qt(fn, *a):
        helper = _Invoker(fn, a)
        helper.moveToThread(QCoreApplication.instance().thread())
        _Invoker.keep.add(helper)
        QMetaObject.invokeMethod(helper, "run", Qt.QueuedConnection)

    class ShellInterface(ServiceInterface):
        def __init__(self):
            super().__init__("org.faction.Shell")

        @method()
        def Notify(self, title: "s", body: "s", icon: "s"):
            on_qt(handler.notify, title, body, icon)

        @method()
        def ShowOSK(self, context: "s"):
            on_qt(handler.show_osk, context)

        @method()
        def HideOSK(self):
            on_qt(handler.hide_osk)

        @method()
        async def Prompt(self, spec: "s") -> "s":
            fut = loop.create_future()

            def resolve(answer: str):
                loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(answer or ""))
            on_qt(handler.prompt, spec, resolve)
            return await fut

        @method()
        async def OpenApp(self, app_id: "s") -> "b":
            """Open a built-in tile (e.g. faction.paramount) the way pressing it does. False when
            another app is on screen or the id is unknown: the caller tells the user instead."""
            fut = loop.create_future()

            def resolve(ok: bool):
                loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(bool(ok)))
            on_qt(handler.open_app, app_id, resolve)
            return await fut

        @method()
        def SwitchToDesktop(self):
            on_qt(handler.switch_to_desktop)

        # A Faction app update (faction-app, root) asks before restarting the shell, then asks
        # it to restart. Restarting only drops what the shell itself draws.
        @method()
        async def CanReload(self) -> "b":
            fut = loop.create_future()

            def resolve(ok: bool):
                loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(bool(ok)))
            on_qt(handler.can_reload, resolve)
            return await fut

        @method()
        async def ReloadBlocker(self) -> "s":
            fut = loop.create_future()

            def resolve(why: str):
                loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(str(why or "")))
            on_qt(lambda: resolve(handler.reload_blocker()))
            return await fut

        @method()
        def Reload(self):
            on_qt(handler.reload)

        @dbus_signal()
        def OSKChanged(self, open_: "b", value: "s", hint: "s") -> "bss":
            return [open_, value, hint]

    return ShellInterface()


class _Invoker(QObject):
    keep: set = set()

    def __init__(self, fn, args):
        super().__init__()
        self.fn, self.args = fn, args

    @Slot()
    def run(self):
        try:
            self.fn(*self.args)
        finally:
            _Invoker.keep.discard(self)
            self.deleteLater()
