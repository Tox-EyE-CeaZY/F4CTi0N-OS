"""android-recs: Android's Watch Next and app rows copied for Faction's Home."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import threading
from pathlib import Path

FILES = Path(__file__).resolve().parents[2] / "image/files"
TOOL = FILES / "usr/libexec/faction/android-recs"


def _load(monkeypatch=None, lib=None):
    if monkeypatch and lib:
        monkeypatch.setenv("FACTION_WAYDROID_LIB", str(lib))
    loader = importlib.machinery.SourceFileLoader("android_recs", str(TOOL))
    spec = importlib.util.spec_from_loader("android_recs", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


WATCH = """Row: 0 _id=12, package_name=tv.twitch.android.app, title=Speedrun, Any% , part 2, episode_title=NULL, season_display_number=NULL, episode_display_number=NULL, poster_art_uri=https://img/p.jpg, thumbnail_uri=https://img/t.jpg, intent_uri=intent://stream/x#Intent;scheme=twitch;package=tv.twitch.android.app;end, watch_next_type=0, last_engagement_time_utc_millis=2000, last_playback_position_millis=600000, duration_millis=1200000, poster_art_aspect_ratio=0, browsable=1
Row: 1 _id=13, package_name=com.example.vod, title=Old show, episode_title=Pilot, season_display_number=1, episode_display_number=2, poster_art_uri=content://com.example.vod/art/1, thumbnail_uri=NULL, intent_uri=https://example.com/watch/1, watch_next_type=3, last_engagement_time_utc_millis=1000, last_playback_position_millis=NULL, duration_millis=NULL, poster_art_aspect_ratio=4, browsable=1
Row: 2 _id=14, package_name=com.example.vod, title=Hidden, episode_title=NULL, season_display_number=NULL, episode_display_number=NULL, poster_art_uri=NULL, thumbnail_uri=NULL, intent_uri=NULL, watch_next_type=0, last_engagement_time_utc_millis=3000, last_playback_position_millis=NULL, duration_millis=NULL, poster_art_aspect_ratio=0, browsable=0
"""
CHANNELS = """Row: 0 _id=1, package_name=tv.twitch.android.app, display_name=Recommended streams, type=TYPE_PREVIEW, browsable=1, app_link_intent_uri=NULL
Row: 1 _id=2, package_name=com.android.tv, display_name=HDMI 1, type=TYPE_OTHER, browsable=1, app_link_intent_uri=NULL
Row: 2 _id=3, package_name=com.example.vod, display_name=Empty, type=TYPE_PREVIEW, browsable=1, app_link_intent_uri=NULL
"""
PROGRAMS = """Row: 0 _id=7, channel_id=1, package_name=tv.twitch.android.app, title=Low weight, episode_title=NULL, season_display_number=NULL, episode_display_number=NULL, poster_art_uri=https://img/a.jpg, thumbnail_uri=NULL, intent_uri=twitch://stream/a, weight=1, poster_art_aspect_ratio=0, last_playback_position_millis=NULL, duration_millis=NULL, live=1, browsable=1
Row: 1 _id=8, channel_id=1, package_name=tv.twitch.android.app, title=High weight, episode_title=NULL, season_display_number=NULL, episode_display_number=NULL, poster_art_uri=https://img/b.jpg, thumbnail_uri=NULL, intent_uri=twitch://stream/b, weight=9, poster_art_aspect_ratio=0, last_playback_position_millis=NULL, duration_millis=NULL, live=1, browsable=1
"""


def _parsed(m):
    return (m.parse_rows(WATCH, m.WATCH_NEXT_COLS), m.parse_rows(CHANNELS, m.CHANNEL_COLS),
            m.parse_rows(PROGRAMS, m.PROGRAM_COLS))


def test_content_query_rows_keep_commas_inside_values():
    m = _load()
    watch, channels, programs = _parsed(m)
    assert len(watch) == 3 and watch[0]["title"] == "Speedrun, Any% , part 2"
    assert watch[1]["thumbnail_uri"] is None and watch[1]["season_display_number"] == "1"
    assert channels[1]["type"] == "TYPE_OTHER" and programs[1]["weight"] == "9"
    assert m.parse_rows("No result found.\n", m.CHANNEL_COLS) == []


def test_build_splits_watch_next_watchlist_and_app_rows():
    m = _load()
    watch, channels, programs = _parsed(m)
    art = {"content://com.example.vod/art/1": "/x/art.img"}
    data = m.build(watch, channels, programs, art, now=5)
    cont = data["watch_next"]
    assert [c["id"] for c in cont] == ["android:w12"]            # not browsable: left out
    assert cont[0]["progress"] == 0.5 and cont[0]["image"] == "https://img/t.jpg"
    assert data["watchlist"][0]["image"] == "/x/art.img"           # tall art copied out of Android
    assert data["watchlist"][0]["subtitle"] == "S1:E2 · Pilot" and not data["watchlist"][0]["wide"]
    assert [r["key"] for r in data["channels"]] == ["tv.twitch.android.app:Recommended streams"]
    assert [i["title"] for i in data["channels"][0]["items"]] == ["High weight", "Low weight"]
    assert data["intents"]["android:p8"] == ["tv.twitch.android.app", "twitch://stream/b"]
    assert "intents" not in m.public(data)


def test_entries_only_open_inside_the_app_that_published_them():
    m = _load()
    pkg = "tv.twitch.android.app"
    assert m.am_args(pkg, "twitch://stream/b") == [
        "am", "start", "-a", "android.intent.action.VIEW", "-p", pkg, "-d", "twitch://stream/b"]
    ok = "intent://x#Intent;scheme=twitch;package=tv.twitch.android.app;end"
    assert m.am_args(pkg, ok) == ["am", "start", ok]
    assert m.am_args(pkg, "intent:#Intent;action=android.intent.action.VIEW;end")[-3:-1] == ["-p", pkg]
    assert m.am_args(pkg, "intent:#Intent;component=com.android.settings/.Settings;end") is None
    assert m.am_args(pkg, "intent:#Intent;package=com.evil;end") is None
    assert m.am_args(pkg, "intent:#Intent;package=tv.twitch.android.app;SEL;package=com.evil;end") is None
    assert m.am_args(pkg, "android-app://com.evil/x") is None
    assert m.am_args(pkg, "android-app://tv.twitch.android.app/x") == ["am", "start", "android-app://tv.twitch.android.app/x"]
    assert m.am_args(pkg, "not a link") is None
    assert m.am_args("", "twitch://x") is None


def test_open_uses_only_intents_root_saved(tmp_path, monkeypatch):
    m = _load(monkeypatch, tmp_path)
    (tmp_path / "faction-recs").mkdir()
    (tmp_path / "faction-recs/1000.intents.json").write_text(
        json.dumps({"android:p8": ["tv.twitch.android.app", "twitch://stream/b"]}))
    ran = []
    monkeypatch.setattr(m, "session", lambda: {"state": "RUNNING"})
    monkeypatch.setattr(m, "android", lambda cmd, **k: ran.append(cmd) or "")
    assert m.open_entry("android:p8", 1000)
    assert ran[-1][-1] == "twitch://stream/b"
    assert not m.open_entry("android:p9", 1000)          # unknown id: nothing runs
    assert not m.open_entry("am start evil", 1000)
    assert len(ran) == 1


def test_nothing_is_read_while_android_is_paused(monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "android", lambda *a, **k: (_ for _ in ()).throw(AssertionError("attached")))
    assert "paused" in m.refresh({"state": "FROZEN", "user_id": "1000", "group_id": "1000"})
    assert "paused" in m.refresh({})


def test_request_open_writes_the_id_to_roots_fifo(tmp_path):
    recs = tmp_path / "faction-recs"
    recs.mkdir()
    fifo = recs / f"open-{os.getuid()}"
    os.mkfifo(fifo)
    got = []
    t = threading.Thread(target=lambda: got.append(fifo.read_text()))
    t.start()
    env = dict(os.environ, FACTION_WAYDROID_LIB=str(tmp_path), FACTION_WAYDROID_TOOLS=str(tmp_path / "none"))
    r = subprocess.run([str(TOOL), "open", "android:w12"], env=env, capture_output=True, text=True, timeout=20)
    t.join(5)
    assert r.returncode == 0, r.stderr
    assert got == ["android:w12\n"]
    bad = subprocess.run([str(TOOL), "open", "android:w12;rm"], env=env, capture_output=True, timeout=10)
    assert bad.returncode == 2


def test_request_open_gives_up_without_a_reader(tmp_path):
    m = _load()
    m.RECS = tmp_path
    assert m.request_open("android:w1", wait_s=0.3) == 1
