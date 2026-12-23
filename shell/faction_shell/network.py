"""Wi-Fi / Ethernet for settings and first-run setup.

Uses org.faction.Network (system bus, faction.session) when it runs; that service
wraps NetworkManager and offers the setup hotspot so a phone can send the Wi-Fi
password. Mock mode serves the same API. Without either, it reports unavailable.
"""
from __future__ import annotations

import json
import logging

from PySide6.QtCore import QObject, Signal, Slot, Property, QTimer

log = logging.getLogger("faction.shell.network")


class Network(QObject):
    stateChanged = Signal()
    busyChanged = Signal()
    hotspotChanged = Signal()
    message = Signal(str)
    connected = Signal(str)          # ssid/name, when we become connected

    def __init__(self, bus, use_mock: bool, parent=None):
        super().__init__(parent)
        self.bus, self.use_mock = bus, use_mock
        self._state = {"connected": None, "aps": [], "available": False}
        self._busy = False
        self._hotspot = {}
        self._timer = QTimer(self, interval=15000, timeout=self.refresh)
        bus.factionSignal.connect(self._on_signal)
        bus.availabilityChanged.connect(lambda c, up: c == "Network" and up and self.refresh())

    state = Property("QVariantMap", lambda s: s._state, notify=stateChanged)
    busy = Property(bool, lambda s: s._busy, notify=busyChanged)
    hotspot = Property("QVariantMap", lambda s: s._hotspot, notify=hotspotChanged)

    def _set_busy(self, b):
        self._busy = b
        self.busyChanged.emit()

    @Slot()
    def start(self):
        self.refresh()
        self._timer.start()

    def _apply(self, raw: dict | None, err: str = ""):
        if not isinstance(raw, dict):
            self._state = {"connected": None, "aps": [], "available": False, "error": err}
            self.stateChanged.emit()
            return
        was = bool(self._state.get("connected"))
        conn = None
        if raw.get("connected"):
            conn = {"kind": "ethernet" if raw.get("type") == "ethernet" else "wifi",
                    "ssid": raw.get("name") or ("Ethernet" if raw.get("type") == "ethernet" else ""),
                    "strength": raw.get("strength", 100), "internet": raw.get("internet", True),
                    "ip": raw.get("ip", ""), "gateway": raw.get("gateway", ""),
                    "dns": raw.get("dns") or [], "mac": raw.get("mac", "")}
        self._state = {"connected": conn, "aps": raw.get("aps", []), "available": True,
                       "wifi_present": raw.get("wifi_present", True), "hotspot": raw.get("hotspot")}
        self.stateChanged.emit()
        if conn and not was:
            self.connected.emit(conn["ssid"])

    @Slot()
    def refresh(self):
        self.bus.call_json("Network", "State", cb=lambda r, e: self._apply(r, e), default=None)

    @Slot()
    def scan(self):
        self.bus.call("Network", "Scan", cb=lambda r, e: QTimer.singleShot(2500, self.refresh))

    @Slot(str, str)
    def connectTo(self, ssid, password):
        def done(res, err):
            self._set_busy(False)
            try:
                res = json.loads(res) if isinstance(res, str) else (res or {})
            except ValueError:
                res = {}
            if err or not res.get("ok", False):
                self.message.emit(f"Couldn't connect: {err or res.get('message', '')}")
            QTimer.singleShot(1500, self.refresh)
        self._set_busy(True)
        self.bus.call("Network", "Connect", ssid, password, False, cb=done)

    @Slot(str)
    def forget(self, ssid):
        self.bus.call("Network", "Forget", ssid, cb=lambda r, e: self.refresh())

    @Slot()
    def startHotspot(self):
        def done(res, err):
            if isinstance(res, dict):
                for k in ("wifi_qr", "url_qr"):
                    if res.get(k) and not str(res[k]).startswith(("data:", "http", "file:")):
                        res[k] = "data:image/png;base64," + res[k]
                self._hotspot = res
            else:
                self._hotspot = {"error": err or "Hotspot unavailable"}
            self.hotspotChanged.emit()
        self.bus.call_json("Network", "StartSetupHotspot", cb=done, default=None)

    @Slot()
    def stopHotspot(self):
        if self._hotspot:
            self.bus.call("Network", "StopSetupHotspot")
            self._hotspot = {}
            self.hotspotChanged.emit()

    def _on_signal(self, comp, member, args):
        if comp == "Network" and member == "StateChanged":
            try:
                self._apply(json.loads(args[0]) if args else None)
            except (ValueError, TypeError):
                self.refresh()
