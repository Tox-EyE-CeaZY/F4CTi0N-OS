"""Apps and games behind Faction are frozen (console-style suspend) and thawed when they come back."""
import json
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from faction.games import freeze, ingame  # noqa: E402
from test_running_apps import ENV, FakeX, P, SHELL, OVERLAY  # noqa: E402


# --------------------------------------------------------------------------- Freezer
def fake_proc(root: Path, pid: int, start: str = "100", cgroup: str = "0::/user.slice/session-2.scope"):
    d = root / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    fields = ["S"] + ["0"] * 18 + [start]          # field 22 = starttime
    (d / "stat").write_text(f"{pid} (app) " + " ".join(fields) + " 0 0\n")
    (d / "cgroup").write_text(cgroup + "\n")


class Runs:
    def __init__(self, units_out="", fail=()):
        self.calls, self.units_out, self.fail = [], units_out, set(fail)

    def __call__(self, argv):
        self.calls.append(argv)
        rc = 1 if any(f in " ".join(argv) for f in self.fail) else 0
        out = self.units_out if "list-units" in argv else ""
        return subprocess.CompletedProcess(argv, rc, out, "")


def freezer(tmp_path, runs=None, sigs=None, spawned=None):
    sigs = sigs if sigs is not None else []
    spawned = spawned if spawned is not None else []
    f = freeze.Freezer(run=runs or Runs(), signal_fn=lambda p, s: sigs.append((p, s)),
                       proc_root=str(tmp_path / "proc"), state_dir=tmp_path / "rt", spawn=spawned.append)
    return f, sigs


def test_freeze_stops_the_tree_and_thaw_continues_it(tmp_path):
    for pid in (50, 51):
        fake_proc(tmp_path / "proc", pid)
    f, sigs = freezer(tmp_path)
    assert f.freeze("game", {50, 51, 999})          # 999 is already gone
    assert sorted(sigs) == [(50, signal.SIGSTOP), (51, signal.SIGSTOP)]
    assert json.loads((tmp_path / "rt" / "frozen.json").read_text())["game"]["pids"] == [[50, "100"], [51, "100"]]
    sigs.clear()
    assert f.thaw("game")
    assert sorted(sigs) == [(50, signal.SIGCONT), (51, signal.SIGCONT)]
    assert not f.is_frozen("game")
    assert json.loads((tmp_path / "rt" / "frozen.json").read_text()) == {}


def test_thaw_never_signals_a_reused_pid(tmp_path):
    fake_proc(tmp_path / "proc", 50, start="100")
    f, sigs = freezer(tmp_path)
    f.freeze("game", {50})
    fake_proc(tmp_path / "proc", 50, start="777")   # the game died; something else got pid 50
    sigs.clear()
    f.thaw("game")
    assert sigs == []


def test_flatpak_scopes_use_the_cgroup_freezer(tmp_path):
    scope = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-flatpak-com.google.Chrome-4242.scope"
    fake_proc(tmp_path / "proc", 60)                          # `flatpak run` itself, outside the scope
    fake_proc(tmp_path / "proc", 61, cgroup=scope)            # Chrome
    runs = Runs(units_out="app-flatpak-com.google.Chrome-4242.scope loaded active running x\n"
                          "app-flatpak-com.google.Chrome-4300.scope loaded active running portal helper\n"
                          "app-flatpak-org.other.App-1.scope loaded active running y\n")
    f, sigs = freezer(tmp_path, runs)
    assert f.freeze("builtin:paramount", {60, 61})
    frozen_units = [c[-1] for c in runs.calls if c[:3] == ["systemctl", "--user", "freeze"]]
    assert frozen_units == ["app-flatpak-com.google.Chrome-4242.scope", "app-flatpak-com.google.Chrome-4300.scope"]
    assert sigs == [(60, signal.SIGSTOP)]                     # 61 is in a frozen scope
    runs.calls.clear()
    f.thaw("builtin:paramount")
    assert [c[-1] for c in runs.calls if c[:3] == ["systemctl", "--user", "thaw"]] == frozen_units


def test_scope_that_wont_freeze_falls_back_to_signals(tmp_path):
    scope = "0::/user.slice/app-flatpak-tv.kodi.Kodi-9.scope"
    fake_proc(tmp_path / "proc", 61, cgroup=scope)
    f, sigs = freezer(tmp_path, Runs(units_out="app-flatpak-tv.kodi.Kodi-9.scope loaded active running k\n",
                                     fail=["--user freeze"]))
    assert f.freeze("kodi", {61})
    assert sigs == [(61, signal.SIGSTOP)]


def test_android_freezes_the_container_and_marks_it(tmp_path):
    runs = Runs()
    f, _ = freezer(tmp_path, runs)
    assert f.freeze("builtin:waydroid", set(), android=True)
    assert runs.calls[-1][-1] == "id.waydro.ContainerManager.Freeze"
    assert (tmp_path / "rt" / "android-frozen").exists()       # boot watchdog pauses
    f.thaw("builtin:waydroid")
    assert runs.calls[-1][-1] == "id.waydro.ContainerManager.Unfreeze"
    assert not (tmp_path / "rt" / "android-frozen").exists()


def test_android_that_wont_freeze_isnt_recorded(tmp_path):
    f, _ = freezer(tmp_path, Runs(fail=["Freeze"]))
    assert not f.freeze("builtin:waydroid", set(), android=True)
    assert not f.is_frozen("builtin:waydroid")
    assert not (tmp_path / "rt" / "android-frozen").exists()


def test_a_new_shell_thaws_what_the_old_one_left_frozen(tmp_path):
    fake_proc(tmp_path / "proc", 50)
    old, _ = freezer(tmp_path)
    old.freeze("game", {50})
    new, sigs = freezer(tmp_path)
    assert new.recover() == 1
    assert sigs == [(50, signal.SIGCONT)]
    assert json.loads((tmp_path / "rt" / "frozen.json").read_text()) == {}


# --------------------------------------------------------------------------- Session
class FakeFreezer:
    def __init__(self):
        self.frozen, self.log = {}, []

    def is_frozen(self, app_id):
        return app_id in self.frozen

    def freeze(self, app_id, pids, android=False):
        self.frozen[app_id] = (set(pids), android)
        self.log.append(("freeze", app_id))
        return True

    def thaw(self, app_id):
        self.log.append(("thaw", app_id))
        return self.frozen.pop(app_id, None) is not None

    def unfreeze_android(self):
        self.log.append(("unfreeze_android",))


def make(t, procs=None, enabled=True, x=None, kills=None):
    procs = procs if procs is not None else {}
    fz = FakeFreezer()
    s = ingame.Session(runner=x or FakeX(), env=ENV, watch=False, clock=lambda: t[0], procs=lambda: dict(procs),
                       kill=lambda pid, sig: kills.append((pid, sig)) if kills is not None else None,
                       freezer=fz)
    s.tag_shell(SHELL)
    s.tag_overlay(OVERLAY)
    s.freeze_enabled = lambda: enabled
    s._tree_pids = lambda root: {root, root + 1}
    s._is_android = lambda app: app.id == "builtin:waydroid"
    s._native_audio = lambda pids: False
    s._downloading = lambda: False
    return s, fz


GAME = {"id": "local:celeste", "title": "Celeste", "kind": "game", "source": "local"}
YT = {"id": "builtin:youtube", "title": "YouTube", "kind": "app", "source": "custom"}


def opened(s, entry, pid):
    s.started(entry, P(pid))
    s.apps[entry["id"]].main_seen = True


def test_a_game_behind_faction_freezes_after_the_delay_and_thaws_on_resume():
    t = [0.0]
    s, fz = make(t)
    opened(s, GAME, 100)
    s.back_to_home()
    t[0] = 1.0
    s.freeze_tick()
    assert not fz.frozen                            # quick Home-and-back costs nothing
    t[0] = 1.0 + ingame.FREEZE_DELAY_S
    assert s.freeze_tick() == 0
    assert fz.frozen == {"local:celeste": ({100, 101}, False)}
    assert s.resume("local:celeste")
    assert ("thaw", "local:celeste") in fz.log and not fz.frozen


def test_the_app_in_front_is_never_frozen_but_the_one_behind_it_is():
    t = [0.0]
    s, fz = make(t)
    opened(s, GAME, 100)
    opened(s, YT, 200)                              # YouTube opened over the game
    t[0] = 10.0
    s.freeze_tick()
    assert set(fz.frozen) == {"local:celeste"}


def test_playing_music_or_pip_keeps_running_until_it_stops():
    t = [0.0]
    s, fz = make(t)
    opened(s, YT, 200)
    playing = {"on": True}
    seen = []
    s.keep_running = lambda entry, pids: (seen.append(set(pids)), "playing" if playing["on"] else "")[1]
    s.back_to_home()
    t[0] = 10.0
    assert s.freeze_tick() == 1                     # still running, looked at again later
    assert not fz.frozen and {200, 201} <= seen[0]
    playing["on"] = False
    t[0] = 13.0
    s.freeze_tick()
    assert "builtin:youtube" in fz.frozen


def test_downloads_and_native_pipewire_audio_keep_an_app_running():
    t = [0.0]
    s, fz = make(t)
    opened(s, YT, 200)
    s.back_to_home()
    t[0] = 10.0
    s._downloading = lambda: True
    s.freeze_tick()
    assert not fz.frozen and s.apps["builtin:youtube"].keep_reason == "downloading"
    s._downloading = lambda: False
    s._native_audio = lambda pids: True
    s.freeze_tick()
    assert not fz.frozen and s.apps["builtin:youtube"].keep_reason == "native audio"


def test_an_app_still_starting_is_left_alone():
    t = [0.0]
    s, fz = make(t)
    s.started(GAME, P(100))                         # no window yet (first-run download)
    s.back_to_home()
    t[0] = 10.0
    s.freeze_tick()
    assert not fz.frozen


def test_setting_off_freezes_nothing():
    t = [0.0]
    s, fz = make(t, enabled=False)
    opened(s, GAME, 100)
    s.back_to_home()
    t[0] = 10.0
    s.freeze_tick()
    assert not fz.frozen


def test_quit_thaws_first_so_the_app_can_close_cleanly():
    t = [0.0]
    kills = []
    s, fz = make(t, kills=kills)
    opened(s, GAME, 100)
    s.back_to_home()
    t[0] = 10.0
    s.freeze_tick()
    s._killpg = lambda app, sig: kills.append(("pg", sig))
    s.apps["local:celeste"].proc.rc = None
    s._wait = lambda done, grace: True
    s._sandboxed_pids = lambda root: []
    s.quit("local:celeste")
    assert fz.log.index(("thaw", "local:celeste")) < len(fz.log)
    assert kills and kills[0] == ("pg", signal.SIGTERM)
    assert not fz.frozen


def test_android_freezes_its_container_once_booted(tmp_path):
    t = [0.0]
    s, fz = make(t)
    s.ANDROID_READY = str(tmp_path / "faction-android-home")
    opened(s, {"id": "builtin:waydroid", "title": "Android", "kind": "app"}, 300)
    s.back_to_home()
    t[0] = 10.0
    s.freeze_tick()
    assert not fz.frozen                            # still booting
    (tmp_path / "faction-android-home").write_text("com.google.android.tvlauncher\n")
    s.freeze_tick()
    assert fz.frozen == {"builtin:waydroid": (set(), True)}
    s.resume("builtin:waydroid")
    assert not fz.frozen


def test_android_is_asked_to_unfreeze_even_if_it_froze_itself():
    t = [0.0]
    s, fz = make(t)
    opened(s, {"id": "builtin:waydroid", "title": "Android", "kind": "app"}, 300)
    s.back_to_home()
    s.resume("builtin:waydroid")
    assert ("unfreeze_android",) in fz.log


def test_steam_keeps_downloading_but_its_games_freeze():
    t = [0.0]
    procs = {500: ["/home/u/.steam/ubuntu12_32/steam", "-gamepadui"],
             700: ["/home/u/.steam/ubuntu12_32/reaper", "SteamLaunch", "AppId=413150", "--", "game"]}
    s, fz = make(t, procs=procs)
    steam = {"id": "steam:bigpicture", "title": "Steam", "kind": "game", "source": "custom"}
    s.started(steam, P(400))
    s.back_to_home()
    t[0] = 10.0
    s.freeze_tick()
    assert fz.frozen == {"steam:bigpicture": ({700, 701}, False)}   # the game, not Steam (500)


def test_a_closed_app_drops_its_frozen_record():
    t = [0.0]
    s, fz = make(t)
    opened(s, GAME, 100)
    s.back_to_home()
    t[0] = 10.0
    s.freeze_tick()
    s.apps["local:celeste"].proc.rc = 0
    s.apps["local:celeste"].windows.clear()
    s.prune()
    assert not fz.frozen and "local:celeste" not in s.apps


def test_opening_another_android_app_thaws_the_frozen_container_first():
    t = [0.0]
    s, fz = make(t)
    opened(s, {"id": "builtin:waydroid", "title": "Android", "kind": "app"}, 300)
    fz.frozen["builtin:waydroid"] = (set(), True)
    s.front = None
    assert ingame.is_android_entry({"id": "android:com.netflix", "exec": ["/usr/libexec/faction/waydroid-launch", "app"]})
    s.thaw_android()
    assert not fz.frozen


def test_thawed_android_is_made_to_draw_again(tmp_path):
    spawned = []
    f, _ = freezer(tmp_path, Runs(), spawned=spawned)
    f.freeze("builtin:waydroid", set(), android=True)
    assert spawned == []
    f.thaw("builtin:waydroid")
    assert spawned == [[freeze.ANDROID_APPS, "refresh"]]


def test_android_woken_behind_faction_is_not_frozen_again_while_held():
    t = [0.0]
    s, fz = make(t)
    opened(s, {"id": "builtin:waydroid", "title": "Android", "kind": "app"}, 300)
    s.back_to_home()
    t[0] = 10.0
    fz.frozen["builtin:waydroid"] = (set(), True)
    s.thaw_android(hold_s=13.0)            # an Android app's tile: switch it behind Faction, then show
    assert not fz.frozen
    t[0] = 20.0
    s.freeze_tick()
    assert not fz.frozen                   # still held
    assert s.apps["builtin:waydroid"].bg_since == 23.0   # then the usual delay applies again
