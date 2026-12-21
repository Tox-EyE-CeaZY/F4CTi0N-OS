"""Jellyfin account control for the shell (Settings > Apps > Jellyfin, the Jellyfin app tile).

Everything that talks to the network runs on a plain thread; results come back through a signal.
`faction.jellyfin` is optional at runtime (--mock shows a fake server).
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Property, Signal, Slot

from .providers import _module

log = logging.getLogger("faction.shell.jellyfin")


def _norm_address(addr: str) -> str:
    addr = (addr or "").strip().rstrip("/")
    if addr and "://" not in addr:
        addr = "http://" + addr
    return addr


class JellyfinCtl(QObject):
    changed = Signal()
    toast = Signal(str, str, str)
    signedIn = Signal()                  # libraries should reload
    _result = Signal(object)

    def __init__(self, use_mock: bool = False, parent=None):
        super().__init__(parent)
        self._mock = use_mock
        self._account: dict = {}
        self._servers: list = []
        self._busy = ""                  # "", "finding", "signing"
        self._code = ""                  # Quick Connect code on screen
        self._gen = 0                    # a newer attempt/cancel invalidates older threads
        self._result.connect(self._apply)

    account = Property("QVariantMap", lambda s: s._account, notify=changed)
    servers = Property("QVariantList", lambda s: s._servers, notify=changed)
    busy = Property(str, lambda s: s._busy, notify=changed)
    code = Property(str, lambda s: s._code, notify=changed)

    def _jf(self):
        return _module("faction.jellyfin")

    def _spawn(self, fn):
        threading.Thread(target=fn, daemon=True, name="faction-jf").start()

    @Slot()
    def refresh(self):
        if self._mock:
            self._account = {"name": "Home Server", "address": "http://192.168.1.10:8096", "user_name": "demo"}
            self.changed.emit()
            return
        jf = self._jf()
        acc = (jf.signed_in() if jf else None) or {}
        if acc != self._account:
            self._account = acc
            self.changed.emit()

    @Slot()
    def discover(self):
        self._gen += 1
        gen = self._gen
        self._busy, self._servers = "finding", []
        self.changed.emit()

        def work():
            if self._mock:
                found = [{"id": "mock", "name": "Home Server", "address": "http://192.168.1.10:8096"}]
            else:
                jf = self._jf()
                try:
                    found = jf.discover(timeout=3.0) if jf else []
                except Exception as e:           # no network / blocked broadcast
                    log.info("discovery failed: %s", e)
                    found = []
            self._result.emit(("servers", gen, found))
        self._spawn(work)

    @Slot(str)
    def signInQuickConnect(self, address):
        """Shows a 6-digit code; approve it in Jellyfin on a phone or computer (Settings > Quick Connect)."""
        address = _norm_address(address)
        if not address:
            self.toast.emit("Jellyfin", "Choose or enter a server first", "warning")
            return
        self._start_sign_in("Waiting for approval…")
        gen = self._gen

        def work():
            jf = self._jf()
            try:
                if self._mock:
                    self._result.emit(("code", gen, "123456"))
                    return
                if jf is None:
                    raise RuntimeError("Jellyfin isn't installed")
                jf.sign_in_quick_connect(address, lambda c: self._result.emit(("code", gen, c)))
                self._result.emit(("ok", gen, ""))
            except Exception as e:
                self._result.emit(("error", gen, str(e)))
        self._spawn(work)

    @Slot(str, str, str)
    def signInPassword(self, address, user, password):
        address = _norm_address(address)
        if not address or not user:
            self.toast.emit("Jellyfin", "Enter the server address and user name", "warning")
            return
        self._start_sign_in("Signing in…")
        gen = self._gen

        def work():
            jf = self._jf()
            try:
                if self._mock:
                    self._result.emit(("ok", gen, ""))
                    return
                if jf is None:
                    raise RuntimeError("Jellyfin isn't installed")
                jf.sign_in(address, user, password)
                self._result.emit(("ok", gen, ""))
            except Exception as e:
                self._result.emit(("error", gen, str(e)))
        self._spawn(work)

    @Slot()
    def cancel(self):
        self._gen += 1
        self._busy, self._code = "", ""
        self.changed.emit()

    @Slot()
    def signOut(self):
        def work():
            jf = self._jf()
            try:
                if jf and not self._mock:
                    jf.sign_out()
            except Exception as e:
                log.warning("sign out: %s", e)
            self._result.emit(("out", self._gen, ""))
        self._spawn(work)

    def _start_sign_in(self, _label):
        self._gen += 1
        self._busy, self._code = "signing", ""
        self.changed.emit()

    @Slot(object)
    def _apply(self, res):
        kind, gen, val = res
        if kind == "out":
            self._account = {}
            self.changed.emit()
            self.signedIn.emit()
            self.toast.emit("Jellyfin", "Signed out", "media")
            return
        if gen != self._gen:
            return                       # cancelled or superseded
        if kind == "servers":
            self._servers, self._busy = val, ""
        elif kind == "code":
            self._code = val
        elif kind == "ok":
            self._busy, self._code = "", ""
            self.refresh()
            self.signedIn.emit()
            self.toast.emit("Jellyfin", "Signed in", "media")
        elif kind == "error":
            self._busy, self._code = "", ""
            self.toast.emit("Couldn't sign in", (val or "Check the address and try again")[:120], "warning")
        self.changed.emit()
