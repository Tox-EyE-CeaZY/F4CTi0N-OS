import json
import stat
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from faction.common import paths  # noqa: E402
from faction.livetv import core as lg, pluto  # noqa: E402

NOW = 1_766_257_200.0          # 2025-12-20T19:00:00Z, on a half hour


def ts(t):
    return pluto.iso(t)


class FakePluto:
    """Answers boot/channels/categories/timelines like Pluto's web API. Records calls."""
    def __init__(self, fail=False):
        self.calls, self.fail, self.boots = [], fail, 0

    def __call__(self, url, headers):
        u = urlparse(url)
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        self.calls.append((u.netloc + u.path, q, headers))
        if self.fail:
            raise pluto.PlutoError("can't reach Pluto TV: offline")
        if u.path == "/v4/start":
            self.boots += 1
            return 200, json.dumps({"sessionToken": f"jwt{self.boots}", "stitcherParams": "sid=abc&deviceType=web",
                                    "servers": {"stitcher": "https://stitch.example"}}).encode()
        if headers.get("authorization", "")[:7] != "Bearer ":
            return 401, b""
        if u.path.endswith("/channels"):
            return 200, json.dumps({"data": [
                {"id": "c2", "name": "Movies 2", "number": 52, "images": [{"type": "colorLogoPNG", "url": "https://img/c2.png"}]},
                {"id": "c1", "name": "News 1", "number": 11, "summary": " News ", "images": []},
                {"id": "", "name": "broken"},
            ]}).encode()
        if u.path.endswith("/categories"):
            return 200, json.dumps({"data": [{"name": "News", "channelIDs": ["c1"]},
                                             {"name": "Movies", "channelIDs": ["c2"]}]}).encode()
        if u.path.endswith("/timelines"):
            start = pluto.parse_time(q["start"])
            return 200, json.dumps({"data": [
                {"channelId": "c1", "timelines": [
                    {"start": ts(start + 1800), "stop": ts(start + 3600), "title": "Later News",
                     "episode": {"name": "Later News", "series": {"type": "tv"}}},
                    {"start": ts(start - 600), "stop": ts(start + 900), "title": "Morning News",
                     "episode": {"name": "Weather", "rating": "Not Rated", "description": "d",
                                 "poster16_9": {"path": "https://img/ep.jpg"}, "series": {"type": "tv"}}},
                ]},
                {"channelId": "c2", "timelines": [
                    {"start": ts(start), "stop": ts(start + 7200), "title": "Big Movie",
                     "episode": {"rating": "PG", "genre": "Action", "series": {"type": "film",
                                 "featuredImage": {"path": "https://images.pluto.tv/assets/images/default/x.jpg"}}}},
                    {"start": "garbage", "stop": ts(start), "title": "skip"},
                ]},
            ]}).encode()
        return 404, b""


@pytest.fixture(autouse=True)
def iso_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA", tmp_path / "data")
    monkeypatch.setattr(paths, "RUNTIME", tmp_path / "run")
    monkeypatch.setattr(lg, "_client", None)


def client(fake, clock=lambda: NOW):
    return pluto.PlutoClient("dev-1", transport=fake, clock=clock)


def test_boot_sends_web_params_and_caches_session():
    fake = FakePluto()
    c = client(fake)
    c.session()
    c.session()
    assert fake.boots == 1
    host, q, h = fake.calls[0]
    assert host == "boot.pluto.tv/v4/start"
    assert q["clientID"] == "dev-1" and q["appName"] == "web" and q["isClientDNT"] == "true"
    assert h["origin"] == "https://pluto.tv"


def test_session_reboots_after_ttl():
    fake, t = FakePluto(), [NOW]
    c = client(fake, clock=lambda: t[0])
    c.session()
    t[0] += pluto.SESSION_TTL_S + 1
    assert c.session()["sessionToken"] == "jwt2"


def test_channels_sorted_with_logo_and_category():
    chans = client(FakePluto()).channels()
    assert [c["id"] for c in chans] == ["c1", "c2"]
    assert chans[0]["category"] == "News" and chans[0]["summary"] == "News" and chans[0]["logo"] == ""
    assert chans[1]["logo"] == "https://img/c2.png" and chans[1]["category"] == "Movies"


def test_timelines_parse_and_sort():
    progs = client(FakePluto()).timelines(["c1", "c2"], NOW, 6)
    c1 = progs["c1"]
    assert [p["title"] for p in c1] == ["Morning News", "Later News"]
    assert c1[0]["episode"] == "Weather" and c1[0]["rating"] == "" and c1[0]["image"] == "https://img/ep.jpg"
    assert c1[1]["episode"] == ""                     # same as the title: not repeated
    movie, = progs["c2"]                              # the unparseable slot is dropped
    assert movie["kind"] == "movie" and movie["image"] == "" and movie["genre"] == "Action"


def test_timelines_batches_channel_ids():
    fake = FakePluto()
    client(fake).timelines([f"x{i}" for i in range(250)], NOW)
    batches = [q["channelIds"].count(",") + 1 for host, q, _ in fake.calls if host.endswith("/timelines")]
    assert batches == [100, 100, 50]


def test_stream_url_has_jwt_and_stitcher_params():
    url = client(FakePluto()).stream_url("c1")
    u = urlparse(url)
    q = parse_qs(u.query)
    assert u.netloc == "stitch.example" and u.path == "/v2/stitch/hls/channel/c1/master.m3u8"
    assert q["jwt"] == ["jwt1"] and q["sid"] == ["abc"] and q["masterJWTPassthrough"] == ["true"]
    assert len(url) < 4096                            # ffmpeg/mpv URL limit


def test_guide_caches_and_trims():
    fake = FakePluto()
    c = client(fake)
    g = lg.guide(c=c, now=NOW)
    assert g["categories"] == ["News", "Movies"]
    assert [p["title"] for p in g["channels"][0]["programs"]] == ["Morning News", "Later News"]
    n = len(fake.calls)
    later = lg.guide(c=c, now=NOW + 1000)              # cached; what ended is dropped
    assert len(fake.calls) == n
    assert [p["title"] for p in later["channels"][0]["programs"]] == ["Later News"]
    lg.guide(c=c, now=NOW + lg.FRESH_S + 1)            # stale: fetched again
    assert len(fake.calls) > n


def test_guide_offline_keeps_saved_copy():
    lg.guide(c=client(FakePluto()), now=NOW)
    g = lg.guide(c=client(FakePluto(fail=True)), now=NOW + lg.FRESH_S + 1)
    assert g["stale"] and "offline" in g["error"] and g["channels"]
    (paths.DATA / "livetv" / "guide.json").unlink()
    g = lg.guide(c=client(FakePluto(fail=True)), now=NOW)
    assert g["channels"] == [] and g["error"]


def test_home_row_waits_for_first_guide_open():
    fake = FakePluto()
    assert lg.home_rows(c=client(fake), now=NOW) == []
    assert fake.calls == []                           # no traffic until Pluto TV was opened once
    lg.guide(c=client(fake), now=NOW)
    lg.remember("c2")
    row, = lg.home_rows(c=client(fake), now=NOW + 60)
    assert [i["action"] for i in row["items"]] == [{"type": "livetv", "channel": "c2"},
                                                    {"type": "livetv", "channel": "c1"}]
    assert row["items"][0]["title"] == "Big Movie" and 0 < row["items"][0]["progress"] < 1


def test_player_argv_writes_private_playlist():
    c = client(FakePluto())
    lg.guide(c=c, now=NOW)
    argv = lg.player_argv("c2", ["c1", "c2"], c=c)
    assert argv[0] == "mpv" and "--playlist-start=1" in argv
    pl = Path(next(a for a in argv if a.startswith("--playlist="))[len("--playlist="):])
    text = pl.read_text()
    assert text.startswith("#EXTM3U") and "#EXTINF:-1,52 · Movies 2" in text and "jwt=jwt1" in text
    assert stat.S_IMODE(pl.stat().st_mode) == 0o600
    conf = Path(next(a for a in argv if a.startswith("--input-conf="))[len("--input-conf="):])
    assert all(f"{k} ignore" in conf.read_text() for k in ("VOLUME_UP", "VOLUME_DOWN", "MUTE"))
    assert "--osd-bar=no" in argv
    assert "UP playlist-prev" in conf.read_text() and "ESC quit" in conf.read_text()
    assert json.loads((paths.DATA / "livetv" / "recent.json").read_text())[0] == "c2"


def test_client_id_is_kept_per_profile():
    a = lg.client().client_id
    lg._client = None
    assert lg.client().client_id == a
