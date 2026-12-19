import json
import os
import stat

import pytest

from faction.common import paths
from faction.pkg import installer, registry

from pkghelpers import WEB, make_pkg


def test_install_web_app(env, runner):
    pkg = make_pkg(env / "tube.faction", WEB, {"index.html": "<h1>hi</h1>", "icon.png": "x"})
    with pytest.raises(installer.NeedsConfirmation):  # local file = not official → confirm
        installer.install(str(pkg))
    r = installer.install(str(pkg), accept_risk=True)
    assert (r.id, r.version, r.addon_kind, r.updated) == (WEB["id"], "1.0.0", "app", False)
    d = paths.APPS_DIR / WEB["id"]
    assert (d / "index.html").read_text() == "<h1>hi</h1>"
    assert stat.S_IMODE(d.stat().st_mode) == 0o755  # readable by every profile
    assert stat.S_IMODE(paths.APPS_DB.stat().st_mode) == 0o644
    e = registry.get(WEB["id"])
    assert e["update"] == WEB["update"] and e["official"] is False
    assert not list(paths.APPS_DIR.glob(".stage-*"))


def test_update_keeps_install_time(env, runner):
    pkg = make_pkg(env / "a.faction", WEB, {"index.html": "v1"})
    installer.install(str(pkg), accept_risk=True)
    first = registry.get(WEB["id"])["installed_at"]
    pkg2 = make_pkg(env / "b.faction", {**WEB, "version": "1.1.0"}, {"index.html": "v2"})
    r = installer.install(str(pkg2), accept_risk=True)
    assert r.updated and registry.get(WEB["id"])["installed_at"] == first
    assert (paths.APPS_DIR / WEB["id"] / "index.html").read_text() == "v2"


def test_native_entry_executable(env, runner):
    m = {**WEB, "type": "native", "entry": "bin/app"}
    pkg = make_pkg(env / "n.faction", m, {"bin/app": "#!/bin/sh\necho hi"}, mode=0o644)
    installer.install(str(pkg), accept_risk=True)
    assert os.access(paths.APPS_DIR / WEB["id"] / "bin/app", os.X_OK)


def test_missing_entry_rejected(env, runner):
    pkg = make_pkg(env / "x.faction", WEB, {})
    with pytest.raises(installer.InstallError, match="entry"):
        installer.install(str(pkg), accept_risk=True)


def test_bundle_needs_choice(env, runner):
    z = make_pkg(env / "two.zip", WEB, {"index.html": "x"}, prefix="one/")
    make_pkg(z, {**WEB, "id": "io.github.alice.other"}, {"index.html": "x"}, prefix="two/")
    with pytest.raises(installer.NeedsChoice) as e:
        installer.install(str(z), accept_risk=True)
    assert len(e.value.candidates) == 2
    r = installer.install(str(z), choice=1, accept_risk=True)
    assert r.id == "io.github.alice.other"


def test_customization_install_and_remove(env, runner):
    m = {"id": "io.github.alice.sakura", "name": "Sakura", "version": "1.0",
         "customizations": [{"type": "theme", "path": "theme"},
                            {"type": "hook", "path": "h.py", "events": ["media.finished"]}]}
    pkg = make_pkg(env / "c.faction", m, {"theme/theme.json": "{}", "h.py": "#!/bin/sh\n"})
    with pytest.raises(installer.NeedsConfirmation) as e:
        installer.install(str(pkg))
    assert e.value.assessment["risk"] == "medium"
    assert any("Customization" in w for w in e.value.assessment["warnings"])
    r = installer.install(str(pkg), accept_risk=True)
    assert r.addon_kind == "customization" and r.type is None
    e = registry.get(m["id"])
    assert e["customizations"][0]["path"] == str(paths.APPS_DIR / m["id"] / "theme")
    (paths.APP_DATA / m["id"]).mkdir(parents=True)
    assert installer.remove(m["id"])
    assert registry.get(m["id"]) is None and not (paths.APPS_DIR / m["id"]).exists()
    assert not (paths.APP_DATA / m["id"]).exists()


def test_customization_missing_path(env, runner):
    m = {"id": "a.b", "name": "x", "version": "1", "customizations": [{"type": "theme", "path": "theme"}]}
    with pytest.raises(installer.InstallError, match="missing"):
        installer.install(str(make_pkg(env / "c.faction", m, {})), accept_risk=True)


def test_flatpak_ref_manifest_installs_system_wide(env, runner):
    m = {**WEB, "type": "flatpak", "entry": "org.videolan.VLC"}
    installer.install(str(make_pkg(env / "v.faction", m)), accept_risk=True)
    install_cmd = [c for c in runner.calls if c[:2] == ["flatpak", "install"]][0]
    assert "--system" in install_cmd and install_cmd[-2:] == ["flathub", "org.videolan.VLC"]
    assert registry.get(WEB["id"])["flatpak_ref"] == "org.videolan.VLC"
    installer.remove(WEB["id"])
    assert ["flatpak", "uninstall", "--system", "-y", "--noninteractive", "org.videolan.VLC"] in runner.calls


def test_flatpakref_and_apk_files(env, runner):
    ref = env / "vlc.flatpakref"
    ref.write_text("[Flatpak Ref]\nName=org.videolan.VLC\nTitle=VLC\nUrl=https://dl.flathub.org/repo/\n")
    r = installer.install(str(ref), accept_risk=True)
    assert (r.id, r.name) == ("org.videolan.VLC", "VLC")
    apk = env / "tv.apk"
    apk.write_bytes(b"PK")
    r = installer.install(str(apk), accept_risk=True)
    assert r.id == "com.example.tv" and r.type == "android"


def test_apk_refused_on_lite_tier(env, runner, monkeypatch):
    monkeypatch.setenv("FACTION_TIER", "lite")
    apk = env / "tv.apk"
    apk.write_bytes(b"PK")
    with pytest.raises(installer.InstallError, match="lite"):
        installer.install(str(apk), accept_risk=True)


def test_symlinks_in_package_are_skipped(env, runner):
    pkg = make_pkg(env / "s.faction", WEB, {"index.html": "x"})
    import zipfile
    with zipfile.ZipFile(pkg, "a") as zf:
        info = zipfile.ZipInfo("passwd")
        info.external_attr = (0o120777) << 16
        zf.writestr(info, "/etc/passwd")
    installer.install(str(pkg), accept_risk=True)
    assert not (paths.APPS_DIR / WEB["id"] / "passwd").exists()


def test_inspect_local(env, runner):
    res = installer.inspect(str(make_pkg(env / "t.faction", WEB, {"index.html": "x"})))
    assert res["installable"] and res["addon_kind"] == "app" and res["risk"] == "low"
    assert res["needs_confirmation"] and res["official"] is False


def test_clean_data(env, runner):
    (paths.APP_DATA / "gone.app").mkdir(parents=True)
    assert installer.clean_data() == ["gone.app"]


def test_client_stages_local_file_for_system_service(env, runner):
    from faction.pkg import client, sources, storage
    storage.incoming_dir().mkdir()
    src = make_pkg(env / "t.faction", WEB, {"index.html": "x"})
    staged = client.stage_local(str(src))
    assert staged.startswith(str(storage.incoming_dir())) and open(staged, "rb").read() == src.read_bytes()
    assert client.stage_local("alice/tube") == "alice/tube"
    path, _, is_temp = sources.fetch(staged)
    assert is_temp  # service deletes the staged copy after install
    sources.cleanup(path)
    assert not list(storage.incoming_dir().iterdir())
