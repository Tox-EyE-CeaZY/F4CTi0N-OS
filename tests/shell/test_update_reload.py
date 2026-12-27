"""When a Faction app update may restart the shell (Shell.reload_blocker / reload)."""
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")


def _me(front=None, pip=False, off=False, apps=(), hidden=()):
    from faction_shell.backend import Shell
    quit_ = []
    me = SimpleNamespace(_front_id=front, pip=SimpleNamespace(active=pip),
                         power_=SimpleNamespace(_off=off), _mock=False,
                         providers=SimpleNamespace(hidden_apps=lambda: list(hidden),
                                                   quit_app=lambda i: quit_.append(("hidden", i))),
                         _open_apps=lambda: list(apps), quitApp=quit_.append,
                         RELOAD_ASLEEP=None, RELOAD_CLOSE_S=Shell.RELOAD_CLOSE_S,
                         install_forced=lambda: False)
    return Shell, me, quit_


def test_nothing_open_can_reload():
    Shell, me, _ = _me()
    assert Shell.reload_blocker(me) == ""


def test_open_app_waits_until_the_screen_is_off():
    Shell, me, _ = _me(front="builtin:android", apps=[{"id": "builtin:android", "title": "Android", "kind": "app", "front": True}])
    assert Shell.reload_blocker(me).startswith("Android is open")
    me.power_._off = True
    assert Shell.reload_blocker(me) == ""


def test_app_behind_home_also_waits():
    Shell, me, _ = _me(apps=[{"id": "builtin:browser", "title": "Browser", "kind": "app"}])
    assert Shell.reload_blocker(me).startswith("Browser is open")


def test_frozen_game_is_never_closed_even_when_resting():
    Shell, me, _ = _me(off=True, apps=[{"id": "steam:1", "title": "Celeste", "kind": "game"},
                                       {"id": "builtin:browser", "title": "Browser", "kind": "app"}])
    assert Shell.reload_blocker(me) == "Celeste is open (installs after you close it)"
    me._open_apps = lambda: [{"id": "x", "title": "Old entry"}]       # no kind: treated as a game
    assert Shell.reload_blocker(me).startswith("Old entry is open")


def test_picture_in_picture_always_blocks():
    Shell, me, _ = _me(pip=True, off=True)
    assert Shell.reload_blocker(me) == "Picture-in-picture is on"


def test_resting_reload_closes_apps_and_stays_asleep(tmp_path, monkeypatch):
    from faction_shell import backend
    Shell, me, quit_ = _me(off=True, apps=[{"id": "builtin:android", "title": "Android", "kind": "app"}])
    me.RELOAD_ASLEEP = tmp_path / "faction" / "reload-asleep"
    exits, timers = [], []
    monkeypatch.setattr(backend.QCoreApplication, "exit", staticmethod(exits.append))
    monkeypatch.setattr(backend.QTimer, "singleShot", staticmethod(lambda ms, fn: timers.append((ms, fn))))
    Shell.reload(me)
    assert quit_ == ["builtin:android"] and me.RELOAD_ASLEEP.exists()
    assert not exits and timers and timers[0][0] == Shell.RELOAD_CLOSE_S
    timers[0][1]()
    assert exits == [75]


def test_preloaded_android_never_blocks_but_is_closed_before_the_restart(monkeypatch):
    from faction_shell import backend
    Shell, me, quit_ = _me(hidden=["builtin:waydroid"])
    assert Shell.reload_blocker(me) == ""           # not open: running_apps leaves it out
    exits, timers = [], []
    monkeypatch.setattr(backend.QCoreApplication, "exit", staticmethod(exits.append))
    monkeypatch.setattr(backend.QTimer, "singleShot", staticmethod(lambda ms, fn: timers.append((ms, fn))))
    Shell.reload(me)
    assert quit_ == [("hidden", "builtin:waydroid")]
    assert not exits and timers[0][0] == Shell.RELOAD_CLOSE_S


def test_install_now_closes_everything_after_asking(monkeypatch):
    # Install now: the press (and the OK on the prompt for a game) is the go-ahead.
    Shell, me, quit_ = _me(apps=[{"id": "steam:1", "title": "Celeste", "kind": "game"},
                                 {"id": "builtin:browser", "title": "Browser", "kind": "app"}])
    asked = []
    me.installPrompt = SimpleNamespace(emit=lambda t, g: asked.append((t, g)))
    me._install_forced_until = 0.0
    me.INSTALL_FORCE_S = Shell.INSTALL_FORCE_S
    me.install_forced = lambda: Shell.install_forced(me)
    Shell.installUpdateNow(me, False)
    assert asked and asked[0][1] is True
    assert "closes Celeste and Browser" in asked[0][0] and "Celeste is a game" in asked[0][0]
    assert quit_ == [] and not me.install_forced()

    from faction_shell import backend
    monkeypatch.setattr(backend, "_pause_all_media", lambda: None)
    monkeypatch.setattr(backend.QTimer, "singleShot", lambda ms, fn: None)
    me.toast = SimpleNamespace(emit=lambda *a: None)
    me._install_now_call = lambda: None
    Shell.installUpdateNow(me, True)
    assert quit_ == ["steam:1", "builtin:browser"]
    assert me.install_forced() and Shell.reload_blocker(me) == ""
