"""org.faction.Updater: Settings > Updates > Check now (bootc upgrade behind a D-Bus service)."""
import asyncio
import json
import types

import pytest

from faction.updater import core
from faction.updater import service as svc


def _proc(rc=0, out="", err=""):
    return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)


@pytest.fixture
def iface(monkeypatch, tmp_path):
    monkeypatch.setattr(svc, "LIVE_FLAG", tmp_path / "ostree-live")
    monkeypatch.setattr(svc, "timer_running", lambda: False)
    i = svc.UpdaterInterface()
    i.events = []
    i.UpdateReady = lambda k, v: i.events.append(("UpdateReady", k, v))
    i.CheckFinished = lambda ok, m: i.events.append(("CheckFinished", ok, m))
    return i


def _check(iface):
    async def go():
        assert iface.check_now() is True
        if iface._task:
            await iface._task
    asyncio.run(go())
    return iface.events


def test_stage_os_reports_new_image(monkeypatch):
    slots = iter([{}, {"staged": {"version": "42.20261221", "digest": "sha256:ab"}}])
    monkeypatch.setattr(core, "bootc_status", lambda: next(slots))
    monkeypatch.setattr(core, "_run", lambda cmd, timeout=0: _proc())
    monkeypatch.setattr(core, "save_staged_changelog", lambda: None)
    assert core.stage_os() == {"ok": True, "staged": {"version": "42.20261221", "digest": "sha256:ab"}, "error": ""}


def test_stage_os_same_staged_is_up_to_date(monkeypatch):
    same = {"staged": {"version": "1", "digest": "d"}}
    monkeypatch.setattr(core, "bootc_status", lambda: same)
    monkeypatch.setattr(core, "_run", lambda cmd, timeout=0: _proc())
    assert core.stage_os()["staged"] is None


def test_check_now_up_to_date(monkeypatch, iface):
    monkeypatch.setattr(core, "stage_os", lambda: {"ok": True, "staged": None, "error": ""})
    assert _check(iface) == [("CheckFinished", True, "up to date")]
    assert iface._checking is False


def test_check_now_update_ready(monkeypatch, iface):
    monkeypatch.setattr(core, "stage_os", lambda: {"ok": True, "staged": {"version": "42.1"}, "error": ""})
    assert _check(iface) == [("UpdateReady", "os", "42.1")]


def test_check_now_failure_is_readable(monkeypatch, iface):
    err = "error: Upgrading: Creating importer: failed to invoke method OpenImage: " \
          "pinging container registry ghcr.io: Get \"https://ghcr.io/v2/\": dial tcp: lookup ghcr.io: " \
          "Temporary failure in name resolution"
    monkeypatch.setattr(core, "stage_os", lambda: {"ok": False, "staged": None, "error": err})
    assert _check(iface) == [("CheckFinished", False, "no internet connection")]


def test_check_now_crash_does_not_stick(monkeypatch, iface):
    def boom():
        raise FileNotFoundError("bootc")
    monkeypatch.setattr(core, "stage_os", boom)
    ev = _check(iface)
    assert ev[0][:2] == ("CheckFinished", False) and iface._checking is False


def test_check_now_on_live_usb(iface):
    svc.LIVE_FLAG.touch()
    assert _check(iface) == [("CheckFinished", False, "updates aren't available on the live USB")]


def test_status_shape(monkeypatch, iface):
    monkeypatch.setattr(core, "bootc_status", lambda: {
        "booted": {"version": "42.20261219", "digest": "sha256:1"},
        "staged": {"version": "42.20261220", "digest": "sha256:2"}, "rollback": None})
    st = json.loads(asyncio.run(iface.status()))
    assert st == {"os": {"current": "42.20261219", "staged": "42.20261220", "checking": False}}


@pytest.mark.parametrize("err, want", [
    ("", "the update tool failed without saying why"),
    ("error: Upgrading: System not booted via bootc", "this system isn't installed with bootc (live USB?)"),
    ("error: pulling: unauthorized: authentication required", "the update server refused access"),
    ("warning x\nerror: Something: disk full", "disk full"),
])
def test_friendly_error(err, want):
    assert svc.friendly_error(err) == want


def test_status_while_bootc_is_busy_keeps_the_last_answer(monkeypatch, iface):
    """Check now starts a download; `bootc status` then waits on it. Settings showed "Status unavailable"."""
    monkeypatch.setattr(core, "bootc_status", lambda: {"booted": {"version": "42.270", "digest": "sha256:1"}})
    assert json.loads(asyncio.run(iface.status()))["os"]["current"] == "42.270"

    def busy():
        raise OSError("bootc is busy")
    monkeypatch.setattr(core, "bootc_status", busy)
    st = json.loads(asyncio.run(iface.status()))
    assert st == {"os": {"current": "42.270", "checking": True}}


def test_status_busy_with_nothing_known_says_why(monkeypatch, iface):
    def busy():
        raise OSError("bootc is busy")
    monkeypatch.setattr(core, "bootc_status", busy)
    assert "busy" in json.loads(asyncio.run(iface.status()))["error"]
    iface._checking = True
    assert "Downloading" in json.loads(asyncio.run(iface.status()))["error"]


# ---- app updates waiting to install ("next") ----

def test_check_now_installs_a_waiting_app_update(iface, monkeypatch):
    monkeypatch.setattr(svc.UpdaterInterface, "_check_app",
                        staticmethod(lambda: {"result": "up-to-date", "seq": 224}))
    monkeypatch.setattr(core, "stage_os", lambda: {"ok": True, "staged": None, "error": ""})
    monkeypatch.setattr(core, "app_status", lambda: {"next": 224})
    monkeypatch.setattr(core, "apply_pending", lambda detach=False: "started")
    assert _check(iface) == [("CheckFinished", True,
                              "Installing Faction update 224. Faction restarts in a moment.")]


def test_check_now_says_waiting_instead_of_up_to_date(iface, monkeypatch):
    monkeypatch.setattr(svc.UpdaterInterface, "_check_app",
                        staticmethod(lambda: {"result": "up-to-date", "seq": 224}))
    monkeypatch.setattr(core, "stage_os", lambda: {"ok": True, "staged": None, "error": ""})
    monkeypatch.setattr(core, "app_status", lambda: {"next": 224})
    monkeypatch.setattr(core, "apply_pending", lambda detach=False: "busy")
    monkeypatch.setattr(core, "idle_blocker", lambda: "Celeste is open (installs after you close it)")
    ev = _check(iface)
    assert ev[0] == ("UpdateReady", "app", "224")
    assert ev[1][0] == "CheckFinished" and ev[1][1] and "downloaded" in ev[1][2]
    assert "waiting: Celeste is open" in ev[1][2] and "Install now" in ev[1][2]


def test_check_now_installs_before_the_long_os_download(iface, monkeypatch):
    # The OS download can take many minutes; a waiting Faction update must not sit behind it.
    monkeypatch.setattr(svc.UpdaterInterface, "_check_app",
                        staticmethod(lambda: {"result": "next-boot", "seq": 276}))
    monkeypatch.setattr(core, "stage_os", lambda: pytest.fail("OS download ran first"))
    monkeypatch.setattr(core, "app_status", lambda: {"next": 276})
    monkeypatch.setattr(core, "apply_pending", lambda detach=False: "started")
    assert _check(iface)[-1][1] is True


def test_watcher_is_not_held_back_by_an_os_download(iface, monkeypatch):
    # On the TV 276 waited because Check now's bootc download (and the timer's) blocked the watcher.
    monkeypatch.setattr(svc, "timer_running", lambda: True)
    iface._checking = True
    monkeypatch.setattr(core, "app_locked", lambda: False)
    monkeypatch.setattr(core, "app_status", lambda: {"next": 276})
    monkeypatch.setattr(core, "idle_blocker", lambda: "")
    monkeypatch.setattr(core, "apply_pending", lambda detach=False: "started")
    assert asyncio.run(iface._try_pending()) is True
    monkeypatch.setattr(core, "app_locked", lambda: True)          # faction-app itself is working
    assert asyncio.run(iface._try_pending()) is False


def test_install_now_ignores_idle_and_reports_failure(iface, monkeypatch):
    ev = []
    iface.InstallFinished = lambda ok, m: ev.append((ok, m))
    monkeypatch.setattr(core, "app_status", lambda: {"next": 277})
    monkeypatch.setattr(core, "flatpak_busy", lambda: False)
    monkeypatch.setattr(core, "idle_blocker", lambda: "Faction isn't answering")
    monkeypatch.setattr(core, "apply_now", lambda seq: ("next-boot", ""))

    async def go():
        r = iface.install_now()
        await iface._install_task
        return r
    assert asyncio.run(go()) == {"result": "started", "seq": 277}
    assert ev and ev[0][0] is False and "Faction isn't answering" in ev[0][1]
    monkeypatch.setattr(core, "app_status", lambda: {})
    assert iface.install_now() == {"result": "none"}
    monkeypatch.setattr(core, "app_status", lambda: {"next": 277})
    monkeypatch.setattr(core, "flatpak_busy", lambda: True)
    assert iface.install_now()["result"] == "busy"


def test_apply_now_runs_its_own_unit_and_reads_the_result(monkeypatch):
    seen = []

    def run(cmd, timeout=0):
        seen.append(cmd)
        return _proc(0, '{"result": "applied"}\n', "bundle 277 is running\n")
    monkeypatch.setattr(core, "_run", run)
    assert core.apply_now(277) == ("applied", "bundle 277 is running")
    assert seen[0][:2] == ["systemd-run", "--unit=faction-app-apply"] and "--wait" in seen[0]
    assert seen[0][-2:] == ["apply", "277"]


def test_apply_pending_waits_while_busy(monkeypatch):
    monkeypatch.setattr(core, "app_status", lambda: {"next": 224})
    monkeypatch.setattr(core, "tv_idle", lambda: False)
    monkeypatch.setattr(core, "_run", lambda *a, **k: pytest.fail("must not apply"))
    assert core.apply_pending() == "busy"
    monkeypatch.setattr(core, "app_status", lambda: {"next": None})
    assert core.apply_pending() == "none"


def test_apply_pending_runs_detached_when_idle(monkeypatch):
    calls = []
    monkeypatch.setattr(core, "app_status", lambda: {"next": 224})
    monkeypatch.setattr(core, "tv_idle", lambda: True)
    monkeypatch.setattr(core, "_run", lambda cmd, timeout=0: calls.append(cmd) or _proc())
    assert core.apply_pending(detach=True) == "started"
    assert calls[0][0] == "systemd-run" and calls[0][-2:] == ["apply", "224"]


def test_status_shows_pending_app_update(iface, monkeypatch):
    monkeypatch.setattr(core, "app_status",
                        lambda: {"image": {"seq": 218}, "linked": None, "next": 224})
    assert svc.UpdaterInterface._app_info() == {"current": "218", "pending": "224"}


def test_idle_blocker_names_the_open_app(monkeypatch):
    monkeypatch.setattr(core, "_proc_cmdlines", lambda: iter(()))
    monkeypatch.setattr(core, "shell_user", lambda: "tv")
    outs = {"ReloadBlocker": _proc(0, 's "Android is open"\n')}
    monkeypatch.setattr(core, "_user_bus", lambda u, *a, timeout=15: outs.get(a[-1], _proc(0, "[]")))
    assert core.idle_blocker() == "Android is open"


def test_idle_blocker_names_what_is_playing(monkeypatch):
    monkeypatch.setattr(core, "_proc_cmdlines", lambda: iter(()))
    monkeypatch.setattr(core, "shell_user", lambda: "tv")

    def bus(u, *a, timeout=15):
        if a[-1] == "ReloadBlocker":
            return _proc(0, 's ""\n')
        if a[-1] == "list":
            return _proc(0, json.dumps([{"name": "org.mpris.MediaPlayer2.chromium.instance42"}]))
        return _proc(0, 's "Playing"\n')
    monkeypatch.setattr(core, "_user_bus", bus)
    assert core.idle_blocker() == "Something is playing (chromium)"


def test_watcher_reports_and_installs(iface, monkeypatch):
    monkeypatch.setattr(core, "app_status", lambda: {"next": 254})
    monkeypatch.setattr(core, "idle_blocker", lambda: "Android is open")
    monkeypatch.setattr(core, "apply_pending", lambda detach=False: pytest.fail("busy"))
    assert asyncio.run(iface._try_pending()) is False
    assert iface._waiting_on == "Android is open"
    monkeypatch.setattr(core, "idle_blocker", lambda: "")
    monkeypatch.setattr(core, "apply_pending", lambda detach=False: "started")
    assert asyncio.run(iface._try_pending()) is True


def test_user_bus_runs_busctl_as_the_user_on_their_socket(monkeypatch):
    # busctl --machine=user@.host fails from a root system service ("Transport endpoint is not
    # connected"): every look said "Faction isn't answering" and updates waited for a restart.
    import pwd
    seen = {}
    monkeypatch.setattr(pwd, "getpwnam", lambda u: types.SimpleNamespace(pw_uid=1000, pw_gid=1000))
    monkeypatch.setattr(core.os if hasattr(core, "os") else __import__("os"), "getuid", lambda: 0)

    def run(cmd, **kw):
        seen.update(cmd=cmd, env=kw.get("env"))
        return _proc(0, "b true\n")
    monkeypatch.setattr(core.subprocess, "run", run)
    assert core._user_bus("p1", "call", "org.faction.Shell", "/org/faction/Shell",
                          "org.faction.Shell", "CanReload").stdout == "b true\n"
    assert seen["cmd"][:4] == ["setpriv", "--reuid=1000", "--regid=1000", "--init-groups"]
    assert seen["cmd"][4:6] == ["busctl", "--user"] and not any("--machine" in a for a in seen["cmd"])
    assert seen["env"]["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/run/user/1000/bus"
