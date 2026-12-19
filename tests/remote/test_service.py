import base64
import ssl

from faction.remote.hub import Hub
from faction.remote.qr import qr_png_base64, qr_svg
from faction.remote.service import RemoteController
from faction.remote.tls import ensure_cert, server_context
from faction.remote.tokens import PairingStore


def test_pairing_info_rotates(tmp_path, backend):
    store = PairingStore(tmp_path / "c.json")
    ctl = RemoteController(Hub(backend), store, port=7380, host_ip=lambda: "192.168.1.20")
    a = ctl.pairing_info()
    assert a["url"] == f"https://192.168.1.20:7380/?t={a['token']}"
    assert base64.b64decode(a["qr_png_base64"]).startswith(b"\x89PNG")
    b = ctl.pairing_info()
    assert b["token"] != a["token"] and store.check_token(b["token"])
    assert ctl.pairing_info(rotate=False)["token"] == b["token"]
    v6 = RemoteController(Hub(backend), store, host_ip=lambda: "fe80::1").url()
    assert v6.startswith("https://[fe80::1]:7380/")


def test_clients_lists_paired_and_online(tmp_path, backend):
    store = PairingStore(tmp_path / "c.json")
    cid, _ = store.register("Pixel")
    ctl = RemoteController(Hub(backend), store)
    assert ctl.clients() == [{"id": cid, "name": "Pixel", "paired": ctl.clients()[0]["paired"],
                              "last_seen": ctl.clients()[0]["last_seen"], "online": False}]


def test_qr_helpers():
    assert qr_png_base64("https://x")
    assert "<svg" in qr_svg("https://x")


def test_cert_generated_once(tmp_path):
    cert, key = ensure_cert(tmp_path / "remote", hostname="faction")
    assert (key.stat().st_mode & 0o777) == 0o600
    first = cert.read_bytes()
    assert ensure_cert(tmp_path / "remote")[0].read_bytes() == first
    assert isinstance(server_context(cert, key), ssl.SSLContext)


def test_dbus_interface_builds(tmp_path, backend):  # dbus-fast, no bus needed
    from faction.remote.service import _dbus_interface
    ctl = RemoteController(Hub(backend), PairingStore(tmp_path / "c.json"))
    iface = _dbus_interface(ctl)
    assert iface.name == "org.faction.Remote"
