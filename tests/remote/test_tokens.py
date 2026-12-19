import json
import stat

from faction.remote.tokens import PairingStore


class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


def test_token_rotation_and_expiry(tmp_path):
    clk = Clock()
    s = PairingStore(tmp_path / "c.json", ttl=60, clock=clk)
    t1 = s.token
    assert s.check_token(t1)
    assert not s.check_token("nope") and not s.check_token(None) and not s.check_token("")
    t2 = s.rotate()
    assert t2 != t1 and not s.check_token(t1) and s.check_token(t2)
    clk.t += 61
    assert not s.check_token(t2)


def test_register_key_persist_forget(tmp_path):
    p = tmp_path / "c.json"
    s = PairingStore(p)
    cid, key = s.register("My\x00 Phone")
    rec = s.check_key(key)
    assert rec["id"] == cid and rec["name"] == "My Phone"
    assert s.check_key("wrong") is None and s.check_key(None) is None
    assert key not in p.read_text()  # only the hash is stored
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert "key_sha256" not in s.list()[0]
    s2 = PairingStore(p)
    assert s2.check_key(key)["id"] == cid
    assert s2.forget(cid) and not s2.forget(cid)
    assert PairingStore(p).check_key(key) is None


def test_corrupt_file_is_ignored(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{not json")
    assert PairingStore(p).list() == []
    p.write_text(json.dumps({"clients": [{"bad": 1}]}))
    assert PairingStore(p).list() == []
