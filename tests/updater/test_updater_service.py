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
    ev = _check(iface)
    assert ev[0] == ("UpdateReady", "app", "224")
    assert ev[1][0] == "CheckFinished" and ev[1][1] and "downloaded" in ev[1][2]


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
