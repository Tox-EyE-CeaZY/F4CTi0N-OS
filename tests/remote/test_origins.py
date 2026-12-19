import json

from faction.remote.server import default_origin_check, installed_web_origins


def test_origin_rules(tmp_path):
    assert default_origin_check("chrome-extension://abc")
    assert default_origin_check("http://127.0.0.1:8080")
    assert default_origin_check("http://localhost")
    assert not default_origin_check("https://localhost.evil.com")
    assert not default_origin_check("null")
    db = tmp_path / "apps.json"
    db.write_text(json.dumps({"a": {"type": "web", "entry": "https://www.youtube.com/tv"},
                              "b": {"type": "native", "entry": "bin/x"}}))
    assert installed_web_origins(db) == {"https://www.youtube.com"}
    assert installed_web_origins(tmp_path / "missing.json") == set()
