"""org.faction.Network — Wi-Fi/Ethernet for setup and Settings, via nmcli.

Phone-assisted setup (no keyboard): if the TV has no network, StartSetupHotspot() scans,
remembers the list, then opens a hotspot "F4CTi0N-Setup-XXXX". The TV shows a Wi-Fi QR
(join hotspot) and then a URL QR (http://10.42.0.1:7379/setup). The phone picks the home
network and types the password; faction-remote calls Connect(), which stops the hotspot.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import subprocess

from dbus_fast.service import ServiceInterface, method, signal as dbus_signal

HOTSPOT_CON = "faction-setup-hotspot"


def split_terse(line: str) -> list[str]:
    """Split one `nmcli -t` line on unescaped ':'."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def parse_wifi_list(text: str, known: set[str]) -> list[dict]:
    nets: dict[str, dict] = {}
    for line in text.splitlines():
        f = split_terse(line)
        if len(f) < 4 or not f[1]:
            continue
        in_use, ssid, signal, security = f[0] == "*", f[1], int(f[2] or 0), f[3]
        cur = nets.get(ssid)
        if cur is None or signal > cur["signal"]:
            nets[ssid] = {"ssid": ssid, "signal": signal, "secure": bool(security and security != "--"),
                          "security": security, "in_use": in_use or (cur or {}).get("in_use", False),
                          "known": ssid in known}
    return sorted(nets.values(), key=lambda n: (not n["in_use"], not n["known"], -n["signal"]))


def parse_device_details(text: str) -> dict:
    """Parse `nmcli -t -f IP4.ADDRESS,... device show DEV` into ip/gateway/dns/mac."""
    out: dict = {"dns": []}
    for line in text.splitlines():
        key, _, val = line.partition(":")
        val = val.replace("\\:", ":").strip()
        if not val:
            continue
        if key.startswith("IP4.ADDRESS") and "ip" not in out:
            out["ip"] = val.split("/")[0]
        elif key == "IP4.GATEWAY":
            out["gateway"] = val
        elif key.startswith("IP4.DNS"):
            out["dns"].append(val)
        elif key == "GENERAL.HWADDR":
            out["mac"] = val
    return out


def wifi_qr_payload(ssid: str, password: str) -> str:
    def esc(s: str) -> str:
        return "".join("\\" + c if c in '\\;,:"' else c for c in s)
    return f"WIFI:T:WPA;S:{esc(ssid)};P:{esc(password)};;"


class NM:
    def run(self, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
        return subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)

    def known_ssids(self) -> set[str]:
        r = self.run("-t", "-f", "NAME,TYPE", "connection", "show")
        return {split_terse(l)[0] for l in r.stdout.splitlines() if l.endswith(":802-11-wireless")}

    def scan(self) -> list[dict]:
        r = self.run("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "yes")
        return parse_wifi_list(r.stdout, self.known_ssids())

    def state(self) -> dict:
        r = self.run("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status")
        st = {"connected": False, "type": None, "name": None, "wifi_present": False}
        for line in r.stdout.splitlines():
            dev, typ, state, con = (split_terse(line) + ["", "", "", ""])[:4]
            if typ == "wifi":
                st["wifi_present"] = True
            if state == "connected" and typ in ("wifi", "ethernet") and con != HOTSPOT_CON:
                st.update(connected=True, type=typ, name=con, device=dev)
        c = self.run("-t", "networking", "connectivity", "check", timeout=10).stdout.strip()
        st["internet"] = c == "full"
        if st.get("device"):
            st.update(self.details(st["device"]))
        return st

    def details(self, dev: str) -> dict:
        """IP address, gateway, DNS and MAC of one device (best effort)."""
        try:
            r = self.run("-t", "-f", "IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,GENERAL.HWADDR", "device", "show", dev, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return {}
        return parse_device_details(r.stdout)

    def connect(self, ssid: str, password: str, hidden: bool = False) -> tuple[bool, str]:
        self.run("connection", "down", HOTSPOT_CON)
        args = ["device", "wifi", "connect", ssid]
        if password:
            args += ["password", password]
        if hidden:
            args += ["hidden", "yes"]
        r = self.run(*args, timeout=60)
        return r.returncode == 0, (r.stderr or r.stdout).strip()

    def forget(self, ssid: str) -> None:
        self.run("connection", "delete", "id", ssid)

    def hotspot(self, ssid: str, password: str) -> bool:
        r = self.run("device", "wifi", "hotspot", "con-name", HOTSPOT_CON, "ssid", ssid,
                     "password", password, timeout=30)
        return r.returncode == 0

    def hotspot_off(self) -> None:
        self.run("connection", "down", HOTSPOT_CON)
        self.run("connection", "delete", HOTSPOT_CON)


class NetworkInterface(ServiceInterface):
    def __init__(self, nm: NM | None = None):
        super().__init__("org.faction.Network")
        self.nm = nm or NM()
        self.last_scan: list[dict] = []
        self.hotspot: dict | None = None

    async def _io(self, fn, *a):
        return await asyncio.get_running_loop().run_in_executor(None, fn, *a)

    @method()
    async def State(self) -> "s":
        st = await self._io(self.nm.state)
        st["hotspot"] = self.hotspot
        return json.dumps(st)

    @method()
    async def Scan(self) -> "s":
        if not self.hotspot:   # radio is busy while hosting; serve the cached list
            self.last_scan = await self._io(self.nm.scan)
        return json.dumps(self.last_scan)

    @method()
    async def Connect(self, ssid: "s", password: "s", hidden: "b") -> "s":
        ok, msg = await self._io(self.nm.connect, ssid, password, hidden)
        if ok:
            self.hotspot = None
        self.StateChanged(await self.State())
        return json.dumps({"ok": ok, "message": msg})

    @method()
    async def Forget(self, ssid: "s"):
        await self._io(self.nm.forget, ssid)

    @method()
    async def StartSetupHotspot(self) -> "s":
        self.last_scan = await self._io(self.nm.scan)
        ssid = f"F4CTi0N-Setup-{secrets.token_hex(2).upper()}"
        pw = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))
        if not await self._io(self.nm.hotspot, ssid, pw):
            return json.dumps({"ok": False})
        self.hotspot = {"ok": True, "ssid": ssid, "password": pw,
                        "wifi_qr": wifi_qr_payload(ssid, pw), "url": "http://10.42.0.1:7379/setup"}
        return json.dumps(self.hotspot)

    @method()
    async def StopSetupHotspot(self):
        await self._io(self.nm.hotspot_off)
        self.hotspot = None

    @dbus_signal()
    def StateChanged(self, state_json: str) -> "s":
        return state_json
