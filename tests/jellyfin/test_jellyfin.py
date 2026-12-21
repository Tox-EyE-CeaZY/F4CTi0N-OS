import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from faction.common import paths  # noqa: E402
from faction.jellyfin import client as jc, discovery, player, rows, session, store  # noqa: E402
import faction.jellyfin as jf  # noqa: E402


class FakeServer:
    """Routes (method, path) -> (status, json). Records requests."""
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, method, url, headers, body):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(url)
        self.calls.append((method, u.path, {k: v[0] for k, v in parse_qs(u.query).items()},
                           headers, json.loads(body) if body else None))
        r = self.routes.get((method, u.path))
        if r is None:
            return 404, b"not found"
        status, payload = r(self.calls[-1]) if callable(r) else r
        return status, json.dumps(payload).encode() if payload is not None else b""


@pytest.fixture(autouse=True)
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "JELLYFIN", tmp_path / "jellyfin.json")
    monkeypatch.setattr(paths, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(paths, "SYSTEM_CONFIG", tmp_path / "etc")
    monkeypatch.setattr(paths, "RUNTIME", tmp_path / "run")


AUTH = {"AccessToken": "tok", "User": {"Id": "u1", "Name": "maven"}, "ServerId": "s1"}
INFO = {"Id": "s1", "ServerName": "Home"}
EP = {"Id": "e1", "Type": "Episode", "Name": "Pilot", "SeriesName": "Show", "SeriesId": "ser",
      "ParentIndexNumber": 1, "IndexNumber": 2, "RunTimeTicks": 100 * jc.TICKS_PER_SECOND,
      "UserData": {"PlaybackPositionTicks": 25 * jc.TICKS_PER_SECOND},
      "ImageTags": {"Primary": "p1"}, "ParentBackdropItemId": "ser", "ParentBackdropImageTags": ["b1"]}
MOVIE = {"Id": "m1", "Type": "Movie", "Name": "Film", "ProductionYear": 2020, "ImageTags": {"Primary": "mp"},
         "BackdropImageTags": ["mb"]}


def test_normalize_address():
    assert jc.normalize_address("192.168.1.5") == "http://192.168.1.5:8096"
    assert jc.normalize_address("https://jf.example.com/") == "https://jf.example.com"
    assert jc.normalize_address("http://h:9000") == "http://h:9000"


def test_login_sets_token_and_header():
    srv = FakeServer({("POST", "/Users/AuthenticateByName"): (200, AUTH)})
    c = jc.JellyfinClient("h", "dev", transport=srv)
    c.login("maven", "pw")
    assert (c.token, c.user_id) == ("tok", "u1")
    assert srv.calls[0][4] == {"Username": "maven", "Pw": "pw"}
    assert 'Token="tok"' in c.auth_header() and 'DeviceId="dev"' in c.auth_header()


def test_auth_error():
    srv = FakeServer({("POST", "/Users/AuthenticateByName"): (401, None)})
    with pytest.raises(jc.AuthError):
        jc.JellyfinClient("h", "d", transport=srv).login("a", "b")


def test_resume_falls_back_to_legacy_route():
    srv = FakeServer({("GET", "/Users/u1/Items/Resume"): (200, {"Items": [EP]})})
    c = jc.JellyfinClient("h", "d", token="t", user_id="u1", transport=srv)
    assert c.resume()[0]["Id"] == "e1"
    assert [x[1] for x in srv.calls] == ["/UserItems/Resume", "/Users/u1/Items/Resume"]


def test_quick_connect_flow():
    polls = iter([False, True])
    srv = FakeServer({
        ("POST", "/QuickConnect/Initiate"): (200, {"Code": "123456", "Secret": "sec"}),
        ("GET", "/QuickConnect/Connect"): lambda call: (200, {"Authenticated": next(polls)}),
        ("POST", "/Users/AuthenticateWithQuickConnect"): (200, AUTH),
    })
    codes = []
    c = jc.JellyfinClient("h", "d", transport=srv)
    c.quick_connect(codes.append, sleep=lambda s: None)
    assert codes == ["123456"] and c.token == "tok"


def test_image_urls_fall_back_to_parent():
    c = jc.JellyfinClient("http://h:8096", "d", token="t", user_id="u")
    assert c.image_url(EP, "Backdrop").startswith("http://h:8096/Items/ser/Images/Backdrop?tag=b1")
    assert c.image_url(EP, "Primary").startswith("http://h:8096/Items/e1/Images/Primary?tag=p1")
    assert c.image_url({"Id": "x"}, "Primary") is None


def test_home_rows_shape_and_dedup():
    srv = FakeServer({
        ("GET", "/UserItems/Resume"): (200, {"Items": [EP]}),
        ("GET", "/Shows/NextUp"): (200, {"Items": [EP, dict(EP, Id="e2", Name="Two")]}),
        ("GET", "/UserViews"): (200, {"Items": [{"Id": "v1", "Name": "Movies", "CollectionType": "movies"},
                                                 {"Id": "v2", "Name": "Lists", "CollectionType": "playlists"}]}),
        ("GET", "/Items/Latest"): (200, [MOVIE]),
    })
    c = jc.JellyfinClient("h", "d", token="t", user_id="u1", transport=srv)
    r = rows.home_rows(c, "s1")
    assert [x["title"] for x in r] == ["Continue Watching", "Next Up", "Latest in Movies"]
    cw = r[0]["items"][0]
    assert cw["subtitle"] == "Show · S1:E2"
    assert cw["progress"] == pytest.approx(0.25)
    assert cw["action"] == {"type": "jellyfin", "item_id": "e1", "server": "s1", "browse": False}
    assert [i["action"]["item_id"] for i in r[1]["items"]] == ["e2"]
    assert r[2]["style"] == "poster" and r[2]["items"][0]["banner"]


def test_home_rows_survive_errors():
    srv = FakeServer({("GET", "/Shows/NextUp"): (500, None), ("GET", "/UserViews"): (200, {"Items": []}),
                      ("GET", "/UserItems/Resume"): (200, {"Items": [MOVIE]})})
    c = jc.JellyfinClient("h", "d", token="t", user_id="u1", transport=srv)
    assert [x["id"] for x in rows.home_rows(c, "s1")] == ["jellyfin.resume"]


def test_sign_in_persists_and_top_level_api(monkeypatch):
    srv = FakeServer({("GET", "/System/Info/Public"): (200, INFO),
                      ("POST", "/Users/AuthenticateByName"): (200, AUTH),
                      ("GET", "/UserItems/Resume"): (200, {"Items": [MOVIE]}),
                      ("GET", "/Shows/NextUp"): (200, {"Items": []}),
                      ("GET", "/UserViews"): (200, {"Items": []}),
                      ("POST", "/Sessions/Logout"): (204, None)})
    assert jf.home_rows() == []
    session.sign_in("10.0.0.2", "maven", "pw", transport=srv)
    assert oct(paths.JELLYFIN.stat().st_mode)[-3:] == "600"
    assert jf.signed_in() == {"id": "s1", "name": "Home", "address": "http://10.0.0.2:8096",
                              "user_id": "u1", "user_name": "maven"}
    orig = session.client_for
    monkeypatch.setattr(session, "client_for", lambda server=None: orig(server, transport=srv))
    assert jf.home_rows()[0]["items"][0]["title"] == "Film"
    srv.routes[("GET", "/Items")] = (200, {"Items": [EP]})
    assert jf.search("Pilot")[0]["action"]["item_id"] == "e1"
    assert srv.calls[-1][2]["searchTerm"] == "Pilot"
    jf.sign_out()
    assert jf.search("Pilot") == []
    assert jf.signed_in() is None and store.load()["device_id"]


def test_mpv_command_resume_and_subs():
    c = jc.JellyfinClient("http://h:8096", "dev", token="tok", user_id="u")
    item = dict(EP, MediaSources=[{"MediaStreams": [{"Type": "Subtitle", "IsExternal": True,
                                                       "DeliveryUrl": "/Videos/e1/sub.srt"}]}])
    cmd = player.mpv_command(c, item, "/tmp/s", start_s=25, tier="lite")
    assert cmd[0] == "mpv" and "--start=25" in cmd and "--profile=fast" in cmd
    assert "--sub-file=http://h:8096/Videos/e1/sub.srt" in cmd
    assert cmd[-1].startswith("http://h:8096/Videos/e1/stream?static=true&api_key=tok")
    assert "--force-media-title=Show — Pilot" in cmd


def test_discovery_parse_and_dedupe():
    reply = json.dumps({"Address": "http://10.0.0.2:8096/", "Id": "s1", "Name": "Home"}).encode()

    class FakeSock:
        sent = []
        q = [reply, reply, b"garbage"]
        def sendto(self, d, a): self.sent.append((d, a))
        def settimeout(self, t): pass
        def recvfrom(self, n):
            if self.q:
                return self.q.pop(0), ("10.0.0.2", 7359)
            raise OSError
    s = FakeSock()
    assert discovery.discover(0.5, sock=s) == [{"id": "s1", "name": "Home", "address": "http://10.0.0.2:8096",
                                                "endpoint": None}]
    assert s.sent[0] == (b"Who is JellyfinServer?", ("255.255.255.255", 7359))
