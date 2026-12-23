import json
import socket
import struct
import threading

import pytest

from faction.session import pin
from faction.session.accounts import Store
from faction.session.greetd import Greetd, GreetdError
from faction.session.network import parse_wifi_list, split_terse, wifi_qr_payload


def test_pin_formats_and_check(tmp_path):
    assert pin.normalize("A b UP down 1 2") == ["a", "b", "up", "down", "1", "2"]
    assert pin.normalize("123456") == list("123456")
    with pytest.raises(ValueError):
        pin.normalize("a b c d e f")
    pin.set_pin("p1", "a b x y lb rb", root=tmp_path)
    assert pin.has_pin("p1", tmp_path)
    assert pin.check("p1", "A,B,X,Y,LB,RB", root=tmp_path)
    assert not pin.check("p1", "a a a a a a", root=tmp_path)
    assert pin.check("nobody", "anything", root=tmp_path)   # no passkey set


def test_pin_cooldown(tmp_path):
    pin.set_pin("p1", "111111", root=tmp_path)
    for _ in range(5):
        assert not pin.check("p1", "222222", root=tmp_path, now=1000)
    assert not pin.check("p1", "111111", root=tmp_path, now=1010)   # locked
    assert pin.check("p1", "111111", root=tmp_path, now=1040)       # cooldown over


def test_store_profiles_and_links(tmp_path):
    s = Store(root=tmp_path, dry_run=True)
    u1 = s.create({"name": "Maven"})
    assert s.auto_signin_user() == u1
    u2 = s.create({"name": "Sam", "pin": "a b a b a b"})
    assert u1 != u2 and s.auto_signin_user() is None
    s.link(u1, "bt:aa", True)
    s.link(u2, "bt:aa", True)       # moves to u2
    assert s.profile_for_device("bt:aa") == u2
    assert s.get(u2)["has_pin"] and not s.get(u1)["has_pin"]
    with pytest.raises(ValueError):
        s.create({"name": ""})


def test_nmcli_parsing():
    assert split_terse(r"*:My\:Net:80:WPA2") == ["*", "My:Net", "80", "WPA2"]
    nets = parse_wifi_list(" :Home:40:WPA2\n:Home:70:WPA2\n*:Cafe:30:--\n: :0:\n", {"Home"})
    assert [n["ssid"] for n in nets][:2] == ["Cafe", "Home"]
    home = next(n for n in nets if n["ssid"] == "Home")
    assert home["signal"] == 70 and home["known"] and home["secure"]
    assert wifi_qr_payload("a;b", "p:w") == r"WIFI:T:WPA;S:a\;b;P:p\:w;;"


def _fake_greetd(path, script):
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(path)); srv.listen(1)
    seen = []
    def serve():
        c, _ = srv.accept()
        for reply in script:
            n = struct.unpack("=I", c.recv(4))[0]
            seen.append(json.loads(c.recv(n)))
            data = json.dumps(reply).encode()
            c.sendall(struct.pack("=I", len(data)) + data)
        c.close()
    t = threading.Thread(target=serve, daemon=True); t.start()
    return seen, t


def test_greetd_login_with_passkey(tmp_path):
    sock = tmp_path / "g.sock"
    seen, t = _fake_greetd(sock, [
        {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password:"},
        {"type": "success"}, {"type": "success"}])
    Greetd(str(sock)).login("p1", ["/usr/bin/faction-session"], secret="111111")
    t.join(2)
    assert [m["type"] for m in seen] == ["create_session", "post_auth_message_response", "start_session"]
    assert seen[1]["response"] == "111111"


def test_greetd_needs_passkey(tmp_path):
    sock = tmp_path / "g.sock"
    _fake_greetd(sock, [{"type": "auth_message", "auth_message_type": "secret", "auth_message": "x"},
                        {"type": "success"}])
    with pytest.raises(GreetdError):
        Greetd(str(sock)).login("p1", ["x"])


def test_parse_device_details():
    from faction.session.network import parse_device_details
    d = parse_device_details("GENERAL.HWADDR:AA\\:BB\\:CC\\:DD\\:EE\\:FF\nIP4.ADDRESS[1]:192.168.1.5/24\n"
                             "IP4.GATEWAY:192.168.1.1\nIP4.DNS[1]:1.1.1.1\nIP4.DNS[2]:8.8.8.8\n")
    assert d == {"dns": ["1.1.1.1", "8.8.8.8"], "ip": "192.168.1.5", "gateway": "192.168.1.1", "mac": "AA:BB:CC:DD:EE:FF"}
