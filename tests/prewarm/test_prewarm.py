"""faction.prewarm: what it reads for an app, and that it backs off (memory, pressure, games, budget)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from faction import prewarm  # noqa: E402

GiB = 1 << 30


def test_backs_off_on_low_memory_pressure_and_games():
    ok = dict(mem=lambda: {"MemTotal": 8 * GiB, "MemAvailable": 5 * GiB}, psi=lambda k: 0.0, game=lambda: False)
    assert prewarm.why_not(**ok) is None
    # 25 % of RAM must stay free (2 GiB of 8)
    assert "memory" in prewarm.why_not(**dict(ok, mem=lambda: {"MemTotal": 8 * GiB, "MemAvailable": GiB + 1}))
    assert prewarm.why_not(**dict(ok, psi=lambda k: 5.0 if k == "memory" else 0.0)) == "memory pressure"
    assert prewarm.why_not(**dict(ok, psi=lambda k: 50.0 if k == "io" else 0.0)) == "disk busy"
    assert prewarm.why_not(**dict(ok, game=lambda: True)) == "a game is running"


def test_game_detection_by_steam_launch_argv(tmp_path):
    def proc(pid, *argv):
        d = tmp_path / str(pid)
        d.mkdir()
        (d / "cmdline").write_bytes("\0".join(argv).encode() + b"\0")
    proc(10, "/usr/bin/steam", "-gamepadui")
    proc(11, "bash", "-c", "echo SteamLaunch")      # the word in a script isn't a game
    assert not prewarm.game_running(str(tmp_path))
    proc(12, "/home/u/.steam/ubuntu12_32/reaper", "SteamLaunch", "AppId=620", "--", "portal2")
    assert prewarm.game_running(str(tmp_path))


def test_stops_at_budget_and_when_a_check_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(prewarm, "resident", lambda fd, size: 0.0)
    files = []
    for i in range(3):
        f = tmp_path / f"f{i}"
        f.write_bytes(b"x" * (3 << 20))
        files.append(f)
    n, why = prewarm.warm(iter(files), budget=4 << 20, check=lambda: None, sleep=lambda s: None)
    assert why == "budget" and n == 4 << 20
    monkeypatch.setattr(prewarm, "CHECK_EVERY", 1 << 20)
    n, why = prewarm.warm(iter(files), budget=1 << 30, check=lambda: "a game is running", sleep=lambda s: None)
    assert why == "a game is running" and n == 1 << 20
    n, why = prewarm.warm(iter(files), budget=1 << 30, check=lambda: None, sleep=lambda s: None)
    assert why == "done" and n == 9 << 20


def test_skips_files_still_in_cache(tmp_path, monkeypatch):
    f = tmp_path / "warm"
    f.write_bytes(b"x" * (2 << 20))
    monkeypatch.setattr(prewarm, "resident", lambda fd, size: 1.0)
    assert prewarm.warm(iter([f]), budget=1 << 30, check=lambda: None, sleep=lambda s: None) == (0, "done")


def test_rate_limit_sleeps(tmp_path, monkeypatch):
    monkeypatch.setattr(prewarm, "resident", lambda fd, size: 0.0)
    f = tmp_path / "big"
    f.write_bytes(b"x" * (4 << 20))
    slept = []
    prewarm.warm(iter([f]), budget=1 << 30, check=lambda: None, sleep=slept.append, clock=lambda: 0.0,
                 rate=1 << 20)
    assert round(sum(slept)) >= 3          # 4 MiB at 1 MiB/s, with a clock that doesn't move


def test_flatpak_app_and_its_runtime_libraries(tmp_path, monkeypatch):
    root = tmp_path / "flatpak"
    app = root / "app/tv.kodi.Kodi/current/active"
    (app / "files/bin").mkdir(parents=True)
    (app / "files/bin/kodi").write_text("elf")
    (app / "metadata").write_text("[Application]\nname=tv.kodi.Kodi\nruntime=org.freedesktop.Platform/x86_64/24.08\n")
    rt = root / "runtime/org.freedesktop.Platform/x86_64/24.08/active/files"
    (rt / "lib").mkdir(parents=True)
    (rt / "lib/libc.so.6").write_text("elf")
    (rt / "share/doc").mkdir(parents=True)
    (rt / "share/doc/README").write_text("not needed to start")
    monkeypatch.setattr(prewarm, "FLATPAK_ROOTS", (root,))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "nohome"))

    from faction.pkg import registry
    monkeypatch.setattr(registry, "get", lambda i: {"id": i, "type": "flatpak", "flatpak_ref": "tv.kodi.Kodi"})
    files = {p.name for p in prewarm.files_under(prewarm.paths_for("app:kodi", settings={}))}
    assert files == {"kodi", "libc.so.6"}


def test_builtins_use_chromium_unless_a_flatpak_engine_is_installed(tmp_path, monkeypatch):
    chrome = tmp_path / "chromium-browser"
    (chrome / "locales").mkdir(parents=True)
    (chrome / "chromium-browser").write_text("elf")
    (chrome / "locales/en-US.pak").write_text("x")
    (chrome / "locales/de.pak").write_text("x")
    monkeypatch.setattr(prewarm, "CHROMIUM_DIRS", (str(chrome),))
    monkeypatch.setattr(prewarm, "FLATPAK_ROOTS", (tmp_path / "none",))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "nohome"))
    files = {p.name for p in prewarm.files_under(prewarm.paths_for("builtin:youtube", settings={}))}
    assert files == {"chromium-browser", "en-US.pak"}
    assert prewarm.paths_for("builtin:steam", settings={}) == []      # games/launchers aren't prewarmed


def test_recent_keys_newest_first(monkeypatch):
    from faction.games import library
    monkeypatch.setattr(library, "load_state", lambda: {"last_played": {
        "builtin:browser": 100, "steam:620": 500, "app:kodi": 300, "builtin:youtube": 200}})
    assert prewarm.recent_keys() == ["app:kodi", "builtin:youtube", "builtin:browser"]


def test_off_switch(monkeypatch, capsys):
    monkeypatch.setattr(prewarm, "_settings", lambda: {"prewarm.enabled": False})
    monkeypatch.setattr(prewarm, "warm", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read")))
    assert prewarm.main([]) == 0
