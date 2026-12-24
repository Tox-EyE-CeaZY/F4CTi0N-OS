import json
import sqlite3
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from faction.common import paths  # noqa: E402
from faction.games import art, desktop, heroic, launcher, library, lutris, steam, vdf
from faction.games import ingame as running  # noqa: E402
import faction.games as games  # noqa: E402

LIBFOLDERS = '''"libraryfolders"
{
\t"0" { "path" "%s" "apps" { "620" "1" } }
\t"1" { "path" "%s" }
}'''
ACF = '''"AppState"
{
\t"appid"\t\t"%s"
\t"name"\t\t"%s"
\t"StateFlags"\t\t"%s"
\t"installdir"\t\t"%s"
\t"LastPlayed"\t\t"%s"
}'''


def bvdf_shortcuts(entries):
    def s(k, v): return b"\x01" + k.encode() + b"\x00" + v.encode() + b"\x00"
    def i(k, v): return b"\x02" + k.encode() + b"\x00" + struct.pack("<i", v)
    out = b"\x00shortcuts\x00"
    for n, (appid, name, exe) in enumerate(entries):
        out += b"\x00" + str(n).encode() + b"\x00" + i("appid", appid) + s("AppName", name) + s("Exe", exe) \
            + i("IsHidden", 0) + b"\x00tags\x00\x08" + b"\x08"
    return out + b"\x08\x08"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    root = h / ".local/share/Steam"
    lib2 = tmp_path / "games2"
    (root / "steamapps").mkdir(parents=True)
    (lib2 / "steamapps").mkdir(parents=True)
    (root / "steamapps/libraryfolders.vdf").write_text(LIBFOLDERS % (root, lib2))
    (root / "steamapps/appmanifest_620.acf").write_text(ACF % (620, "Portal 2", 4, "Portal 2", 1700000000))
    (root / "steamapps/appmanifest_1493710.acf").write_text(ACF % (1493710, "Proton Experimental", 4, "Proton", 0))
    (lib2 / "steamapps/appmanifest_570.acf").write_text(ACF % (570, "Dota 2", 4, "dota", 0))
    (lib2 / "steamapps/appmanifest_999.acf").write_text(ACF % (999, "Half Downloaded", 1026 & ~4, "x", 0))
    cache = root / "appcache/librarycache"
    (cache / "620").mkdir(parents=True)
    (cache / "620/library_600x900.jpg").write_bytes(b"x")
    (cache / "570_library_hero.jpg").write_bytes(b"x")
    cfg = root / "userdata/123/config"
    cfg.mkdir(parents=True)
    (cfg / "shortcuts.vdf").write_bytes(bvdf_shortcuts([(-1234567, "Emu Station", '"/usr/bin/es"')]))
    # desktop entries
    xdg = tmp_path / "xdg"
    apps = xdg / "applications"
    apps.mkdir(parents=True)
    (apps / "supertux.desktop").write_text("[Desktop Entry]\nType=Application\nName=SuperTux\nExec=supertux2 %U\nCategories=Game;ArcadeGame;\nIcon=supertux\n")
    (apps / "kodi.desktop").write_text("[Desktop Entry]\nType=Application\nName=Kodi\nExec=kodi\nCategories=AudioVideo;\n")
    (apps / "hidden.desktop").write_text("[Desktop Entry]\nType=Application\nName=Hidden\nExec=x\nNoDisplay=true\n")
    (apps / "Portal 2.desktop").write_text("[Desktop Entry]\nType=Application\nName=Portal 2\nExec=steam steam://rungameid/620\nCategories=Game;\n")
    icons = xdg / "icons/hicolor/256x256/apps"
    icons.mkdir(parents=True)
    (icons / "supertux.png").write_bytes(b"x")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(xdg))
    monkeypatch.setattr(paths, "DATA", tmp_path / "factiondata")
    monkeypatch.setattr(paths, "RUNTIME", tmp_path / "run")
    monkeypatch.setattr(paths, "SYSTEM_CONFIG", tmp_path / "etc")
    monkeypatch.delenv("FACTION_TIER", raising=False)
    monkeypatch.setattr(paths, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(running, "_session", None)
    # library uses default HOME in scanners → point modules at fake home
    for m in (steam, heroic, lutris):
        monkeypatch.setattr(m, "HOME", h)
    monkeypatch.setattr(library, "SCANNERS", {
        "steam": lambda: steam.scan(h), "heroic": lambda: heroic.scan(h), "lutris": lambda: lutris.scan(h),
        "desktop": lambda: desktop.scan(h, include_apps=False)})
    monkeypatch.setattr(library.desktop, "scan", lambda home=None, include_apps=True, _f=desktop.scan: _f(h, include_apps))
    return h


def test_text_vdf_parses_nested_and_escapes():
    d = vdf.loads('"A" { "b" "x\\"y" // c\n "C" { "d" "1" } }')
    assert d == {"a": {"b": 'x"y', "c": {"d": "1"}}}


def test_steam_scan(home):
    g = {x["id"]: x for x in steam.scan(home)}
    assert set(g) == {"steam:620", "steam:570", "steam-shortcut:" + str(-1234567 & 0xFFFFFFFF)}
    assert g["steam:620"]["image"].endswith("620/library_600x900.jpg")
    assert g["steam:570"]["banner"].endswith("570_library_hero.jpg")
    sc = g["steam-shortcut:" + str(-1234567 & 0xFFFFFFFF)]
    assert sc["title"] == "Emu Station" and sc["exe"] == "/usr/bin/es"
    assert int(sc["steam_gameid"]) == ((-1234567 & 0xFFFFFFFF) << 32) | 0x02000000


def test_desktop_scan(home):
    items = {x["title"]: x for x in desktop.scan(home)}
    assert set(items) == {"SuperTux", "Kodi"}  # hidden + steam duplicate skipped
    assert items["SuperTux"]["kind"] == "game" and items["Kodi"]["kind"] == "app"
    assert items["SuperTux"]["exec"] == ["supertux2"]
    assert items["SuperTux"]["image"].endswith("supertux.png")


def test_heroic_and_lutris(home):
    cfg = home / ".config/heroic"
    (cfg / "legendaryConfig/legendary").mkdir(parents=True)
    (cfg / "legendaryConfig/legendary/installed.json").write_text(json.dumps({"Fortnite": {"title": "Fortnite", "install_path": "/g/f"}}))
    (cfg / "gog_store").mkdir()
    (cfg / "gog_store/installed.json").write_text(json.dumps({"installed": [{"appName": "123", "install_path": "/g/Witcher"}]}))
    (cfg / "store_cache").mkdir()
    (cfg / "store_cache/gog_library.json").write_text(json.dumps({"games": [{"app_name": "123", "title": "The Witcher", "art_square": "https://x/a.jpg"}]}))
    h = {g["id"]: g for g in heroic.scan(home)}
    assert h["heroic:gog:123"]["title"] == "The Witcher" and h["heroic:gog:123"]["image"] == "https://x/a.jpg"
    assert heroic.launch_argv(h["heroic:legendary:Fortnite"]) == ["heroic", "--no-gui", "heroic://launch?appName=Fortnite&runner=legendary"]
    ld = home / ".local/share/lutris"
    ld.mkdir(parents=True)
    con = sqlite3.connect(ld / "pga.db")
    con.execute("CREATE TABLE games (id INTEGER, slug TEXT, name TEXT, runner TEXT, installed INTEGER)")
    con.executemany("INSERT INTO games VALUES (?,?,?,?,?)", [(1, "celeste", "Celeste", "linux", 1),
                    (2, "dota", "Dota", "steam", 1), (3, "gone", "Gone", "wine", 0)])
    con.commit(); con.close()
    lg = lutris.scan(home)
    assert [g["title"] for g in lg] == ["Celeste"]
    assert lutris.launch_argv(lg[0]) == ["lutris", "lutris:rungameid/1"]


def test_library_custom_hide_and_order(home):
    ids = [g["id"] for g in games.scan()]
    assert ids[0] == "steam:620"  # most recently played first
    assert "desktop:supertux" in ids and "desktop:kodi" not in ids
    cands = games.candidates()
    kodi = next(c for c in cands if c["id"] == "desktop:kodi")
    games.add_custom(entry=kodi, kind="app")
    e = games.add_custom("RetroArch", ["retroarch", "-f"])
    assert e["id"] == "custom:retroarch" and e["action"] == {"type": "game", "id": "custom:retroarch"}
    ids = [g["id"] for g in games.scan()]
    assert "desktop:kodi" in ids and "custom:retroarch" in ids
    assert "desktop:kodi" not in [c["id"] for c in games.candidates()]
    games.hide("steam:570")
    assert "steam:570" not in [g["id"] for g in games.scan()]
    assert next(g for g in games.scan(include_hidden=True) if g["id"] == "steam:570")["hidden"]
    games.hide("steam:570", False)
    games.remove_custom("custom:retroarch")
    assert "custom:retroarch" not in [g["id"] for g in games.scan()]


def test_launcher_tiers_and_wrapping(home, monkeypatch):
    g = {x["id"]: x for x in games.scan()}
    monkeypatch.setenv("FACTION_TIER", "lite")
    assert not games.available()
    with pytest.raises(launcher.LaunchError):
        launcher.build(g["steam:620"])
    kodi = desktop.scan(home)
    assert launcher.build(next(k for k in kodi if k["title"] == "Kodi")) == ["kodi"]  # apps OK on lite
    monkeypatch.setenv("FACTION_TIER", "full")
    assert launcher.build(g["steam:620"]) == ["steam", "-silent", "steam://rungameid/620"]
    monkeypatch.setattr(launcher.shutil, "which", lambda n: "/usr/bin/gamescope")
    assert launcher.build(g["desktop:supertux"], env={})[:2] == ["gamescope", "-f"]
    assert launcher.build(g["desktop:supertux"], env={"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0"}) == ["supertux2"]


def test_tier_from_runtime_file(home, monkeypatch):
    (paths.RUNTIME).mkdir(parents=True)
    (paths.RUNTIME / "tier").write_text("lite\n")
    assert launcher.tier() == "lite"


def test_launch_records_play(home, monkeypatch):
    monkeypatch.setenv("FACTION_TIER", "full")
    started = []

    class P:
        pid = 999999
        def __init__(self, argv, **kw): started.append(argv)
        def poll(self): return None
    monkeypatch.setattr(launcher.subprocess, "Popen", P)
    games.launch("desktop:supertux")
    assert started == [["supertux2"]] or started[0][-1] == "supertux2"
    assert games.scan()[0]["id"] == "desktop:supertux"


def test_shared_library_registration(home, tmp_path):
    shared = tmp_path / "shared-lib"
    shared.mkdir()
    root = home / ".local/share/Steam"
    assert steam.ensure_shared_library(root, shared) is True
    assert steam.ensure_shared_library(root, shared) is False  # idempotent
    data = vdf.loads((root / "steamapps/libraryfolders.vdf").read_text())
    entry = data["libraryfolders"]["2"]
    assert entry["path"] == str(shared) and "apps" in entry
    assert data["libraryfolders"]["0"]["apps"] == {"620": "1"}  # existing content preserved
    (shared / "steamapps/appmanifest_400.acf").write_text(ACF % (400, "Portal", 4, "Portal", 0))
    assert "steam:400" in {g["id"] for g in steam.scan(home, shared)}


def test_shared_library_skipped_while_steam_runs(home, tmp_path):
    import os
    shared = tmp_path / "shared-lib"
    shared.mkdir()
    root = home / ".local/share/Steam"
    (home / ".local/share/steam.pid").write_text(str(os.getpid()))
    assert steam.ensure_shared_library(root, shared) is False


def test_every_entry_gets_art(home):
    for g in games.scan():
        assert g["image"] and g["banner"] and g["icon"], g["id"]
    tux = next(g for g in games.scan() if g["id"] == "desktop:supertux")
    assert tux["icon"].endswith("supertux.png")          # .desktop icon became the icon
    assert tux["image"].endswith(".gen.svg")              # cover generated
    svg = Path(tux["image"]).read_text()
    assert "data:image/png;base64," in svg and "SuperTux" in svg
    p2 = next(g for g in games.scan() if g["id"] == "steam:620")
    assert p2["image"].endswith("library_600x900.jpg")    # local Steam art wins


def test_fetch_art_steam_cdn_then_sgdb(home):
    calls = []

    def fetcher(url, headers):
        calls.append((url, headers.get("Authorization")))
        if "steamstatic" in url:
            return b"\x89PNG...." if url.endswith("logo.png") else (b"JPEG" if "hero" in url else None)
        if url.endswith("/games/steam/570"):
            return json.dumps({"success": True, "data": {"id": 42}}).encode()
        if "/grids/game/42" in url:
            return json.dumps({"success": True, "data": [{"url": "https://cdn2.steamgriddb.com/g.png"}]}).encode()
        if "/icons/game/42" in url:
            return json.dumps({"success": True, "data": []}).encode()
        if url.startswith("https://cdn2"):
            return b"\x89PNGgrid"
        return None
    dota = next(g for g in games.scan() if g["id"] == "steam:570")
    got = art.fetch(dota, fetcher, sgdb_key="k")
    assert set(got) == {"logo", "image"}  # banner already local
    assert ("https://www.steamgriddb.com/api/v2/games/steam/570", "Bearer k") in calls
    d2 = next(g for g in games.scan() if g["id"] == "steam:570")
    assert d2["image"].endswith("-image.png") and d2["logo"].endswith("-logo.png")
    assert d2["icon"].endswith(".gen.svg")


def test_fetch_art_respects_offline_setting(home):
    paths.SETTINGS.write_text(json.dumps({"art.online": False}))
    assert art.fetch({"id": "x", "title": "X", "steam_appid": "1"}, lambda u, h: b"x") == []


def _focus(cmds):
    """The last focus list written to gamescope."""
    sets = [c for c in cmds if "GAMESCOPECTRL_BASELAYER_APPID" in c and "-set" in c]
    return sets[-1][sets[-1].index("-set") + 2] if sets else None


def test_back_to_faction_flow(home):
    cmds = []

    class R:
        def __init__(self, argv): cmds.append(argv); self.stdout = ""
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    class P:
        pid = 999999
        rc = None
        def poll(self): return self.rc
    p = P()
    entry = {"id": "desktop:supertux", "title": "SuperTux", "source": "desktop"}
    s.started(entry, p)
    aid = running.appid_for(entry)
    assert cmds[-1][-3:] == [f"{aid},{running.SHELL_APPID}", "-display", ":1"]
    assert [a["label"] for a in s.overlay_actions()] == ["Back to Faction", "Quit SuperTux"]
    s.back_to_home()
    assert not s.in_game and _focus(cmds) == f"{running.SHELL_APPID},{aid}"
    s.resume()
    assert s.in_game
    p.rc = 0
    assert s.running() is None and s.overlay_actions() == []
    assert _focus(cmds) == str(running.SHELL_APPID)
    assert running.appid_for({"id": "steam:620", "steam_appid": "620"}) == 620


def test_focus_noop_outside_gamescope():
    cmds = []
    s = running.Session(runner=lambda a: cmds.append(a), env={})
    s.set_focus([1])
    assert cmds == []


def test_new_app_windows_get_tagged_and_focused(home):
    """Untagged windows stay hidden behind the shell in gamescope ("browser never opened")."""
    cmds, polls = [], []

    class R:
        def __init__(self, argv):
            cmds.append(argv)
            self.stdout = ""
            if argv[0] == "xwininfo":
                polls.append(1)
                self.stdout = "  0x400001 \"chromium\": ()" if len(polls) >= 3 else ""
            elif argv[:3] == ["xprop", "-id", "0x400001"] and "_NET_WM_PID" in argv:
                self.stdout = "_NET_WM_PID(CARDINAL) = 4242"
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    class P:
        pid = 4242
        def poll(self): return None
    p = P()
    entry = {"id": "builtin:browser", "title": "Browser", "kind": "app", "source": "custom"}
    s.started(entry, p)
    aid = running.appid_for(entry)
    assert s.watch_windows(p, tries=5, sleep=lambda _s: None)
    assert len(polls) == 3
    assert ["xprop", "-id", "0x400001", "-f", "STEAM_GAME", "32c", "-set", "STEAM_GAME", str(aid),
            "-display", ":1"] in cmds
    assert _focus(cmds) == f"{aid},{running.SHELL_APPID}"


def test_menus_draw_over_the_running_app(home):
    """Input / quick menu / Guide while an app shows: the shell's overlay window goes on top of the app
    (gamescope STEAM_OVERLAY), instead of the app being sent behind the shell."""
    cmds = []

    class R:
        def __init__(self, argv): cmds.append(argv); self.stdout = ""
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    def props():
        return [(c[4], c[8]) for c in cmds if c[:2] == ["xprop", "-id"] and c[2] == "0x600001"]
    s.tag_overlay("0x600001")
    assert props() == [("STEAM_OVERLAY", "1"), ("STEAM_INPUT_FOCUS", "0"), ("_NET_WM_WINDOW_OPACITY", "0")]
    cmds.clear()
    s.show_overlay("0x600001", True)
    assert props() == [("_NET_WM_WINDOW_OPACITY", str(0xFFFFFFFF)), ("STEAM_INPUT_FOCUS", "1")]
    cmds.clear()
    s.show_overlay("0x600001", False)     # keys go back to the app before it's invisible
    assert props() == [("STEAM_INPUT_FOCUS", "0"), ("_NET_WM_WINDOW_OPACITY", "0")]
    cmds.clear()
    s.show_overlay("0x600001", True, False)   # volume HUD: drawn over the app, app keeps the keys
    assert props() == [("STEAM_INPUT_FOCUS", "0"), ("_NET_WM_WINDOW_OPACITY", str(0xFFFFFFFF))]
    cmds.clear()
    s.show_overlay("0x600001", False, True)   # hidden never holds the keys
    assert props() == [("STEAM_INPUT_FOCUS", "0"), ("_NET_WM_WINDOW_OPACITY", "0")]

    class P:
        pid = 999999
        def poll(self): return None
    assert not s.in_front()
    s.started({"id": "builtin:youtube", "title": "YouTube", "source": "custom", "kind": "app"}, P())
    assert s.in_front()
    s.back_to_home()                      # shell is showing: menus open in the shell as before
    assert not s.in_front()

    outside = running.Session(runner=lambda a: cmds.append(a), env={})
    cmds.clear()
    outside.tag_overlay("0x1")
    outside.show_overlay("0x1", True)
    outside.started({"id": "x", "source": "custom"}, P())
    assert cmds == [] and not outside.in_front()


def test_store_clients_are_not_games(tmp_path):
    apps = tmp_path / ".local/share/applications"
    apps.mkdir(parents=True)
    for fn, name, ex in (("steam-bp.desktop", "Steam Big Picture", "steam -gamepadui"),
                         ("net.lutris.Lutris.desktop", "Lutris", "lutris %U"),
                         ("hgl.desktop", "Heroic Games Launcher", "heroic %U"),
                         ("celeste.desktop", "Celeste", "celeste")):
        (apps / fn).write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={ex}\nCategories=Game;\n")
    want = {"Steam Big Picture", "Lutris", "Heroic Games Launcher", "Celeste"}
    kinds = {x["title"]: x["kind"] for x in desktop.scan(tmp_path) if x["title"] in want}
    assert kinds == {"Steam Big Picture": "app", "Lutris": "app", "Heroic Games Launcher": "app", "Celeste": "game"}
    assert not desktop.is_launcher("Portal 2", "steam steam://rungameid/620")


def test_preview_before_focus_change(home, monkeypatch):
    from faction.games import preview
    from types import SimpleNamespace

    events = []
    s = running.Session(env={"DISPLAY": ":1", "XDG_CURRENT_DESKTOP": "gamescope"}, watch=False,
                        runner=lambda args: SimpleNamespace(stdout=""))
    s.shell_wid, s.overlay_wid = "0x11", "18"
    monkeypatch.setattr(s, "set_focus", lambda ids: events.append(("focus", ids[0])))

    def capture(display, appid, excluded):
        assert display == ":1" and excluded == {17, 18}
        events.append(("capture", appid))
        return "data:image/jpeg;base64,frame"

    monkeypatch.setattr(preview, "capture", capture)
    s.started({"id": "builtin:browser", "kind": "app"}, SimpleNamespace(pid=999999, poll=lambda: None))
    s.back_to_home()
    assert events[-2:] == [("capture", events[0][1]), ("focus", running.SHELL_APPID)]
    assert s.list_running()[0]["preview"].endswith("frame")
    s.back_to_home()
    assert sum(e[0] == "capture" for e in events) == 1


def test_preview_thumbnail_keeps_aspect_and_skips_black():
    import base64
    import io
    from PIL import Image
    from faction.games.preview import _thumbnail

    assert not _thumbnail(bytes(4 * 320 * 200), 320, 200)
    url = _thumbnail(bytes([0, 0, 255, 0]) * 800 * 600, 800, 600)
    image = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))
    assert image.size == (480, 360)
    assert image.getpixel((0, 0))[0] > 245


def test_window_watch_reads_each_foreign_window_once(home):
    """The watch polls fast (0.1 s) while an app starts; a window that isn't the app's is xprop'd once,
    not on every poll."""
    cmds, polls = [], []

    class R:
        def __init__(self, argv):
            cmds.append(argv)
            self.stdout = ""
            if argv[0] == "xwininfo":
                polls.append(1)
                self.stdout = "  0x500001 \"other\": ()  10x10+0+0  +0+0"
                if len(polls) >= 5:
                    self.stdout += "\n  0x400001 \"chromium\": ()"
            elif argv[:2] == ["xprop", "-id"] and "_NET_WM_PID" in argv:
                self.stdout = "_NET_WM_PID(CARDINAL) = " + ("4242" if argv[2] == "0x400001" else "99")
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    class P:
        pid = 4242
        def poll(self): return None
    entry = {"id": "builtin:browser", "title": "Browser", "kind": "app", "source": "custom"}
    s.started(entry, P())
    slept = []
    assert s.watch_windows(s.apps["builtin:browser"], sleep=slept.append)
    reads = [c for c in cmds if c[:3] == ["xprop", "-id", "0x500001"] and "_NET_WM_PID" in c]
    assert len(reads) == 1
    assert slept and all(x == 0.1 for x in slept)


def test_window_watch_waits_for_the_real_window_not_chromiums_helper(home):
    """Chromium maps a 10x10 client-leader window before its real one. The fast watch used to tag the
    helper, stop, and leave the real window untagged: YouTube played (sound) behind the shell."""
    cmds, polls = [], []

    class R:
        def __init__(self, argv):
            cmds.append(argv)
            self.stdout = ""
            if argv[0] == "xwininfo":
                polls.append(1)
                self.stdout = "  0x400001 \"chromium\": ()  10x10+-100+-100  +-100+-100"
                if len(polls) >= 4:
                    self.stdout += "\n  0x400005 \"YouTube\": (\"faction-youtube\")  1920x1080+0+0  +0+0"
            elif argv[:2] == ["xprop", "-id"] and "_NET_WM_PID" in argv:
                self.stdout = "_NET_WM_PID(CARDINAL) = 4242"
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    class P:
        pid = 4242
        def poll(self): return None
    entry = {"id": "builtin:youtube", "title": "YouTube", "kind": "app", "source": "custom"}
    s.started(entry, P())
    aid = running.appid_for(entry)
    assert s.watch_windows(s.apps["builtin:youtube"], sleep=lambda _s: None)
    assert len(polls) == 4                    # kept going past the helper, stopped at the real one
    tag = ["-f", "STEAM_GAME", "32c", "-set", "STEAM_GAME", str(aid), "-display", ":1"]
    assert ["xprop", "-id", "0x400005", *tag] in cmds
    assert s.apps["builtin:youtube"].windows == {"0x400001", "0x400005"}
    # the helper, once tagged, isn't xprop'd again on every poll
    assert len([c for c in cmds if c[:3] == ["xprop", "-id", "0x400001"] and "_NET_WM_PID" in c]) == 1
    assert _focus(cmds) == f"{aid},{running.SHELL_APPID}"


def test_flatpak_window_is_recognised_by_its_namespace_pid(home, monkeypatch):
    """Google Chrome (Flatpak, for Paramount+) runs in a bwrap PID namespace: its window says
    _NET_WM_PID = its pid inside the sandbox, not the host pid. The launcher stays alive (exec
    flatpak run), so it isn't 'handed off' either. Before this, the window was never tagged and
    the shell kept showing 'Opening Paramount+'."""
    cmds = []

    class R:
        def __init__(self, argv):
            cmds.append(argv)
            self.stdout = ""
            if argv[0] == "xwininfo":
                self.stdout = ("  0x300001 \"Kodi\": ()  1920x1080+0+0  +0+0\n"
                               "  0x400005 \"Paramount+\": ()  1920x1080+0+0  +0+0")
            elif argv[:2] == ["xprop", "-id"] and "_NET_WM_PID" in argv:
                self.stdout = "_NET_WM_PID(CARDINAL) = 2"   # both sandboxes call their app pid 2
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)
    monkeypatch.setattr(s, "_tree_pids", lambda root: {5000, 5001, 5002})
    monkeypatch.setattr(s, "_inner_pid", lambda pid: {5001: 1, 5002: 2}.get(pid))

    class P:
        pid = 5000
        def poll(self): return None
    entry = {"id": "builtin:paramount", "title": "Paramount+", "kind": "app", "source": "custom"}
    # Kodi's window was already there before the launch: same inner pid, but not ours.
    monkeypatch.setattr(s, "windows", lambda: [("0x300001", 1920, 1080)])
    s.started(entry, P())
    monkeypatch.setattr(s, "windows", lambda: [("0x300001", 1920, 1080), ("0x400005", 1920, 1080)])
    assert s.tag_game_windows(s.apps["builtin:paramount"]) == 1
    assert s.apps["builtin:paramount"].windows == {"0x400005"}


def test_launch_without_a_window_gives_front_back_to_faction(home):
    """A launch that never shows a window (Paramount+ waiting on Chrome, Waydroid) stayed "in front":
    menus and toasts went to the overlay over nothing, and the remote ended up reaching no window."""
    cmds = []

    class R:
        def __init__(self, argv):
            cmds.append(argv)
            self.stdout = ""
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    class P:
        pid = 4242
        def poll(self): return None
    entry = {"id": "builtin:waydroid", "title": "Android", "kind": "app", "source": "custom"}
    s.started(entry, P())
    assert s.front == "builtin:waydroid"
    assert s.watch_windows(s.apps["builtin:waydroid"], tries=3, sleep=lambda _s: None) is False
    assert s.front is None
    focus = [c for c in cmds if c[:2] == ["xprop", "-root"] and "-set" in c]
    assert focus and focus[-1][focus[-1].index("-set") + 2].startswith(str(running.SHELL_APPID))


def test_window_that_comes_after_the_watch_still_comes_to_the_front(home):
    """Android TV downloads ~1 GB and Paramount+ installs Chrome before their first window."""
    polls = []

    class R:
        def __init__(self, argv):
            self.stdout = ""
            if argv[0] == "xwininfo":
                polls.append(1)
                if len(polls) > 4:          # after the launch watch gave up
                    self.stdout = "  0x700005 \"Android\": (\"waydroid\")  1920x1080+0+0  +0+0"
            elif argv[:2] == ["xprop", "-id"] and "_NET_WM_PID" in argv:
                self.stdout = "_NET_WM_PID(CARDINAL) = 4242"
    env = {"GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0", "DISPLAY": ":1"}
    s = running.Session(runner=lambda a: R(a), env=env, watch=False)

    class P:
        pid = 4242
        def poll(self): return None
    entry = {"id": "builtin:waydroid", "title": "Android", "kind": "app", "source": "custom"}
    s.started(entry, P())
    app = s.apps["builtin:waydroid"]
    assert s.watch_windows(app, tries=3, sleep=lambda _s: None) is False    # no window yet: Faction in front
    assert s.front is None
    assert s.watch_late(app, sleep=lambda _s: None, tries=5) is True
    assert s.front == "builtin:waydroid"


# ---- update glyph for Steam games ----
def _acf(**kw):
    body = "".join(f'\t"{k}"\t\t"{v}"\n' for k, v in kw.items())
    return '"AppState"\n{\n' + body + '}'


def test_steam_manifest_update_flags():
    assert steam.manifest_update({"stateflags": "4"})["update_available"] is False
    assert steam.manifest_update({"stateflags": "6"})["update_available"] is True
    assert steam.manifest_update({"stateflags": "4", "buildid": "10", "targetbuildid": "12"})["update_available"]
    assert steam.manifest_update({"stateflags": "4", "buildid": "10", "targetbuildid": "0"})["update_available"] is False
    assert steam.manifest_update({"stateflags": "4", "bytestodownload": "500", "bytesdownloaded": "100"})["update_available"]
    assert steam.manifest_update({"stateflags": str(4 | 2 | 1048576)}).get("updating") is True


def test_steam_scan_marks_update_required(home):
    root = home / ".local/share/Steam"
    (root / "steamapps/appmanifest_620.acf").write_text(
        _acf(appid=620, name="Portal 2", StateFlags=6, installdir="Portal 2", buildid=100, TargetBuildID=101))
    g = {x["id"]: x for x in steam.scan(home)}
    assert g["steam:620"]["update_available"] and g["steam:620"]["update_source"] == "steam"
    assert g["steam:620"]["steam_buildid"] == "100" and g["steam:620"]["steam_branch"] == "public"
    assert g["steam:570"]["update_available"] is False


def test_steam_check_update_compares_branch_build(home):
    root = home / ".local/share/Steam"
    (root / "steamapps/appmanifest_620.acf").write_text(
        _acf(appid=620, name="Portal 2", StateFlags=4, installdir="Portal 2", buildid=100))
    seen = []

    def api(url, latest="105"):
        seen.append(url)
        return {"status": "success", "data": {"620": {"depots": {"branches": {"public": {"buildid": latest}}}}}}
    game = next(x for x in steam.scan(home) if x["id"] == "steam:620")
    assert steam.check_update(game, get_json=api) == {"update": True, "latest": "105"}
    assert seen == ["https://api.steamcmd.net/v1/info/620"]
    # the glyph stays until Steam has installed the new build
    again = next(x for x in steam.scan(home) if x["id"] == "steam:620")
    assert again["update_available"] and again["update_source"] == "check"
    (root / "steamapps/appmanifest_620.acf").write_text(
        _acf(appid=620, name="Portal 2", StateFlags=4, installdir="Portal 2", buildid=105))
    assert not next(x for x in steam.scan(home) if x["id"] == "steam:620")["update_available"]
    # up to date
    game = next(x for x in steam.scan(home) if x["id"] == "steam:620")
    assert steam.check_update(game, get_json=lambda u: api(u, "105"))["update"] is False


def test_steam_check_update_cant_tell():
    with pytest.raises(steam.CheckError):
        steam.check_update({"id": "steam-shortcut:1"})
    def private(url):
        return {"data": {"620": {"depots": {"branches": {"public": {"buildid": "1"}}}}}}
    with pytest.raises(steam.CheckError, match="private"):
        steam.check_update({"steam_appid": "620", "steam_buildid": "1", "steam_branch": "secret"}, get_json=private)
    def down(url):
        raise OSError("no network")
    with pytest.raises(steam.CheckError, match="network"):
        steam.check_update({"steam_appid": "620", "steam_buildid": "1"}, get_json=down)
