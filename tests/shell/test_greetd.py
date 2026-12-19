"""greetd IPC against a fake greetd on a unix socket."""
import json
import os
import socket
import struct
import threading

from conftest import spin


def fake_greetd(path, passkey="a b x y up down", log=None):
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)

    def read(c, n):
        b = b""
        while len(b) < n:
            chunk = c.recv(n - len(b))
            if not chunk:
                raise EOFError
            b += chunk
        return b

    def run():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            try:
                while True:
                    n = struct.unpack("=I", read(c, 4))[0]
                    req = json.loads(read(c, n))
                    if log is not None:
                        log.append(req)
                    t = req["type"]
                    if t == "create_session":
                        resp = {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password:"}
                    elif t == "post_auth_message_response":
                        resp = {"type": "success"} if req["response"] == passkey else {"type": "error", "error_type": "auth_error", "description": "bad"}
                    else:
                        resp = {"type": "success"}
                    data = json.dumps(resp).encode()
                    c.sendall(struct.pack("=I", len(data)) + data)
            except EOFError:
                c.close()
    threading.Thread(target=run, daemon=True).start()
    return srv


def test_greetd_login_with_passkey(qapp, tmp_path, monkeypatch):
    from faction_shell import greetd
    monkeypatch.setattr(greetd.Greeter, "_session_lib", lambda self: None)   # exercise our own client
    path = str(tmp_path / "greetd.sock")
    log = []
    srv = fake_greetd(path, log=log)
    g = greetd.Greeter(cmd=["faction-session"], sock_path=path)
    events = []
    g.secretRequested.connect(lambda p, s: events.append(("secret", p)))
    g.failed.connect(lambda m: events.append(("failed", m)))
    g.started.connect(lambda u: events.append(("started", u)))
    g.login("p1", True)
    assert spin(qapp, until=lambda: events)
    assert events[0][0] == "secret"
    g.answer("a b a b a b")
    assert spin(qapp, until=lambda: len(events) > 1)
    assert events[1] == ("failed", "Wrong passkey")
    g.login("p1", True)
    spin(qapp, until=lambda: len(events) > 2)
    g.answer("a b x y up down")
    assert spin(qapp, until=lambda: ("started", "p1") in events)
    assert {"type": "start_session", "cmd": ["faction-session"], "env": []} in log
    srv.close()


def test_greetd_no_pin(qapp, tmp_path, monkeypatch):
    from faction_shell import greetd
    monkeypatch.setattr(greetd.Greeter, "_session_lib", lambda self: None)
    path = str(tmp_path / "g.sock")
    srv = fake_greetd(path, passkey="")   # PAM still asks; empty answer is accepted
    g = greetd.Greeter(sock_path=path)
    ev = []
    g.secretRequested.connect(lambda p, s: g.answer(""))
    g.started.connect(ev.append)
    g.login("p2", False)
    assert spin(qapp, until=lambda: ev == ["p2"])
    srv.close()
