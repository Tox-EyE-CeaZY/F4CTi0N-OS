"""Several apps open at once, recents, and getting the remote back from Steam (gamescope)."""
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from faction.games import ingame  # noqa: E402

SHELL, OVERLAY = "0x200001", "0x200005"
ENV = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":0"}


class FakeX:
    """Just enough of xprop/xwininfo on gamescope's Xwayland."""

    def __init__(self):
        self.wins = {SHELL: {}, OVERLAY: {"STEAM_OVERLAY": 1}}   # wid -> props
        self.sizes = {}
        self.root = {}
        self.calls = []

    def __call__(self, argv):
        self.calls.append(argv)
        argv = argv[:-2] if argv[-2:-1] == ["-display"] else argv
        out = ""
        if argv[:3] == ["xwininfo", "-root", "-children"]:
            out = "\n".join(f'     {w} "win": ("x" "X")  {self.sizes.get(w, "1920x1080")}+0+0  +0+0'
                            for w in self.wins)
        elif argv[0] == "xprop":
            target = self.root if argv[1] == "-root" else self.wins.setdefault(argv[2], {})
            rest = argv[2:] if argv[1] == "-root" else argv[3:]
            if "-set" in rest:
                i = rest.index("-set")
                target[rest[i + 1]] = [int(v) for v in rest[i + 2].split(",")]
            else:
                lines = []
                for name in rest:
                    v = target.get(name)
                    if v is None:
                        lines.append(f"{name}:  not found.")
                    else:
                        v = v if isinstance(v, list) else [v]
                        lines.append(f"{name}(CARDINAL) = " + ", ".join(map(str, v)))
                out = "\n".join(lines)
        return subprocess.CompletedProcess(argv, 0, out, "")

    def focus(self):
        return self.root.get("GAMESCOPECTRL_BASELAYER_APPID")


class P:
    def __init__(self, pid, rc=None):
        self.pid, self.rc = pid, rc

    def poll(self):
        return self.rc


def session(x, procs=None, t=None, kills=None):
    t = t if t is not None else [0.0]
    procs = procs if procs is not None else {}
    s = ingame.Session(runner=x, env=ENV, watch=False, clock=lambda: t[0], procs=lambda: dict(procs),
                       kill=lambda pid, sig: (kills.append((pid, sig)) if kills is not None else None,
                                              procs.pop(pid, None)))
    s.tag_shell(SHELL)
    s.tag_overlay(OVERLAY)
    return s


def test_several_apps_stay_open_and_recents_lists_them():
    x = FakeX()
    s = session(x)
    yt = {"id": "builtin:youtube", "title": "YouTube", "kind": "app", "source": "custom"}
    br = {"id": "builtin:browser", "title": "Browser", "kind": "app", "source": "custom"}
    s.started(yt, P(10))
    s.started(br, P(11))
    assert [a["id"] for a in s.list_running()] == ["builtin:browser", "builtin:youtube"]
    assert s.list_running()[0]["front"] is True
    s.back_to_home()
    assert x.focus()[0] == ingame.SHELL_APPID
    assert s.resume("builtin:youtube")
    assert x.focus()[0] == ingame.appid_for(yt)
    assert [a["id"] for a in s.list_running()] == ["builtin:youtube", "builtin:browser"]


def test_launch_brings_an_open_app_forward_instead_of_restarting(monkeypatch):
    from faction import games
    from faction.games import launcher, library
    x = FakeX()
    s = session(x)
    monkeypatch.setattr(ingame, "_session", s)
    started = []
    monkeypatch.setattr(launcher, "launch", lambda g: started.append(g["id"]) or P(20 + len(started)))
    monkeypatch.setattr(library, "mark_played", lambda _id: None)
    br = {"id": "builtin:browser", "title": "Browser", "kind": "app", "source": "custom", "exec": ["faction-browser"]}
    game = {"id": "desktop:supertux", "title": "SuperTux", "source": "desktop", "exec": ["supertux2"]}
    games.launch(br)
    games.launch(game)                       # the browser is NOT closed for the game
    s.back_to_home()
    games.launch(br)                         # already open: comes to the front, no second copy
    assert started == ["builtin:browser", "desktop:supertux"]
    assert s.front == "builtin:browser" and s.is_running("desktop:supertux")


def test_web_app_handed_to_the_open_browser_gets_its_window():
    """faction-browser --app=... while the browser runs: Chromium opens the window in the browser's
    process and the new launcher exits at once. Its new window is adopted, so it shows."""
    x = FakeX()
    s = session(x)
    x.wins["0x400001"] = {"_NET_WM_PID": 4242}               # the browser's window
    s.started({"id": "builtin:browser", "title": "Browser", "kind": "app", "source": "custom"}, P(4242))
    s.tag_game_windows("builtin:browser")
    yt = {"id": "builtin:youtube", "title": "YouTube", "kind": "app", "source": "custom"}
    s.started(yt, P(5000, rc=0))                              # handed off and exited
    x.wins["0x400009"] = {"_NET_WM_PID": 4242}               # new window, same browser process
    x.wins["0x40000a"] = {"_NET_WM_PID": 4242}
    x.sizes["0x40000a"] = "10x10"                             # a tiny popup is not the app
    assert s.tag_game_windows("builtin:youtube") == 1
    assert x.wins["0x400009"]["STEAM_GAME"] == [ingame.appid_for(yt)]
    assert "STEAM_GAME" not in x.wins["0x40000a"]
    assert s.is_running("builtin:youtube")
    s.resume("builtin:browser")                               # same process, but not the browser's window
    assert x.wins["0x400009"]["STEAM_GAME"] == [ingame.appid_for(yt)]
    del x.wins["0x400009"]                                    # its window closed: it's gone
    assert not s.is_running("builtin:youtube") and s.is_running("builtin:browser")


def test_home_takes_the_keys_back_from_steams_overlay():
    """After Steam, Home showed Faction but the remote still drove Steam: Steam's overlay window
    kept STEAM_INPUT_FOCUS, which gamescope honours even when it's invisible."""
    x = FakeX()
    procs = {300: ["/home/tv/.local/share/Steam/ubuntu12_32/steam", "-gamepadui"]}
    s = session(x, procs)
    x.wins["0x800001"] = {"STEAM_GAME": 769}                                  # Big Picture
    x.wins["0x800002"] = {"STEAM_OVERLAY": 1, "STEAM_INPUT_FOCUS": 1}        # Steam's overlay
    s.started({"id": ingame.STEAM_BIGPICTURE_ID, "title": "Steam", "kind": "game", "source": "custom",
               "exec": ["steam", "-gamepadui"]}, P(299))
    assert x.focus()[0] == 769
    s.back_to_home()
    assert x.focus()[0] == ingame.SHELL_APPID
    assert x.wins["0x800002"]["STEAM_INPUT_FOCUS"] == [0]
    assert x.wins[OVERLAY].get("STEAM_INPUT_FOCUS") == [0]                  # ours untouched (hidden)

    # Steam grabs focus and input again behind our back: the guard takes them back
    x.root["GAMESCOPECTRL_BASELAYER_APPID"] = [769]
    x.wins["0x800002"]["STEAM_INPUT_FOCUS"] = [2]
    assert s.guard(sleep=lambda _s: None, max_ticks=1) == 1
    assert x.focus()[0] == ingame.SHELL_APPID and x.wins["0x800002"]["STEAM_INPUT_FOCUS"] == [0]

    # back to Steam: Steam's own focus list comes back as it was
    assert s.resume(ingame.STEAM_BIGPICTURE_ID)
    assert x.focus() == [769, ingame.SHELL_APPID]
    assert s.guard(sleep=lambda _s: None, max_ticks=5) == 0                  # guard stops


def test_steam_frozen_on_shutting_down_is_cleared():
    x = FakeX()
    t = [0.0]
    kills = []
    procs = {300: ["/s/Steam/ubuntu12_32/steam"], 301: ["/s/Steam/ubuntu12_64/steamwebhelper", "-x"]}
    s = session(x, procs, t, kills)
    s.started({"id": ingame.STEAM_BIGPICTURE_ID, "title": "Steam", "kind": "game", "source": "custom"},
              P(299, rc=0))
    assert s.is_running(ingame.STEAM_BIGPICTURE_ID)
    del procs[300]                    # client exited, web helper stuck on "Shutting down Steam"
    t[0] = 1
    assert s.is_running(ingame.STEAM_BIGPICTURE_ID)
    t[0] = 1 + ingame.STEAM_STUCK_S
    assert not s.is_running(ingame.STEAM_BIGPICTURE_ID)
    assert (301, signal.SIGKILL) in kills
    assert x.focus() == [ingame.SHELL_APPID]


def test_steam_game_lives_while_its_process_does():
    x = FakeX()
    t = [0.0]
    procs = {}
    s = session(x, procs, t)
    s.started({"id": "steam:620", "title": "Portal 2", "source": "steam", "steam_appid": "620"}, P(50, rc=0))
    t[0] = 30
    assert s.is_running("steam:620")                 # still starting
    procs[77] = ["reaper", "SteamLaunch", "AppId=620", "--", "portal2"]
    assert s.is_running("steam:620")
    del procs[77]
    assert not s.is_running("steam:620")             # quit from inside the game


def test_quit_one_app_keeps_the_others(monkeypatch):
    x = FakeX()
    s = session(x)
    killed = []
    monkeypatch.setattr(ingame.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    a, b = P(10), P(11)
    s.started({"id": "app:a", "title": "A", "kind": "app", "source": "custom"}, a)
    s.started({"id": "app:b", "title": "B", "kind": "app", "source": "custom"}, b)
    monkeypatch.setattr(s, "_wait", lambda done, g: True)
    s.quit("app:a")
    assert killed == [(10, signal.SIGTERM)]
    assert [e["id"] for e in s.list_running()] == ["app:b"]


def test_steam_is_asked_to_shut_down_before_being_killed(monkeypatch):
    x = FakeX()
    procs = {300: ["/s/Steam/ubuntu12_32/steam"]}
    s = session(x, procs)
    ran = []
    monkeypatch.setattr(ingame.subprocess, "Popen", lambda argv, **kw: ran.append(argv))
    monkeypatch.setattr(ingame.time, "sleep", lambda _s: None)

    def wait(done, grace):
        procs.clear()                 # Steam shut down cleanly
        return done()
    monkeypatch.setattr(s, "_wait", wait)
    s.started({"id": ingame.STEAM_BIGPICTURE_ID, "title": "Steam", "kind": "game", "source": "custom",
               "exec": ["flatpak", "run", "com.valvesoftware.Steam", "-gamepadui"]}, P(299, rc=0))
    s.quit(ingame.STEAM_BIGPICTURE_ID)
    assert ran == [["flatpak", "run", "com.valvesoftware.Steam", "-shutdown"]]
    assert s.list_running() == []


def test_nothing_touches_x_outside_gamescope():
    calls = []
    s = ingame.Session(runner=lambda a: calls.append(a), env={}, watch=False)
    s.started({"id": "x", "source": "custom", "kind": "app"}, P(1))
    s.back_to_home()
    s.resume("x")
    assert calls == [] and not s.in_front()


def test_sandboxed_app_gets_to_exit_cleanly_before_its_wrapper(tmp_path):
    """Flatpak: the launch's root is bwrap, which SIGKILLs its child when it dies. Quitting must
    SIGTERM the app itself first (Chrome saves its cookies on a clean exit), not just the group."""
    wrapper = tmp_path / "bwrap"
    wrapper.write_text(
        f"#!{sys.executable}\n"      # direct shebang: the process is named bwrap, as the real one is
        "import os, signal, subprocess, sys\n"
        "child = subprocess.Popen(sys.argv[1:])\n"
        "def die(*_):\n"
        "    child.kill(); os._exit(0)\n"
        "signal.signal(signal.SIGTERM, die)\n"
        "child.wait()\n")
    wrapper.chmod(0o755)
    saved, ready = tmp_path / "saved", tmp_path / "ready"
    app = tmp_path / "app.py"
    app.write_text(
        "import signal, sys, time\n"
        f"def bye(*_):\n    time.sleep(0.3); open({str(saved)!r}, 'w').write('ok'); sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, bye)\n"
        f"open({str(ready)!r}, 'w').write('ok')\n"
        "while True: time.sleep(0.05)\n")
    proc = subprocess.Popen([str(wrapper), sys.executable, str(app)], start_new_session=True)
    try:
        for _ in range(200):           # wait until the app has its SIGTERM handler in place
            if ready.exists():
                break
            __import__("time").sleep(0.05)
        s = ingame.Session(runner=lambda argv: subprocess.CompletedProcess(argv, 0, "", ""),
                                 env={}, watch=False)
        s.started({"id": "app:chrome", "title": "Chrome", "kind": "app", "source": "flatpak"}, proc)
        s.quit("app:chrome", grace_s=3.0)
        proc.wait(timeout=5)
        assert saved.read_text() == "ok"
    finally:
        if proc.poll() is None:
            proc.kill()
