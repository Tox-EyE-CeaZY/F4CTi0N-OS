"""Static checks on the extension package + runs the JS unit tests with Node when available."""
import base64
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "browser/extension"


def manifest():
    return json.loads((EXT / "manifest.json").read_text())


def extension_id(key_b64: str) -> str:
    h = hashlib.sha256(base64.b64decode(key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in h)


def test_manifest_files_exist():
    m = manifest()
    files = [m["background"]["service_worker"], m["chrome_url_overrides"]["newtab"], *m["icons"].values()]
    for cs in m["content_scripts"]:
        files += cs["js"]
    files += [r["path"] for r in m["declarative_net_request"]["rule_resources"]]
    for f in files:
        assert (EXT / f).is_file(), f
    assert m["manifest_version"] == 3


def test_newtab_scripts_exist():
    html = (EXT / "newtab/index.html").read_text()
    for src in re.findall(r'(?:src|href)="([^"]+)"', html):
        assert (EXT / "newtab" / src).resolve().is_file(), src


def test_native_host_origin_matches_extension_key():
    ext_id = extension_id(manifest()["key"])
    host = json.loads((ROOT / "browser/native-host/org.faction.browser.json").read_text())
    assert host["name"] == "org.faction.browser"
    assert host["allowed_origins"] == [f"chrome-extension://{ext_id}/"]
    setup = (ROOT / "browser/bin/faction-browser-chrome-setup").read_text()
    assert f"EXT_ID={ext_id}" in setup


def test_background_uses_same_host_name():
    assert 'const HOST = "org.faction.browser"' in (EXT / "background.js").read_text()


def test_json_resources_parse():
    for f in [*EXT.rglob("*.json"), ROOT / "browser/policies/faction.json"]:
        json.loads(f.read_text())


def test_launcher_never_shares_user_data_dir():
    # docs/USERS.md: each profile is a Linux user with its own ~/.config/chromium.
    src = (ROOT / "browser/bin/faction-browser").read_text()
    assert "--user-data-dir" not in "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))


def test_shell_scripts_parse():
    for s in ["bin/faction-browser", "bin/faction-browser-chrome-setup", "install.sh", "native-host/faction-browser-host-flatpak"]:
        subprocess.run(["bash", "-n", str(ROOT / "browser" / s)], check=True)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_js_units():
    files = [str(p) for p in (ROOT / "tests/browser/js").glob("*.test.mjs")]
    r = subprocess.run(["node", "--test", *files], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_js_syntax():
    for f in EXT.rglob("*.js"):
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f}: {r.stderr}"


@pytest.mark.parametrize("tier", ["full", "lite"])
def test_launcher_keeps_load_extension_working(tmp_path, tier):
    # Newer Chromium ignores --load-extension unless DisableLoadExtensionCommandLineSwitch is off,
    # and Chromium only honours the last --disable-features, so there must be exactly one.
    fake = tmp_path / "chromium-browser"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path), "FACTION_TIER": tier,
           "XDG_RUNTIME_DIR": str(tmp_path), "FACTION_BROWSER_SCALE": "1"}
    out = subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser"), "--engine", "chromium"],
                         env=env, capture_output=True, text=True, check=True).stdout.splitlines()
    assert any(a.startswith("--load-extension=") for a in out)
    disabled = [a for a in out if a.startswith("--disable-features=")]
    assert len(disabled) == 1
    feats = disabled[0].split("=", 1)[1].split(",")
    assert "DisableLoadExtensionCommandLineSwitch" in feats
    assert ("BackForwardCache" in feats) == (tier == "lite")


def test_back_leaves_only_from_the_first_page():
    overlay = (EXT / "content/overlay.js").read_text()
    bg = (EXT / "background.js").read_text()
    assert 'send({ t: "browser:back-out" })' in overlay and '"browser:back-out"' in bg
    assert 'e.key === "BrowserHome"' in overlay


def test_launcher_loads_a_writable_copy(tmp_path):
    # /usr is read-only on the device and Chromium writes the indexed DNR rules into the extension
    # directory, so the launcher must load a per-profile copy ("Internal error while parsing rules").
    src = tmp_path / "share/extension"
    shutil.copytree(EXT, src)
    (src / "_metadata").mkdir(exist_ok=True)
    (src / "_metadata/stale").write_text("x")
    fake = tmp_path / "bin/chromium-browser"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    home = tmp_path / "home"
    env = {"PATH": f"{fake.parent}:/usr/bin:/bin", "HOME": str(home), "FACTION_TIER": "full",
           "XDG_RUNTIME_DIR": str(tmp_path), "FACTION_BROWSER_EXT": str(src)}

    def launch():
        out = subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser"), "--engine", "chromium"],
                             env=env, capture_output=True, text=True, check=True).stdout.splitlines()
        return Path(next(a for a in out if a.startswith("--load-extension=")).split("=", 1)[1])

    dest = launch()
    assert dest == home / ".local/share/faction/browser-extension"
    assert (dest / "manifest.json").read_text() == (src / "manifest.json").read_text()
    assert not (dest / "_metadata").exists()
    (dest / "_metadata").mkdir()                 # what Chromium writes; kept while nothing changed
    assert launch() == dest and (dest / "_metadata").exists()
    (src / "background.js").write_text((src / "background.js").read_text() + "\n// update\n")
    assert launch() == dest and not (dest / "_metadata").exists()
    assert (dest / "background.js").read_text().endswith("// update\n")


def _launch_args(tmp_path, *argv):
    fake = tmp_path / "chromium-browser"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path), "FACTION_TIER": "full",
           "XDG_RUNTIME_DIR": str(tmp_path), "FACTION_BROWSER_SCALE": "1"}
    return subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser"), "--engine", "chromium", *argv],
                          env=env, capture_output=True, text=True, check=True).stdout.splitlines()


def test_launcher_is_a_tv_browser(tmp_path):
    # Fullscreen can be exited for Chromium’s native controls.
    args = _launch_args(tmp_path)
    assert "--start-fullscreen" in args and "--kiosk" not in args
    assert args[-1] == "file:///usr/share/faction/browser/extension/newtab/index.html"
    # Nobody serves notifications: Chromium's own, since D-Bus activation stalls ~60 s (plasma_waitforname).
    feats = next(a for a in args if a.startswith("--disable-features=")).split("=", 1)[1].split(",")
    assert "NativeNotifications" in feats
    # ...unless the shell serves org.freedesktop.Notifications: then they become Faction toasts.
    busctl = tmp_path / "busctl"
    busctl.write_text('#!/bin/sh\necho "b true"\n')
    busctl.chmod(0o755)
    feats = next(a for a in _launch_args(tmp_path) if a.startswith("--disable-features=")).split("=", 1)[1]
    assert "NativeNotifications" not in feats.split(",") and "DisableLoadExtensionCommandLineSwitch" in feats
    busctl.unlink()
    # A URL given by the caller is opened instead of the start page.
    assert _launch_args(tmp_path, "https://example.com/")[-1] == "https://example.com/"
    assert "--app=https://example.com/" in _launch_args(tmp_path, "--app", "https://example.com/")


def test_launcher_opens_at_screen_size_under_gamescope(tmp_path):
    """No window manager under gamescope: Chromium's full-screen request goes unanswered and its
    window kept the default size at 15,15 (a black bar on the TV). Size it to the screen up front,
    in device-independent pixels (the screen size divided by the browser scale)."""
    (tmp_path / "xwininfo").write_text('#!/bin/sh\necho "  Width: 1920"\necho "  Height: 1080"\n')
    (tmp_path / "xwininfo").chmod(0o755)
    fake = tmp_path / "chromium-browser"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    base = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path), "FACTION_TIER": "full",
            "XDG_RUNTIME_DIR": str(tmp_path), "FACTION_BROWSER_SCALE": "1.5", "DISPLAY": ":0"}

    def launch(env):
        return subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser"), "--engine", "chromium"],
                              env=env, capture_output=True, text=True, check=True).stdout.splitlines()

    args = launch({**base, "GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0"})
    assert "--window-position=0,0" in args and "--window-size=1280,720" in args
    # Automatic scale: 1080p -> 1.5; a 768p TV (the MacBook on the plasma) -> 1.0, not a
    # 512-CSS-pixel-tall page.
    auto = {k: v for k, v in base.items() if k != "FACTION_BROWSER_SCALE"}
    args = launch({**auto, "GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0"})
    assert "--force-device-scale-factor=1.5" in args and "--window-size=1280,720" in args
    (tmp_path / "xwininfo").write_text('#!/bin/sh\necho "  Width: 1360"\necho "  Height: 768"\n')
    args = launch({**auto, "GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0"})
    assert "--force-device-scale-factor=1" in args and "--window-size=1360,768" in args
    # Desktop mode has a real window manager: leave Chromium alone there.
    assert not any(a.startswith("--window-size") for a in launch(base))


def test_chrome_keeps_updating_the_tv_overlay(tmp_path):
    """--check-for-update-interval also drives Chrome's extension updater: with it set to a year,
    the force-installed overlay never updated on the TV. Chromium keeps it (the OS updates it)."""
    (tmp_path / "flatpak").write_text('#!/bin/sh\n[ "$1" = run ] && { shift 2; printf "%s\\n" "$@"; }\nexit 0\n')
    (tmp_path / "flatpak").chmod(0o755)
    (tmp_path / "chromium-browser").write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    (tmp_path / "chromium-browser").chmod(0o755)
    (tmp_path / ".local/share/flatpak/app/com.google.Chrome/current/active").mkdir(parents=True)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path), "FACTION_TIER": "full",
           "XDG_RUNTIME_DIR": str(tmp_path), "FACTION_BROWSER_SCALE": "1"}

    def launch(engine):
        return subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser"), "--engine", engine],
                              env=env, capture_output=True, text=True, check=True).stdout.splitlines()

    chrome = launch("chrome")
    assert "--class=faction-browser" in chrome
    assert not any(a.startswith("--check-for-update-interval") for a in chrome)
    assert "--check-for-update-interval=31536000" in launch("chromium")


def test_chrome_launch_repairs_an_overlay_copy_that_cannot_update(tmp_path):
    """Overlay builds without update_url never update under Chrome (the policy's URL only covers
    the first install). With Chrome closed, the launcher drops such a copy and its profile entry so
    the policy reinstalls the current build; copies that can update are left alone."""
    (tmp_path / "flatpak").write_text('#!/bin/sh\n[ "$1" = run ] && { shift 2; printf "%s\\n" "$@"; }\nexit 0\n')
    (tmp_path / "flatpak").chmod(0o755)
    (tmp_path / ".local/share/flatpak/app/com.google.Chrome/current/active").mkdir(parents=True)
    ext = "mokjfccjecogefgboilnhdkgbcpimamh"
    profile = tmp_path / "profile"
    old = profile / "Extensions" / ext / "1.0.13_0"
    old.mkdir(parents=True)
    (old / "manifest.json").write_text(json.dumps({"version": "1.0.13"}))
    prefs = {"extensions": {"settings": {ext: {"path": f"{ext}/1.0.13_0"}, "other": {"path": "x"}}}}
    (profile / "Preferences").write_text(json.dumps(prefs))
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path), "FACTION_TIER": "full",
           "XDG_RUNTIME_DIR": str(tmp_path), "FACTION_BROWSER_SCALE": "1",
           "FACTION_CHROME_PROFILE": str(profile)}

    def launch():
        subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser"), "--engine", "chrome"],
                       env=env, capture_output=True, text=True, check=True)

    launch()
    assert not old.exists()
    settings = json.loads((profile / "Preferences").read_text())["extensions"]["settings"]
    assert ext not in settings and "other" in settings
    # The reinstalled build carries update_url: left alone from now on.
    new = profile / "Extensions" / ext / "1.0.21_0"
    new.mkdir(parents=True)
    (new / "manifest.json").write_text(json.dumps({"version": "1.0.21", "update_url": "https://x/update.xml"}))
    launch()
    assert new.exists()


def test_crx_build_sets_update_url():
    wf = (ROOT / ".github/workflows/browser-crx.yml").read_text()
    assert ".update_url = $u" in wf and '--arg u "$base/update.xml"' in wf
