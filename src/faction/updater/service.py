"""org.faction.Updater (system bus, hosted by faction-system as root).

Settings > Updates talks to this; the 6-hourly timer (faction-update-system.service) keeps
using `faction-updater os`. Both stage through faction.updater.stage_os(), so a manual
"Check now" downloads and stages exactly like the timer does.

CheckNow returns at once (a pull can take minutes, longer than a D-Bus reply may wait) and
reports the end with `UpdateReady(kind, version)` or `CheckFinished(ok, message)`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import time
from pathlib import Path

from dbus_fast.service import ServiceInterface, method, signal

from faction.updater import core as upd
from faction.common import paths

log = logging.getLogger("faction.updater")

TIMER_UNIT = "faction-update-system.service"
LIVE_FLAG = Path("/run/ostree-live")
SHARE = Path("/usr/share/faction")


def _label(slot: dict | None) -> str:
    if not slot:
        return ""
    return slot.get("version") or (slot.get("digest") or "")[:19]


def timer_running() -> bool:
    r = subprocess.run(["systemctl", "is-active", "--quiet", TIMER_UNIT], check=False)
    return r.returncode == 0


def friendly_error(stderr: str) -> str:
    """bootc/ostree errors are long; keep the line that says what went wrong."""
    lines = [l.strip() for l in (stderr or "").splitlines() if l.strip()]
    if not lines:
        return "the update tool failed without saying why"
    low = (stderr or "").lower()
    if "not booted" in low or "not an ostree" in low or "system not booted via bootc" in low:
        return "this system isn't installed with bootc (live USB?)"
    if any(k in low for k in ("could not resolve", "temporary failure in name resolution",
                              "network is unreachable", "connection refused", "timed out")):
        return "no internet connection"
    if "unauthorized" in low or "denied" in low or "403" in low:
        return "the update server refused access"
    for l in reversed(lines):
        if l.lower().startswith("error"):
            return l.rsplit(": ", 1)[-1].strip()[:200] or l[:200]
    return lines[-1][:200]


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


class UpdaterInterface(ServiceInterface):
    def __init__(self):
        super().__init__("org.faction.Updater")
        self._checking = False
        self._task: asyncio.Task | None = None
        self._last_os: dict | None = None        # last good answer, for while bootc is busy
        self._pending_task: asyncio.Task | None = None
        self._waiting_on = ""                    # why a downloaded app update hasn't installed
        self._install_task: asyncio.Task | None = None

    # ---------- queries ----------
    @method()
    async def Status(self) -> "s":
        return await self.status()

    async def status(self) -> str:
        try:
            st, running = await asyncio.wait_for(asyncio.gather(
                asyncio.to_thread(upd.bootc_status), asyncio.to_thread(timer_running)), timeout=8)
        except (TimeoutError, OSError, subprocess.SubprocessError):
            # `bootc status` waits while an update is downloading (Check now, or the 6-hourly timer).
            # That isn't an error: show what we last knew, marked as checking.
            if self._last_os:
                return json.dumps({"os": dict(self._last_os, checking=True)})
            if self._checking:
                return json.dumps({"error": "Downloading an update. Details show when it finishes."})
            return json.dumps({"error": "The system is busy. Try again in a minute."})
        os_ = {"current": _label(st.get("booted")), "checking": self._checking or running}
        app = await asyncio.to_thread(self._app_info)
        if app.get("pending") and self._waiting_on:
            app["waiting_on"] = self._waiting_on
        if st.get("staged"):
            os_["staged"] = _label(st["staged"])
        if st.get("rollback"):
            os_["rollback"] = _label(st["rollback"])
        if os_["current"]:
            self._last_os = {k: v for k, v in os_.items() if k != "checking"}
        return json.dumps({"os": os_, **({"app": app} if app else {})})

    @staticmethod
    def _app_info() -> dict:
        """{"current": app version in use, "pending": downloaded version waiting to install}."""
        st = upd.app_status()
        if not st:
            return {}
        image = (st.get("image") or {}).get("seq")
        cur = st.get("linked") or image
        out = {"current": str(cur) if cur else ""}
        if isinstance(st.get("next"), int):
            out["pending"] = str(st["next"])
        return out

    # A downloaded app update waits while something is on screen or playing. Look every
    # PENDING_POLL_S and install it once the TV is idle, instead of waiting for a restart.
    PENDING_POLL_S = 120

    def start_pending_watch(self) -> None:
        if self._pending_task is None:
            self._pending_task = asyncio.get_running_loop().create_task(self._watch_pending())

    async def _watch_pending(self):
        await asyncio.sleep(60)
        while True:
            try:
                if await self._try_pending():
                    await asyncio.sleep(600)       # it restarts Faction (and this service)
            except Exception:
                log.exception("waiting app update: check failed")
            await asyncio.sleep(self.PENDING_POLL_S)

    async def _try_pending(self) -> bool:
        """One look at a waiting app update. True if its install was started."""
        # Only faction-app itself running gets in the way. A long OS download (Check now, the
        # 6-hourly timer) does not: it used to hold a waiting update back for its whole length.
        if await asyncio.to_thread(upd.app_locked):
            return False
        seq = (await asyncio.to_thread(upd.app_status)).get("next")
        if not isinstance(seq, int):
            self._waiting_on = ""
            return False
        why = await asyncio.to_thread(upd.idle_blocker)
        if why != self._waiting_on:
            log.info("app update %s %s", seq, f"waiting: {why}" if why else "installing: TV is idle")
        self._waiting_on = why
        if why:
            return False
        res = await asyncio.to_thread(upd.apply_pending, True)
        log.info("app update %s: %s", seq, res)
        return res == "started"

    @method()
    def Changelog(self, which: "s") -> "s":
        current = _read_json(SHARE / "changelog.json", [])
        staged = _read_json(upd.STAGED_CHANGELOG, [])
        return json.dumps({"current": current, "staged": staged}.get(which, {"current": current, "staged": staged}))

    @method()
    def AppChangelog(self, app_id: "s") -> "s":
        apps = _read_json(paths.APPS_DB, {})
        info = apps.get(app_id) if isinstance(apps, dict) else None
        return (info or {}).get("changelog", "") if isinstance(info, dict) else ""

    # ---------- actions ----------
    @method()
    def InstallNow(self) -> "s":
        """Install the downloaded Faction update now (Settings > Install now). The press is the
        user's go-ahead: no waiting for idle; the shell has closed what was open. JSON
        {"result": "started"|"none"|"busy", "message"}; the outcome follows as a restart of Faction
        (it worked) or InstallFinished(False, why)."""
        return json.dumps(self.install_now())

    def install_now(self) -> dict:
        seq = upd.app_status().get("next")
        if not isinstance(seq, int):
            return {"result": "none"}
        if self._install_task is not None and not self._install_task.done():
            return {"result": "started", "seq": seq}
        if upd.flatpak_busy():
            return {"result": "busy", "message": "An app is installing. Try again when it finishes."}
        log.info("app update %s: Install now", seq)
        self._install_task = asyncio.get_running_loop().create_task(self._install(seq))
        return {"result": "started", "seq": seq}

    async def _install(self, seq: int):
        res, detail = await asyncio.to_thread(upd.apply_now, seq)
        # Still here: Faction (this service included) wasn't restarted onto the new version.
        log.info("app update %s: Install now gave %s %s", seq, res, detail)
        if res == "applied":
            return
        if res == "next-boot":
            why = await asyncio.to_thread(upd.idle_blocker)
            msg = (f"Faction was still busy ({why or 'something was open or playing'}). "
                   "It installs at the next restart.")
        else:
            msg = f"Faction stayed on its current version: {detail or res}"
        self.InstallFinished(False, msg)

    @method()
    def CheckNow(self) -> "b":
        return self.check_now()

    def check_now(self) -> bool:
        """Start a check; False if one is already running."""
        if self._checking:
            return False
        if LIVE_FLAG.exists():
            self.CheckFinished(False, "updates aren't available on the live USB")
            return True
        self._checking = True
        self._task = asyncio.get_running_loop().create_task(self._check())
        return True

    async def _check(self):
        app: dict = {}
        pending = None
        try:
            # The 6-hourly timer may be pulling right now; bootc allows one upgrade at a time.
            while await asyncio.to_thread(timer_running):
                await asyncio.sleep(3)
            # Faction's own code first (small, no reboot). If it installs, applying restarts
            # Faction, this service included: the new shell gets its own "Faction updated".
            app = await asyncio.to_thread(self._check_app)
            pending = None
            if app.get("result") in ("up-to-date", "next-boot"):
                # A downloaded update may be waiting. Install it now if the TV is idle, before the
                # OS download (which can take many minutes); Faction restarts, this check with it.
                st = await asyncio.to_thread(upd.app_status)
                if isinstance(st.get("next"), int):
                    started = await asyncio.to_thread(upd.apply_pending, True)
                    pending = (st["next"], started)
            if pending and pending[1] == "started":
                self._checking = False
                self.CheckFinished(True, f"Installing Faction update {pending[0]}. Faction restarts in a moment.")
                return
            res = await asyncio.to_thread(upd.stage_os)
        except Exception as e:  # never leave the button stuck on "Checking…"
            res = {"ok": False, "error": str(e) or type(e).__name__}
        finally:
            self._checking = False
        if pending:
            self.UpdateReady("app", str(pending[0]))
        if not res["ok"]:
            self.CheckFinished(False, friendly_error(res.get("error", "")))
        elif res.get("staged"):
            self.UpdateReady("os", _label(res["staged"]))
        elif app.get("result") in ("error", "failed"):
            self.CheckFinished(False, app.get("message") or "the Faction update didn't install")
        elif pending:
            why = await asyncio.to_thread(upd.idle_blocker)
            if why:
                self._waiting_on = why
            self.CheckFinished(True, f"Faction update {pending[0]} is downloaded"
                                     + (f" (waiting: {why})" if why else "")
                                     + ". Select Install now to install it right away.")
        else:
            self.CheckFinished(True, "up to date")

    @staticmethod
    def _check_app() -> dict:
        """Run faction-app-update.service (its own unit: applying restarts this service)."""
        if not Path(upd.FACTION_APP).exists():
            return {}
        started = time.time()
        r = subprocess.run(["systemctl", "start", "faction-app-update.service"],
                           capture_output=True, text=True, timeout=3600)
        last = _read_json(upd.APP_RESULT, {})
        if not isinstance(last, dict) or last.get("at", 0) < started - 5:
            return {"result": "error", "message": (r.stderr or "").strip()[-200:]} if r.returncode else {}
        return last

    @method()
    def RebootToApply(self):
        subprocess.Popen(["systemctl", "reboot"])

    @method()
    async def Rollback(self) -> "b":
        r = await asyncio.to_thread(subprocess.run, ["bootc", "rollback"], capture_output=True, text=True)
        return r.returncode == 0

    # ---------- signals ----------
    @signal()
    def UpdateReady(self, kind: "s", version: "s") -> "ss":
        return [kind, version]

    @signal()
    def CheckFinished(self, ok: "b", message: "s") -> "bs":
        return [ok, message]

    @signal()
    def InstallFinished(self, ok: "b", message: "s") -> "bs":
        return [ok, message]
