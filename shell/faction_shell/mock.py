"""Mock daemons so the shell runs with nothing else installed (`--mock`).

Each mock answers the same methods as docs/IPC.md and emits the same signals,
so the UI code path is identical with or without real daemons.
"""
from __future__ import annotations

import base64
import hashlib
import json
import random
import time

from PySide6.QtCore import QTimer

PALETTE = ["#ff6a3d", "#5b8cff", "#a65bff", "#25c7a8", "#ffb020", "#ff4f8b", "#36b5ff", "#7ad35b"]


def color_for(key: str) -> str:
    return PALETTE[int(hashlib.md5(key.encode()).hexdigest(), 16) % len(PALETTE)]


def running_apps():
    """Recents in --mock: a few open apps so the switcher has something to show."""
    return [{"id": "builtin:youtube", "title": "YouTube", "kind": "app", "front": True},
            {"id": "steam:bigpicture", "title": "Steam", "kind": "game", "icon": "gamepad", "front": False},
            {"id": "builtin:browser", "title": "Browser", "kind": "app", "front": False}]


class MockService:
    component = ""

    def __init__(self, emit):
        self._emit = emit

    def emit(self, member, *args):
        self._emit(self.component, member, *args)

    def later(self, ms, fn):
        QTimer.singleShot(ms, fn)

    def handle(self, member, args):
        fn = getattr(self, member, None)
        if fn is None:
            raise AttributeError(f"mock {self.component} has no {member}")
        return fn(*args)


class Input(MockService):
    component = "Input"

    def __init__(self, emit):
        super().__init__(emit)
        self.devices = [
            {"id": "bt:xbox", "name": "Xbox Wireless Controller", "kind": "gamepad", "bus": "bt", "battery": 80},
            {"id": "bt:siri", "name": "Siri Remote", "kind": "remote", "bus": "bt", "battery": 55},
            {"id": "phone:1", "name": "Pixel (phone remote)", "kind": "phone", "bus": "virtual"},
        ]
        self.learning = None
        self.learned = {}

    def ListDevices(self):
        return json.dumps(self.devices)

    def StartLearn(self, action, device_id):
        self.learning = (action, device_id or "bt:siri")
        self.later(1800, self._learned)
        return True

    def StartLearnSkipping(self, action, device_id, skip_codes_json):
        return self.StartLearn(action, device_id)

    def _learned(self):
        if self.learning:
            a, d = self.learning
            self.learning = None
            code = "0x%04x" % random.randint(0x100, 0xfff)
            self.learned.setdefault(d, {})[code] = None if a == "none" else a
            self.emit("Learned", a, d, code)

    def CancelLearn(self):
        self.learning = None

    def ListActions(self):
        names = {"up": "Up", "down": "Down", "left": "Left", "right": "Right", "select": "Select / OK", "back": "Back",
                 "home": "Home", "menu": "Menu / options", "play_pause": "Play / pause", "vol_up": "Volume up",
                 "vol_down": "Volume down", "mute": "Mute", "search": "Search", "keyboard": "On-screen keyboard",
                 "mode_switch": "Mode switcher (F4CTi0N / Steam / Desktop)", "switch:tv": "Go to F4CTi0N",
                 "switch:steam": "Go to Steam", "switch:desktop": "Go to Desktop", "quick_menu": "Quick menu",
                 "mouse_mode": "Mouse mode (on / off)", "none": "Do nothing"}
        return json.dumps([{"action": k, "label": v} for k, v in names.items()])

    def Bindings(self, device_id):
        if "xbox" in device_id:
            keys = {"BTN_SOUTH": "select", "BTN_EAST": "back", "BTN_MODE": "home", "BTN_START": "menu", "BTN_SELECT": "keyboard"}
            hold = {"home": {"ms": 700, "action": "mode_switch"}}
        else:
            keys = {"KEY_OK": "select", "KEY_BACK": "back", "KEY_HOMEPAGE": "home", "KEY_TV": "mode_switch"}
            hold = {}
        return json.dumps({"device_id": device_id, "profile": "mock", "keys": keys, "scancodes": {}, "hold": hold,
                           "learned": {"scancodes": self.learned.get(device_id, {})}})

    def ResetDevice(self, device_id):
        return None

    def SetProfile(self, profile):
        return None

    def SetTouchPointer(self, on):
        return None

    def SetMouseMode(self, on):
        return None

    def ToggleMouseMode(self):
        return None

    def EndMouseMode(self):
        return None

    def Held(self):
        return []

    def SetScreenSize(self, w, h):
        return None

    def InjectAction(self, a):
        return None

    def InjectText(self, t):
        return None

    def InjectPointer(self, dx, dy):
        return None


class Pairing(MockService):
    component = "Pairing"

    def __init__(self, emit):
        super().__init__(emit)
        self.state = {"state": "idle", "candidates": []}
        self._gen = 0

    def State(self):
        return json.dumps(self.state)

    def _push(self):
        self.emit("StateChanged", json.dumps(self.state))

    def StartSeeking(self, reason):
        self._gen += 1
        gen = self._gen
        self.state = {"state": "seeking", "reason": reason, "candidates": [], "ir": True}
        self._push()
        found = [
            {"address": "AA:BB:CC:00:00:01", "name": "Xbox Wireless Controller", "kind": "gamepad", "rssi": -48},
            {"address": "AA:BB:CC:00:00:02", "name": "DualSense Wireless Controller", "kind": "gamepad", "rssi": -71},
            {"address": "AA:BB:CC:00:00:03", "name": "onn Remote", "kind": "remote", "rssi": -66},
            {"address": "AA:BB:CC:00:00:04", "name": "Logitech K380", "kind": "keyboard", "rssi": -58},
        ]
        for i, c in enumerate(found):
            def add(c=c):
                if self._gen == gen and self.state["state"] == "seeking":
                    self.state["candidates"].append(c)
                    self._push()
            self.later(900 * (i + 1), add)

    def StopSeeking(self):
        self._gen += 1
        self.state = {"state": "idle", "candidates": []}
        self._push()

    def Pair(self, address):
        cand = next((c for c in self.state.get("candidates", []) if c["address"] == address), None)
        self.state = {"state": "pairing", "candidates": self.state.get("candidates", []), "address": address}
        self._push()
        if cand and cand["kind"] == "keyboard":
            self.emit("PasskeyRequested", address, cand["name"], "482913")

        def done():
            self.state = {"state": "idle", "candidates": []}
            self._push()
            if cand:
                self.emit("Paired", address, cand["name"], cand["kind"])
        self.later(1500, done)
        return True

    def Forget(self, address):
        return None


class Media(MockService):
    component = "Media"
    VOLS = [
        {"id": "usb-sandisk", "label": "SanDisk 64GB", "mount": "/run/media/tv/SANDISK", "size": 64_000_000_000, "removable": True},
        {"id": "usb-windows", "label": "WINDOWS_USB", "mount": "/run/media/tv/WINDOWS_USB", "size": 500_000_000_000,
         "removable": True, "read_only": True, "fstype": "ntfs"},
        {"id": "downloads", "label": "Downloads", "mount": "~/Downloads", "size": 0, "removable": False},
    ]

    def __init__(self, emit):
        super().__init__(emit)
        titles = {
            "video": ["Mountain Timelapse", "Beach Day 2024", "Birthday Party", "Drone Flight", "Concert Clip", "Road Trip"],
            "audio": ["Midnight City", "Blue Hour", "Tides", "Northern Lights", "Analog Dreams"],
            "image": ["Sunset", "Snowy Peaks", "City at Night", "Forest Path", "Lighthouse", "Desert Dunes", "Aurora"],
        }
        self.items = []
        for kind, names in titles.items():
            for n in names:
                self.items.append({
                    "path": f"/run/media/tv/SANDISK/{n}.{ {'video':'mkv','audio':'flac','image':'jpg'}[kind] }",
                    "title": n, "kind": kind, "size": random.randint(10**6, 10**9),
                    "mtime": int(time.time()) - random.randint(0, 10**7),
                    "duration": random.randint(120, 5400) if kind != "image" else None,
                    "thumb": "", "volume": "usb-sandisk"})

    def ListVolumes(self):
        return json.dumps(self.VOLS)

    def Query(self, kind, volume_id, offset, limit):
        res = [i for i in self.items if (kind in ("all", "") or i["kind"] == kind)
               and (not volume_id or i["volume"] == volume_id)]
        return json.dumps(res[offset:offset + limit])

    def Search(self, term):
        return json.dumps([i for i in self.items if term.casefold() in i["title"].casefold()][:100])

    def Rescan(self, volume_id):
        self.later(600, lambda: self.emit("ScanFinished", volume_id, json.dumps({"video": 6, "audio": 5, "image": 7})))

    def ListPackages(self):
        return json.dumps([])


class Packages(MockService):
    component = "Packages"

    def __init__(self, emit):
        super().__init__(emit)
        self.apps = [
            {"id": "com.crunchyroll.web", "name": "Crunchyroll", "version": "1.0", "type": "web", "category": "video"},
            {"id": "com.netflix.web", "name": "Netflix", "version": "1.0", "type": "web", "category": "video"},
            {"id": "tv.plex.web", "name": "Plex", "version": "1.0", "type": "web", "category": "video"},
            {"id": "com.spotify.Client", "name": "Spotify", "version": "1.2", "type": "flatpak", "category": "music"},
            {"id": "tv.kodi.Kodi", "name": "Kodi", "version": "21.0", "type": "flatpak", "category": "video"},
            {"id": "io.github.alice.twitch", "name": "Twitch", "version": "0.4", "type": "web", "category": "video"},
        ]
        self._job = 0
        self.active = {}

    def List(self):
        return json.dumps(self.apps)

    def Inspect(self, src):
        name = src.rstrip("/").rsplit("/", 1)[-1].split(".")[0].replace("-", " ").title() or "App"
        return json.dumps({"id": "io.github.mock." + name.lower().replace(" ", ""), "name": name,
                           "version": "1.0.0", "type": "web", "description": f"Installed from {src}",
                           "permissions": ["network"], "installable": True, "source": src,
                           "kind": ["app"], "risk": "unsafe" if "theme" in src.lower() else ("caution" if "provider" in src.lower() else "safe"),
                           "verified": "github.com/faction" in src, "changelog": ""})

    def _track(self, job, key, name, steps, message):
        self.active[job] = {"job": job, "kind": "install", "id": key, "name": name, "icon": "",
                            "percent": 0, "message": "Starting…"}
        self.later(0, lambda: self.emit("JobProgress", job, 0, "Starting…"))
        for i, p in enumerate(steps):
            def step(p=p):
                if job in self.active:
                    self.active[job].update(percent=p, message=message)
                self.emit("JobProgress", job, p, message)
            self.later(400 * (i + 1), step)

    def Jobs(self):
        return json.dumps(list(self.active.values()))

    def Install(self, arg):
        self._job += 1
        job = f"job{self._job}"
        src = json.loads(arg).get("src", "") if arg.lstrip().startswith("{") else arg
        info = json.loads(self.Inspect(src))
        self._track(job, "install:" + src, info["name"], (15, 40, 70, 100), "Installing…")

        def fin():
            self.active.pop(job, None)
            self.apps.append({k: info[k] for k in ("id", "name", "version", "type")})
            self.emit("JobFinished", job, True, f"{info['name']} installed")
            self.emit("AppsChanged")
        self.later(2000, fin)
        return job

    STORE = [("tv.kodi.Kodi", "Kodi", "Media center for movies, shows, music and live TV"),
             ("org.videolan.VLC", "VLC", "Plays almost any video or audio file"),
             ("com.github.iwalton3.jellyfin-media-player", "Jellyfin Media Player", "Desktop client for your Jellyfin server"),
             ("com.spotify.Client", "Spotify", "Music streaming"),
             ("org.mozilla.firefox", "Firefox", "Web browser"),
             ("net.lutris.Lutris", "Lutris", "Game manager for Windows and retro games")]

    def StoreBrowse(self, query):
        q = (query or "").lower()
        have = {a["id"] for a in self.apps}
        return json.dumps([{"id": i, "name": n, "summary": d, "icon": "", "installed": i in have}
                           for i, n, d in self.STORE if not q or q in n.lower() or q in d.lower()])

    def StoreAddons(self):
        return json.dumps([{"id": "io.github.alice.tubeviewer", "name": "Tube Viewer", "summary": "Lean-back YouTube",
                            "icon": "", "installed": False, "update": False, "kind": "faction"}])

    def StoreSources(self):
        return json.dumps([{"kind": "flatpak", "name": "flathub", "url": "https://dl.flathub.org/repo/flathub.flatpakrepo", "builtin": True},
                           {"kind": "addons", "name": "F4CTi0N-OS", "url": "https://example.org/addons/index.json", "builtin": True}])

    def StoreAddSource(self, url):
        return "job-src"

    def StoreRemoveSource(self, kind, key):
        return "job-src"

    def StoreInstall(self, app_id, name):
        self._job += 1
        job = f"job{self._job}"
        self._track(job, app_id, name, (15, 40, 70), "Downloading 1 of 2 · 2.4 MB/s")
        self.active[job]["store"] = True

        def fin():
            self.active.pop(job, None)
            self.apps.append({"id": app_id, "name": name, "version": "flatpak", "type": "flatpak"})
            self.emit("JobFinished", job, True, f"{name} installed")
            self.emit("AppsChanged")
        self.later(2000, fin)
        return job

    def Remove(self, app_id):
        self.apps = [a for a in self.apps if a["id"] != app_id]
        self.emit("AppsChanged")

    def CheckUpdates(self):
        return json.dumps([])

    # per-app updates: Kodi and Spotify have one waiting in --mock
    pending = [{"id": "tv.kodi.Kodi", "name": "Kodi", "kind": "flatpak", "current": "", "latest": "21.2", "icon": ""},
               {"id": "com.spotify.Client", "name": "Spotify", "kind": "flatpak", "current": "", "latest": "1.2.52", "icon": ""}]

    def _pending_state(self):
        return json.dumps({"checked": 1798000000, "apps": self.pending})

    def PendingUpdates(self):
        return self._pending_state()

    def _quick_job(self, result, ok=True, drop=None, ms=1500):
        self._job += 1
        job = f"job{self._job}"

        def fin():
            if drop:
                self.pending = [a for a in self.pending if a["id"] not in drop]
            self.emit("UpdatesChanged", self._pending_state())
            self.emit("JobFinished", job, ok, json.dumps(result) if isinstance(result, dict) else result)
        self.later(ms, fin)
        return job

    def CheckAllUpdates(self):
        return self._quick_job({"checked": 1798000000, "apps": self.pending})

    def CheckAppUpdate(self, app_id):
        up = any(a["id"] == app_id for a in self.pending)
        return self._quick_job({"id": app_id, "update": up})

    def UpdateApp(self, app_id, name):
        return self._quick_job({"id": app_id, "ok": True}, drop={app_id}, ms=2500)

    def UpdateAll(self):
        return self._quick_job({"flatpak": 0, "addons": []}, drop={a["id"] for a in self.pending}, ms=3000)

    def Launch(self, app_id):
        return True


class Remote(MockService):
    component = "Remote"

    def PairingInfo(self):
        url = "https://192.168.1.50:7380/?t=MOCK" + str(random.randint(1000, 9999))
        return json.dumps({"url": url, "token": url[-8:], "qr_png_base64": fake_qr_png(url)})

    def Clients(self):
        return json.dumps([])


class Updater(MockService):
    component = "Updater"

    def __init__(self, emit):
        super().__init__(emit)
        self.status = {"os": {"current": "faction 42.20261219", "checking": False},
                       "flatpak": {"pending": 2}, "apps": {"pending": 0}}

    def Status(self):
        return json.dumps(self.status)

    def CheckNow(self):
        self.status["os"]["checking"] = True

        def done():
            self.status["os"]["checking"] = False
            self.status["os"]["staged"] = "faction 42.20261220"
            self.emit("UpdateReady", "os", "42.20261220")
        self.later(2500, done)
        return True

    def InstallNow(self):
        return json.dumps({"result": "none"})

    def RebootToApply(self):
        return None

    def Rollback(self):
        return None


class Accounts(MockService):
    component = "Accounts"

    def __init__(self, emit):
        super().__init__(emit)
        self.profiles = [
            {"user": "p1", "name": "Maven", "avatar": "fox", "accent": "#7c5cff", "has_pin": True,
             "pin_policy": "always", "guest": False, "linked_devices": ["bt:xbox"]},
            {"user": "p2", "name": "Sam", "avatar": "astronaut", "accent": "#25c7a8", "has_pin": False,
             "pin_policy": "never", "guest": False, "linked_devices": []},
        ]
        self.active = "p1"

    def ListProfiles(self):
        return json.dumps(self.profiles)

    def CreateProfile(self, spec):
        d = json.loads(spec)
        user = f"p{len(self.profiles) + 1}"
        self.profiles.append({"user": user, "name": d.get("name", "Player"), "avatar": d.get("avatar", "fox"),
                              "accent": d.get("accent", "#7c5cff"), "has_pin": False, "pin_policy": "never",
                              "guest": bool(d.get("guest")), "linked_devices": []})
        if d.get("pin"):
            self.profiles[-1]["has_pin"] = True
        self.emit("ProfilesChanged")
        return user

    def UpdateProfile(self, user, spec):
        for p in self.profiles:
            if p["user"] == user:
                p.update(json.loads(spec))
        self.emit("ProfilesChanged")

    def SetAvatarImage(self, user, url):
        for p in self.profiles:
            if p["user"] == user:
                p["avatar"] = url
        self.emit("ProfilesChanged")
        return url

    def DeleteProfile(self, user):
        self.profiles = [p for p in self.profiles if p["user"] != user]
        self.emit("ProfilesChanged")

    def SetPin(self, user, pin):
        self.UpdateProfile(user, json.dumps({"has_pin": True}))

    def ClearPin(self, user):
        self.UpdateProfile(user, json.dumps({"has_pin": False}))

    def LinkDevice(self, user, device_id):
        for p in self.profiles:
            if p["user"] == user and device_id not in p["linked_devices"]:
                p["linked_devices"].append(device_id)
        self.emit("ProfilesChanged")

    def UnlinkDevice(self, user, device_id):
        for p in self.profiles:
            if p["user"] == user and device_id in p["linked_devices"]:
                p["linked_devices"].remove(device_id)
        self.emit("ProfilesChanged")

    def RequestSwitch(self, user):
        return None

    def CheckPin(self, user, pin):
        return pin.strip() == MOCK_PASSKEY

    def ProfileForDevice(self, device_id):
        return next((p["user"] for p in self.profiles if device_id in p["linked_devices"]), "")

    def SetupState(self):
        return json.dumps({"done": bool(self.profiles), "profiles": len(self.profiles)})

    def FinishSetup(self):
        return None

    def ActiveProfile(self):
        return self.active


class Network(MockService):
    component = "Network"

    def __init__(self, emit):
        super().__init__(emit)
        self.connected = "Home WiFi"
        self.hotspot = None

    def State(self):
        n = networks()
        aps = [dict(a, active=a["ssid"] == self.connected) for a in n["aps"]]
        return json.dumps({"connected": bool(self.connected), "type": "wifi", "name": self.connected or "",
                           "internet": bool(self.connected), "wifi_present": True, "hotspot": self.hotspot,
                           "strength": 82 if self.connected else 0, "aps": aps,
                           "ip": "192.168.1.42" if self.connected else "", "gateway": "192.168.1.1",
                           "dns": ["192.168.1.1"], "mac": "AA:BB:CC:DD:EE:FF"})

    def Scan(self):
        self.later(800, lambda: self.emit("StateChanged", self.State()))

    def Connect(self, ssid, pw, hidden):
        def done():
            self.connected = ssid
            self.emit("StateChanged", self.State())
        self.later(1200, done)
        return json.dumps({"ok": True, "message": f"Connecting to {ssid}"})

    def Forget(self, ssid):
        if self.connected == ssid:
            self.connected = None
        self.emit("StateChanged", self.State())

    def StartSetupHotspot(self):
        self.hotspot = {"ssid": "Faction-Setup-4821", "password": "tv482193"}
        wifi = "WIFI:T:WPA;S:Faction-Setup-4821;P:tv482193;;"
        return json.dumps({**self.hotspot, "wifi_qr": fake_qr_png(wifi), "url": "http://10.42.0.1:7380/setup",
                           "url_qr": fake_qr_png("http://10.42.0.1:7380/setup")})

    def StopSetupHotspot(self):
        self.hotspot = None


class Power(MockService):
    """org.faction.Power (system bus): GetPowerRestore() -> b, SetPowerRestore(b) -> b (root helper writes
    /etc/faction/power-restore; faction-power-restore.service applies it at boot)."""
    component = "Power"

    def __init__(self, emit):
        super().__init__(emit)
        self.restore = False

    def GetPowerRestore(self):
        return self.restore

    def SetPowerRestore(self, on):
        self.restore = bool(on)
        return True


class Clock(MockService):
    """org.faction.Clock (system bus): Info() -> json, SetTimezone(s) -> b, SetNtp(b) -> b."""
    component = "Clock"
    ZONES = ["America/Los_Angeles", "America/Denver", "America/Chicago", "America/New_York", "UTC", "Europe/London"]

    def __init__(self, emit):
        super().__init__(emit)
        self.zone, self.ntp = "UTC", True

    def Info(self):
        return json.dumps({"timezone": self.zone, "ntp": self.ntp, "synced": self.ntp, "zones": self.ZONES})

    def SetTimezone(self, zone):
        self.zone = zone
        return True

    def SetNtp(self, on):
        self.ntp = bool(on)
        return True


class Desktop(MockService):
    component = "Desktop"

    def __init__(self, emit):
        super().__init__(emit)
        self._chosen = ""

    def Options(self):
        opts = [("kde", "KDE Plasma", "image", "Best with gamescope and Steam"),
                ("gnome", "GNOME", "image", "Full image variant"),
                ("xfce", "Xfce", "layer", "Advanced: added on top of the system; updates take longer")]
        return json.dumps({"chosen": bool(self._chosen), "options": [
            {"id": i, "name": n, "method": m, "recommended": i == "kde", "note": note,
             "current": i == (self._chosen or "kde")} for i, n, m, note in opts]})

    def Choose(self, desktop):
        self._chosen = desktop
        return json.dumps({"desktop": desktop, "name": desktop, "reboot_required": False})


def build_all(emit):
    return {cls.component: cls(emit) for cls in (Input, Pairing, Media, Packages, Remote, Updater, Accounts, Network, Power, Clock, Desktop)}


MOCK_PASSKEY = "a b x y up down"  # mock greeter accepts this sequence for p1


def changelog():
    return [{"version": "1.0.1", "date": "2026-12-20", "items": [
        {"type": "new", "text": "Profiles with controller passkeys"},
        {"type": "improved", "text": "Faster boot on older Macs"},
        {"type": "fixed", "text": "USB drives with exFAT now show all videos"}]},
        {"version": "1.0.0", "date": "2026-12-19", "items": [{"type": "new", "text": "First release"}]}]


# ---- library providers (jellyfin / games) ----
def jellyfin_rows():
    cw = [("The Long Voyage", "S1 · E4", 0.42), ("Starfall", "1h 12m left", 0.3),
          ("Ocean Deep", "Documentary", 0.75), ("City Lights", "S2 · E1", 0.1)]
    latest = ["Northbound", "Echoes", "The Glass Garden", "Paper Moons", "Run Silent", "Afterglow"]
    return [
        {"id": "jf-continue", "title": "Continue Watching", "style": "wide", "items": [
            {"id": f"jf{i}", "title": t, "subtitle": s, "progress": p, "kind": "video", "source": "jellyfin",
             "color": color_for(t), "action": {"type": "jellyfin", "item_id": f"jf{i}"}}
            for i, (t, s, p) in enumerate(cw)]},
        {"id": "jf-latest", "title": "Latest on Jellyfin", "style": "poster", "items": [
            {"id": f"jl{i}", "title": t, "subtitle": "Movie", "kind": "video", "source": "jellyfin",
             "color": color_for(t), "action": {"type": "jellyfin", "item_id": f"jl{i}"}}
            for i, t in enumerate(latest)]},
    ]


def games():
    names = ["Hades", "Celeste", "Rocket League", "Stardew Valley", "Hollow Knight", "Portal 2", "Forza Horizon 5"]
    return [{"id": f"steam:{i}", "title": n, "subtitle": "Steam", "source": "steam", "kind": "game",
             "color": color_for(n), "action": {"type": "game", "id": f"steam:{i}"},
             # one game Steam has marked for an update, to show the glyph
             **({"update_available": True, "update_source": "steam"} if n == "Rocket League" else {})}
            for i, n in enumerate(names)]


def networks():
    return {"connected": {"ssid": "Home WiFi", "strength": 82, "ip": "192.168.1.50", "kind": "wifi"},
            "aps": [{"ssid": "Home WiFi", "strength": 82, "secure": True, "active": True},
                    {"ssid": "Home WiFi 5G", "strength": 70, "secure": True, "active": False},
                    {"ssid": "Neighbor", "strength": 34, "secure": True, "active": False},
                    {"ssid": "CoffeeShop", "strength": 21, "secure": False, "active": False}]}


def fake_qr_png(text: str) -> str:
    """A QR-looking placeholder (mock only; the real QR comes from faction-remote)."""
    from PySide6.QtGui import QImage, QColor, QPainter
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    n, cell = 29, 10
    img = QImage(n * cell + 40, n * cell + 40, QImage.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    h = hashlib.sha256(text.encode()).digest() * 8
    bits = "".join(f"{b:08b}" for b in h)

    def finder(x, y):
        p.fillRect(20 + x * cell, 20 + y * cell, 7 * cell, 7 * cell, QColor("black"))
        p.fillRect(20 + (x + 1) * cell, 20 + (y + 1) * cell, 5 * cell, 5 * cell, QColor("white"))
        p.fillRect(20 + (x + 2) * cell, 20 + (y + 2) * cell, 3 * cell, 3 * cell, QColor("black"))
    k = 0
    for y in range(n):
        for x in range(n):
            if (x < 8 and y < 8) or (x > n - 9 and y < 8) or (x < 8 and y > n - 9):
                continue
            if bits[k % len(bits)] == "1":
                p.fillRect(20 + x * cell, 20 + y * cell, cell, cell, QColor("black"))
            k += 1
    finder(0, 0), finder(n - 7, 0), finder(0, n - 7)
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return base64.b64encode(bytes(ba)).decode()


# ---- live TV (Pluto) ----
_LIVE = [("News", ["Newsroom 24", "World Report", "Weather Now", "Business Today"]),
         ("Movies", ["Action Movies", "Classic Cinema", "Thrillers", "Family Movies", "Westerns"]),
         ("Comedy", ["Stand-Up Central", "Sitcom Rewind", "Sketch Hour"]),
         ("Reality", ["Home Rescue", "Kitchen Battles", "Antiques Road"]),
         ("Kids", ["Cartoon Classics", "Junior Science"]),
         ("Sports", ["Fight Night", "Extreme Sports", "Golf Highlights"])]
_SHOWS = ["The Late Edition", "Deep Space", "Cold Case Files", "Road Trip", "Night Shift", "The Big Bake",
          "Lost Cities", "Hard Target", "Midnight Run", "Ocean Rescue", "Inside the Vault", "Desert Kings"]


def livetv_guide(now: float | None = None) -> dict:
    import time as _t
    now = _t.time() if now is None else now
    start = now - now % 1800
    chans, n = [], 100
    for cat, names in _LIVE:
        for name in names:
            n += 1
            t, progs, i = start - 1800 * (n % 3), [], n
            while t < start + 6 * 3600:
                length = 1800 * (1 + (i * 7) % 4)
                title = _SHOWS[i % len(_SHOWS)]
                progs.append({"start": t, "stop": t + length, "title": title,
                              "episode": f"Episode {1 + i % 9}" if i % 3 else "", "season": 1, "number": 1 + i % 9,
                              "description": f"{title}: a sample listing for the guide preview. Press OK to watch.",
                              "rating": ["TV-PG", "TV-14", "TV-G"][i % 3], "genre": cat, "image": "", "kind": "series"})
                t += length
                i += 5
            chans.append({"id": f"mock{n}", "number": n, "name": name, "logo": "", "category": cat,
                          "summary": f"Free 24/7 {cat.lower()} channel", "programs": [p for p in progs if p["stop"] > now]})
    return {"fetched": now, "channels": chans, "categories": [c for c, _ in _LIVE]}


def livetv_rows() -> list:
    import time as _t
    now = _t.time()
    items = []
    for ch in livetv_guide(now)["channels"][:8]:
        p = ch["programs"][0]
        items.append({"id": "pluto:" + ch["id"], "title": p["title"], "subtitle": f"{ch['name']} · live",
                      "progress": (now - p["start"]) / (p["stop"] - p["start"]), "kind": "live", "source": "pluto",
                      "color": color_for(ch["name"]), "action": {"type": "livetv", "channel": ch["id"]}})
    return [{"id": "livetv", "title": "On now · Pluto TV", "style": "wide", "items": items}]
