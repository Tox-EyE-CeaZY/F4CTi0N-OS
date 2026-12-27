"""Faction app updates: bundle build (image/scripts/app_bundle.py) and the device side
(image/files/usr/libexec/faction-app/faction-app). No systemd here: merging is stubbed."""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "image/files/usr/libexec/faction-app/faction-app"


def load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    ab = load(REPO / "image/scripts/app_bundle.py", "app_bundle")
    out = tmp_path_factory.mktemp("dist")
    return ab, ab.build(out, "owner/repo"), out


@pytest.fixture
def fa(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTION_APP_ROOT", str(tmp_path))
    mod = load(GUARD, "faction_app_under_test")
    mod.label = lambda root: None
    mounted = {}

    def set_link(seq):
        mounted["seq"] = seq
        mod.ACTIVE.parent.mkdir(parents=True, exist_ok=True)
        if seq is None:
            mod.ACTIVE.unlink(missing_ok=True)
        else:
            mod.ACTIVE.write_text(f"{seq}\n")
    mod.set_link = set_link
    mod.notify = lambda *a: None
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    mod.mounted = mounted
    return mod


def image(fa, seq, fp):
    install_pub(fa)
    fa.IMAGE_JSON.parent.mkdir(parents=True, exist_ok=True)
    fa.IMAGE_JSON.write_text(json.dumps({"seq": seq, "fingerprint": fp, "source": "owner/repo"}))


KEY = None


def signing_key():
    global KEY
    if KEY is None:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        KEY = Ed25519PrivateKey.generate()
    return KEY


def install_pub(fa, key=None):
    from cryptography.hazmat.primitives import serialization as s
    pub = (key or signing_key()).public_key().public_bytes(
        s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo)
    fa.SIGNING_PUB.parent.mkdir(parents=True, exist_ok=True)
    fa.SIGNING_PUB.write_bytes(pub)


def serve(fa, monkeypatch, out: Path, manifest: dict, key=None, sig: bytes | None = None):
    import base64
    raw = json.dumps(manifest).encode()
    signature = sig if sig is not None else base64.b64encode((key or signing_key()).sign(raw))

    def fetch(url, dest=None, limit=0):
        if url.endswith("manifest.json"):
            return raw
        if url.endswith("manifest.json.sig"):
            return signature
        data = (out / url.rsplit("/", 1)[1]).read_bytes()
        dest.write_bytes(data)
        return hashlib.sha256(data).hexdigest().encode()
    monkeypatch.setattr(fa, "fetch", fetch)


# ---------------------------------------------------------------- build side

def test_bundle_carries_only_app_paths(built):
    ab, m, out = built
    with tarfile.open(out / m["file"]) as tf:
        names = tf.getnames()
        modes = {ti.name: ti.mode for ti in tf}
    assert names and all(ab.is_app(n) for n in names)
    assert "usr/lib/faction/python/faction/updater/core.py" in names
    assert "usr/share/faction/shell/faction_shell/backend.py" in names
    assert "usr/bin/faction-shell" in names and modes["usr/bin/faction-shell"] == 0o755
    assert not any(n.startswith(("usr/lib/systemd", "etc/", "usr/libexec/faction-app"))
                   for n in names)
    assert not any("__pycache__" in n for n in names)
    assert m["sha256"] == hashlib.sha256((out / m["file"]).read_bytes()).hexdigest()


def test_fingerprint_follows_base_files_only(tmp_path):
    ab = load(REPO / "image/scripts/app_bundle.py", "app_bundle2")
    root = tmp_path / "root"
    root.mkdir()
    ab.stage(root)
    fp = ab.fingerprint(root)
    (root / "usr/lib/faction/python/faction/updater/core.py").write_text("# app change\n")
    (root / "usr/share/faction/shell/new.qml").write_text("Item {}\n")
    assert ab.fingerprint(root) == fp
    (root / "usr/lib/systemd/system/faction-inputd.service").write_text("[Service]\n")
    assert ab.fingerprint(root) != fp


def test_guard_is_base_not_app():
    ab = load(REPO / "image/scripts/app_bundle.py", "app_bundle3")
    assert not ab.is_app("usr/libexec/faction-app/faction-app")
    assert not ab.is_app("usr/lib/faction-app/image.json")
    assert not ab.is_app("usr/share/faction/changelog.json")


# ---------------------------------------------------------------- device side: install

def test_install_and_apply_on_matching_image(fa, built, monkeypatch):
    _, m, out = built
    image(fa, m["seq"] - 1, m["fingerprint"])
    serve(fa, monkeypatch, out, m)
    switched = []
    monkeypatch.setattr(fa, "switch_to", lambda seq, why: switched.append(seq) or True)
    monkeypatch.setattr(fa, "tv_shell_user", lambda: "tv")
    monkeypatch.setattr(fa, "shell_can_reload", lambda u: True)
    monkeypatch.setattr(fa, "flatpak_busy", lambda: False)
    res = fa.check("now")
    assert res == {"result": "applied", "seq": m["seq"]}
    assert switched == [m["seq"]]
    b = fa.BUNDLES / str(m["seq"])
    rel = (b / "usr/lib/extension-release.d/extension-release.faction-app").read_text()
    assert "ID=_any" in rel
    assert list((b / "usr/lib/faction/python/faction/updater").glob("__pycache__/*.pyc"))
    st = fa.load_state()
    assert st["good"] == m["seq"] and st["trying"] is None
    # Second check: nothing new.
    assert fa.check("now")["result"] == "up-to-date"


def test_busy_shell_defers_to_next_boot(fa, built, monkeypatch):
    _, m, out = built
    image(fa, m["seq"] - 1, m["fingerprint"])
    serve(fa, monkeypatch, out, m)
    monkeypatch.setattr(fa, "switch_to", lambda *a: pytest.fail("must not switch"))
    monkeypatch.setattr(fa, "tv_shell_user", lambda: "tv")
    monkeypatch.setattr(fa, "shell_can_reload", lambda u: False)
    monkeypatch.setattr(fa, "flatpak_busy", lambda: False)
    assert fa.check("now")["result"] == "next-boot"
    assert fa.load_state()["next"] == m["seq"]


def test_other_image_or_newer_image_refuses(fa, built, monkeypatch):
    _, m, out = built
    serve(fa, monkeypatch, out, m)
    image(fa, m["seq"] - 1, "someotherimage")
    assert fa.check("never")["result"] == "needs-os"
    image(fa, m["seq"], m["fingerprint"])
    assert fa.check("never")["result"] == "up-to-date"
    image(fa, m["seq"] - 1, "dev")
    assert fa.check("never")["result"] == "unsupported"
    assert not fa.BUNDLES.exists() or not any(fa.BUNDLES.iterdir())


def test_bad_checksum_installs_nothing(fa, built, monkeypatch):
    _, m, out = built
    image(fa, m["seq"] - 1, m["fingerprint"])
    serve(fa, monkeypatch, out, dict(m, sha256="0" * 64))
    res = fa.check("never")
    assert res["result"] == "error" and "checksum" in res["message"]
    assert not (fa.BUNDLES / str(m["seq"])).exists()


def _tar(tmp_path, members):
    p = tmp_path / "evil.tar.gz"
    with tarfile.open(p, "w:gz") as tf:
        for name, kind in members:
            ti = tarfile.TarInfo(name)
            if kind == "sym":
                ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/shadow"
                tf.addfile(ti)
            else:
                ti.size = 2
                tf.addfile(ti, io.BytesIO(b"x\n"))
    return p


@pytest.mark.parametrize("name,kind", [
    ("usr/lib/systemd/system/evil.service", "file"),
    ("etc/sudoers", "file"),
    ("../../etc/x", "file"),
    ("/usr/bin/faction-x", "file"),
    ("usr/bin/faction-x", "sym"),
    ("usr/libexec/faction-app/faction-app", "file"),
    ("usr/share/faction/changelog.json", "file"),
    ("usr/bin/bash", "file"),
])
def test_archive_paths_are_checked(fa, tmp_path, name, kind):
    p = _tar(tmp_path, [("usr/bin/faction-ok", "file"), (name, kind)])
    dest = tmp_path / "x"
    dest.mkdir()
    with pytest.raises(ValueError):
        fa.extract(p, dest)


def test_python_that_doesnt_compile_is_refused(fa, tmp_path, monkeypatch):
    src = tmp_path / "src"
    f = src / "usr/lib/faction/python/faction/broken.py"
    f.parent.mkdir(parents=True)
    f.write_text("def oops(:\n")
    tar = tmp_path / "faction-app-9.tar.gz"
    with tarfile.open(tar, "w:gz") as tf:
        tf.add(f, arcname="usr/lib/faction/python/faction/broken.py")
    data = tar.read_bytes()
    m = {"format": 1, "seq": 9, "file": tar.name, "url": "https://x/" + tar.name,
         "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "fingerprint": "f"}
    image(fa, 1, "f")
    serve(fa, monkeypatch, tmp_path, m)
    res = fa.check("never")
    assert res["result"] == "error" and "compile" in res["message"]
    assert not (fa.BUNDLES / "9").exists()


# ---------------------------------------------------------------- device side: boot + rollback

def fake_bundle(fa, seq, fp="f"):
    (fa.BUNDLES / str(seq) / "usr").mkdir(parents=True, exist_ok=True)
    fa.write_json(fa.META / f"{seq}.json", {"seq": seq, "fingerprint": fp})


def test_unconfirmed_bundle_is_dropped_at_boot(fa):
    image(fa, 1, "f")
    for s in (5, 6):
        fake_bundle(fa, s)
    fa.save_state({"good": 5, "trying": 6, "next": None, "bad": []})
    fa.cmd_select()
    st = fa.load_state()
    assert fa.mounted["seq"] == 5 and st["good"] == 5 and st["trying"] is None and 6 in st["bad"]


def test_next_bundle_becomes_trying_at_boot(fa):
    image(fa, 1, "f")
    fake_bundle(fa, 7)
    fa.save_state({"good": None, "trying": None, "next": 7, "bad": []})
    fa.cmd_select()
    assert fa.mounted["seq"] == 7 and fa.load_state()["trying"] == 7


def test_newer_image_wins_over_older_bundle(fa):
    fake_bundle(fa, 5)
    fa.save_state({"good": 5, "trying": None, "next": None, "bad": []})
    image(fa, 8, "f")                   # OS updated past the bundle
    fa.cmd_select()
    assert fa.mounted["seq"] is None
    assert not (fa.BUNDLES / "5").exists()   # cleaned up
    fake_bundle(fa, 9, fp="old")
    fa.save_state({"good": 9, "trying": None, "next": None, "bad": []})
    fa.cmd_select()                     # bundle for a different image
    assert fa.mounted["seq"] is None


def test_select_never_breaks_boot(fa, monkeypatch):
    fa.save_state({"good": 5})
    monkeypatch.setattr(fa, "choose", lambda st, img: 1 / 0)
    assert fa.cmd_select() == 0


def test_failed_live_update_rolls_back(fa, monkeypatch):
    image(fa, 1, "f")
    for s in (5, 6):
        fake_bundle(fa, s)
    fa.save_state({"good": 5, "trying": None, "next": None, "bad": []})
    switched = []
    monkeypatch.setattr(fa, "switch_to", lambda seq, why: switched.append(seq) or seq != 6)
    monkeypatch.setattr(fa, "tv_shell_user", lambda: "tv")
    monkeypatch.setattr(fa, "shell_can_reload", lambda u: True)
    monkeypatch.setattr(fa, "flatpak_busy", lambda: False)
    assert fa.apply_bundle(6, wait_idle=False) == "failed"
    st = fa.load_state()
    assert switched == [6, 5] and st["good"] == 5 and 6 in st["bad"] and st["trying"] is None


def test_bt_units_restart_only_for_their_own_code(fa):
    fake_bundle(fa, 5)
    f = fa.BUNDLES / "5/usr/lib/faction/python/faction/pairing/manager.py"
    f.parent.mkdir(parents=True)
    f.write_text("new\n")
    cur = fa.ROOT / "usr/lib/faction/python/faction/pairing/manager.py"
    cur.parent.mkdir(parents=True)
    cur.write_text("old\n")
    assert fa.changed_bt_units(5) == {"faction-paird.service"}
    cur.write_text("new\n")
    assert fa.changed_bt_units(5) == set()


def test_guard_runs_standalone():
    r = subprocess.run([sys.executable, "-I", str(GUARD), "help"], capture_output=True, text=True)
    assert r.returncode == 2 and "faction-app" in r.stdout


@pytest.mark.parametrize("case", ["wrong key", "garbage", "tampered", "no key in image"])
def test_unsigned_or_forged_updates_are_refused(fa, built, monkeypatch, case):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    _, m, out = built
    image(fa, m["seq"] - 1, m["fingerprint"])
    if case == "wrong key":
        serve(fa, monkeypatch, out, m, key=Ed25519PrivateKey.generate())
    elif case == "garbage":
        serve(fa, monkeypatch, out, m, sig=b"not base64!!")
    elif case == "tampered":
        import base64
        good = base64.b64encode(signing_key().sign(json.dumps(m).encode()))
        serve(fa, monkeypatch, out, dict(m, url="https://evil.example/x.tar.gz"), sig=good)
    else:
        serve(fa, monkeypatch, out, m)
        fa.SIGNING_PUB.unlink()
    res = fa.check("never")
    assert res["result"] == "error" and "not trusted" in res["message"]
    assert not fa.BUNDLES.exists() or not any(fa.BUNDLES.iterdir())


def test_cli_signs_what_the_device_accepts(fa, built, tmp_path, monkeypatch):
    from cryptography.hazmat.primitives import serialization as s
    ab, m, out = built
    pem = signing_key().private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption())
    sig = ab.sign(out / "manifest.json", pem)
    install_pub(fa)
    assert fa.verify_signature((out / "manifest.json").read_bytes(), sig.read_bytes()) == ""


def test_image_ships_the_signing_key():
    pub = REPO / "image/files/usr/lib/faction-app/signing.pub"
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    assert isinstance(load_pem_public_key(pub.read_bytes()), Ed25519PublicKey)
    assert "PRIVATE" not in pub.read_text()


def test_playing_media_blocks_restart(fa, monkeypatch):
    monkeypatch.setattr(fa, "shell_call", lambda u, m: "[true]")
    monkeypatch.setattr(fa, "media_playing", lambda u: True)
    assert not fa.shell_can_reload("tv")
    monkeypatch.setattr(fa, "media_playing", lambda u: False)
    assert fa.shell_can_reload("tv")
    monkeypatch.setattr(fa, "shell_call", lambda u, m: "[false]")
    assert not fa.shell_can_reload("tv")


def test_classify_app_vs_os(tmp_path):
    ab = load(REPO / "image/scripts/app_bundle.py", "app_bundle4")
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    res = ab.classify(head)
    # Whatever this checkout changes vs HEAD; at least the call works and reports a known value.
    assert res["ships_as"] in ("app", "os") and isinstance(res["base_changes"], list)
    assert "app" in ab.summary_md({"ships_as": "app", "base_changes": []}).lower()
    md = ab.summary_md({"ships_as": "os", "base_changes": ["usr/lib/systemd/system/x.service"]})
    assert "full OS update" in md and "x.service" in md


def test_waiting_update_is_applied_not_called_up_to_date(fa, built, monkeypatch):
    """On the MacBook: bundle 239 staged as "next", check said up-to-date and applied nothing."""
    _, m, out = built
    image(fa, m["seq"] - 1, m["fingerprint"])
    serve(fa, monkeypatch, out, m)
    monkeypatch.setattr(fa, "tv_shell_user", lambda: "tv")
    monkeypatch.setattr(fa, "flatpak_busy", lambda: False)
    monkeypatch.setattr(fa, "shell_can_reload", lambda u: False)        # busy: saved as next
    monkeypatch.setattr(fa, "switch_to", lambda *a: pytest.fail("busy"))
    assert fa.check("now")["result"] == "next-boot"
    assert fa.load_state()["next"] == m["seq"]
    assert fa.check("never") == {"result": "next-boot", "seq": m["seq"]}
    switched = []
    monkeypatch.setattr(fa, "shell_can_reload", lambda u: True)         # idle now
    monkeypatch.setattr(fa, "switch_to", lambda seq, why: switched.append(seq) or True)
    assert fa.check("now") == {"result": "applied", "seq": m["seq"]}
    assert switched == [m["seq"]]
    st = fa.load_state()
    assert st["good"] == m["seq"] and st["next"] is None
    assert fa.check("now")["result"] == "up-to-date"


def test_waiting_update_applies_even_when_newest_needs_os(fa, built, monkeypatch):
    _, m, out = built
    image(fa, m["seq"] - 1, m["fingerprint"])
    serve(fa, monkeypatch, out, m)
    fa.check("never")                                   # installs, waits as next
    newer = dict(m, seq=m["seq"] + 5, fingerprint="newer-os")
    serve(fa, monkeypatch, out, newer)
    monkeypatch.setattr(fa, "tv_shell_user", lambda: None)
    monkeypatch.setattr(fa, "flatpak_busy", lambda: False)
    monkeypatch.setattr(fa, "switch_to", lambda seq, why: True)
    assert fa.check("now") == {"result": "applied", "seq": m["seq"]}


def test_user_bus_avoids_machine_option(fa, monkeypatch):
    # From a root service busctl --machine=user@.host fails, so updates always looked busy.
    import pwd
    import types
    seen = {}
    monkeypatch.setattr(pwd, "getpwnam", lambda u: types.SimpleNamespace(pw_uid=1000, pw_gid=1000))
    monkeypatch.setattr(fa.os, "getuid", lambda: 0)

    def run(cmd, **kw):
        seen.update(cmd=cmd, env=kw.get("env"))
        return subprocess.CompletedProcess(cmd, 0, '{"type":"b","data":[true]}', "")
    monkeypatch.setattr(fa.subprocess, "run", run)
    assert fa.shell_call("p1", "CanReload") == "[true]"
    assert seen["cmd"][:5] == ["setpriv", "--reuid=1000", "--regid=1000", "--init-groups", "busctl"]
    assert not any("--machine" in a for a in seen["cmd"])
    assert seen["env"]["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/run/user/1000/bus"
