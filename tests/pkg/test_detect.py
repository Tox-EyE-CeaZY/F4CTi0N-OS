import json
import zipfile

import pytest

from faction.pkg import detect

from pkghelpers import WEB, make_pkg


def test_kind_of():
    assert detect.kind_of("a.FACTION") == "faction"
    assert detect.kind_of("a.flatpakref") == "flatpakref"
    assert detect.kind_of("a.txt") is None


def test_zip_with_app_folder(tmp_path):
    z = make_pkg(tmp_path / "bundle.zip", WEB, {"index.html": "<h1>"}, prefix="Tube-1.0/")
    res = detect.inspect_file(z)
    assert res["installable"] and res["manifest"]["id"] == WEB["id"]
    assert res["candidates"][0]["member"] == "Tube-1.0/"


def test_zip_with_nested_package_and_apk(tmp_path):
    inner = make_pkg(tmp_path / "inner.faction", WEB, {"index.html": "x"})
    z = tmp_path / "stuff.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(inner, "dist/tube.faction")
        zf.writestr("android/app.apk", b"PK")
        zf.writestr("readme.txt", "hi")
    kinds = [c["kind"] for c in detect.inspect_file(z)["candidates"]]
    assert kinds == ["faction", "apk"]


def test_zip_too_deep_is_ignored(tmp_path):
    z = make_pkg(tmp_path / "deep.zip", WEB, {"index.html": "x"}, prefix="a/b/c/d/")
    assert not detect.inspect_file(z)["installable"]


@pytest.mark.parametrize("name", ["../evil", "/abs/path", "C:/x", "a\\..\\b"])
def test_zip_slip_rejected(tmp_path, name):
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("faction.json", json.dumps(WEB))
        zf.writestr(name, "x")
    res = detect.inspect_file(z)
    assert not res["installable"] and "unsafe" in res["reason"]


def test_find_installables(tmp_path):
    usb = tmp_path / "usb"
    (usb / "sub").mkdir(parents=True)
    make_pkg(usb / "app.faction", WEB, {"index.html": "x"})
    make_pkg(usb / "bundle.zip", WEB, {"index.html": "x"}, prefix="x/")
    with zipfile.ZipFile(usb / "photos.zip", "w") as zf:
        zf.writestr("a.jpg", "x")
    (usb / "game.apk").write_bytes(b"x")
    make_pkg(usb / "sub" / "deeper.faction", WEB, {"index.html": "x"})
    names = [p.name for p in detect.find_installables(usb)]
    assert names == ["app.faction", "bundle.zip", "game.apk"]
    assert "deeper.faction" in [p.name for p in detect.find_installables(usb, max_depth=1)]
