"""A preloaded app (faction.preload) runs hidden: not shown, not in the recents, frozen once ready,
and shown like any open app when it is opened."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from faction.games import ingame  # noqa: E402
from test_freeze import make  # noqa: E402
from test_running_apps import FakeX, P  # noqa: E402

ANDROID = {"id": "builtin:waydroid", "title": "Android Apps", "kind": "app", "source": "custom",
           "exec": ["/usr/libexec/faction/waydroid-launch"]}
YT = {"id": "builtin:youtube", "title": "YouTube", "kind": "app", "source": "custom"}


def hidden_session(tmp_path, t, x=None):
    s, fz = make(t, x=x)
    s.ANDROID_READY = str(tmp_path / "faction-android-home")
    s._marker = lambda on: (tmp_path / "marker").write_text("1") if on else \
        (tmp_path / "marker").unlink(missing_ok=True)
    return s, fz


def test_preloaded_android_is_hidden_and_frozen_once_ready(tmp_path):
    t = [0.0]
    x = FakeX()
    s, fz = hidden_session(tmp_path, t, x)
    s.preload(ANDROID, P(300))
    assert s.is_running("builtin:waydroid")          # a tile press brings it forward
    assert s.list_running() == []                    # not in the recents, not "open" for updates
    assert s.hidden_ids() == ["builtin:waydroid"]
    assert s.front is None
    assert x.focus() == [ingame.SHELL_APPID]          # never in gamescope's focus list
    assert (tmp_path / "marker").exists()             # waydroid-launch stays quiet
    t[0] = 10.0
    s.freeze_tick()
    assert not fz.frozen                              # still booting
    (tmp_path / "faction-android-home").write_text("com.google.android.tvlauncher\n")
    s.freeze_tick()
    assert fz.frozen == {"builtin:waydroid": (set(), True)}


def test_opening_a_preloaded_app_shows_it_and_thaws_it(tmp_path):
    t = [0.0]
    x = FakeX()
    s, fz = hidden_session(tmp_path, t, x)
    s.preload(ANDROID, P(300))
    (tmp_path / "faction-android-home").write_text("x\n")
    t[0] = 10.0
    s.freeze_tick()
    assert s.resume("builtin:waydroid")
    assert not fz.frozen
    assert s.hidden_ids() == []
    assert [a["id"] for a in s.list_running()] == ["builtin:waydroid"]
    assert x.focus()[0] == ingame.appid_for(ANDROID)
    assert not (tmp_path / "marker").exists()


def test_hidden_app_stays_out_of_the_focus_list_while_others_come_and_go(tmp_path):
    t = [0.0]
    x = FakeX()
    s, _fz = hidden_session(tmp_path, t, x)
    s.preload(ANDROID, P(300))
    s.started(YT, P(10))
    s.back_to_home()
    assert ingame.appid_for(ANDROID) not in x.focus()
    assert [a["id"] for a in s.list_running()] == ["builtin:youtube"]


def test_late_window_of_a_preloaded_app_is_not_shown(tmp_path):
    t = [0.0]
    x = FakeX()
    s, _fz = hidden_session(tmp_path, t, x)
    s._tree_pids = lambda root: {root}
    s.preload(ANDROID, P(300))
    x.wins["0x300001"] = {"_NET_WM_PID": 300}
    assert s.watch_late(s.apps["builtin:waydroid"], sleep=lambda _s: None, tries=1)
    assert s.front is None
    assert x.focus()[0] == ingame.SHELL_APPID


def test_quitting_a_preloaded_app_clears_the_marker(tmp_path):
    t = [0.0]
    s, _fz = hidden_session(tmp_path, t)
    s.preload(ANDROID, P(300, rc=0))
    s.quit("builtin:waydroid")
    assert not s.is_running("builtin:waydroid")
    assert not (tmp_path / "marker").exists()
