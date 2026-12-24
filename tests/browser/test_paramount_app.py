"""The Paramount+ app (browser/bin/faction-paramount): installs Google Chrome (Widevine) once,
then opens paramountplus.com in it as a full-screen app, without touching the Browser engine."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "browser/bin/faction-paramount"


def fake(bindir: Path, name: str, body: str):
    f = bindir / name
    f.write_text("#!/bin/sh\n" + body + "\n")
    f.chmod(0o755)


def setup_env(tmp_path, chrome_installed: bool, setup_ok: bool = True):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "log"
    flag = tmp_path / "chrome-installed"
    if chrome_installed:
        flag.touch()
    fake(bindir, "flatpak", f'[ "$1" = info ] && [ -e "{flag}" ]')
    fake(bindir, "faction-browser-chrome-setup",
         f'echo "setup $*" >> "{log}"; ' + (f'touch "{flag}"' if setup_ok else
         "echo '[  3%] Installing app and runtimes…' >&2; "
         "echo \"error: Couldn't install Google Chrome: error: No space left on device\" >&2; exit 1"))
    fake(bindir, "faction-browser", f'echo "browser $* hw=${{FACTION_BROWSER_HW_DECODE:-}}" >> "{log}"')
    fake(bindir, "busctl", f'echo "notify $*" >> "{log}"; case "$*" in *OpenApp*) echo "${{OPEN_REPLY:-b true}}";; esac')
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "XDG_CONFIG_HOME": str(tmp_path / "config"), "XDG_STATE_HOME": str(tmp_path / "state")}
    return env, log


def run(env, *args):
    return subprocess.run(["bash", str(LAUNCHER), *args], env=env, capture_output=True, text=True)


def test_script_parses():
    subprocess.run(["bash", "-n", str(LAUNCHER)], check=True)


def wait_for(path: Path, text: str, timeout=10.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.exists() and text in path.read_text():
            return
        time.sleep(0.05)
    raise AssertionError(f"{text!r} not in {path.read_text() if path.exists() else '(missing)'}")


def test_first_launch_installs_chrome_in_background_then_opens(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False)
    r = run(env)
    assert r.returncode == 0, r.stderr
    # Returns at once (the install takes minutes); the detached setup then asks the shell to
    # open the tile, so gamescope tags Chrome's window like any launch.
    wait_for(log, "OpenApp")
    lines = log.read_text().splitlines()
    assert any(l.startswith("notify") and "Installing Google Chrome" in l for l in lines)
    assert "setup --keep-engine" in lines
    assert any("OpenApp s faction.paramount" in l for l in lines)
    assert not any("Paramount+ is ready" in l for l in lines)
    assert not any(l.startswith("browser ") for l in lines)


def test_setup_says_ready_when_shell_wont_open(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False)
    env["OPEN_REPLY"] = "b false"          # another app is on screen
    r = run(env, "--setup")
    assert r.returncode == 0, r.stderr
    assert "Paramount+ is ready" in log.read_text()


def test_later_launch_skips_setup(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False)
    run(env)
    wait_for(log, "OpenApp")
    log.write_text("")
    r = run(env)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["browser --engine chrome --app https://www.paramountplus.com/home/ --kiosk --hide-scrollbars hw=off"]


def test_chrome_already_installed_sets_up_inline_and_opens(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=True)
    r = run(env)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["setup --keep-engine",
                                            "browser --engine chrome --app https://www.paramountplus.com/home/ --kiosk --hide-scrollbars hw=off"]


def test_hardware_decode_setting(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=True)
    (tmp_path / "config/faction").mkdir(parents=True)
    (tmp_path / "config/faction/settings.json").write_text('{"paramount.hardware_decode": "on"}')
    run(env)
    assert log.read_text().splitlines()[-1].endswith("hw=")


def test_failed_setup_reports_and_does_not_launch(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False, setup_ok=False)
    r = run(env, "--setup")
    assert r.returncode == 1
    text = log.read_text()
    assert "couldn't be set up" in text and "browser --engine" not in text
    # The real reason reaches the screen, not a generic "check the network".
    assert "No space left on device" in text and "Check the network" not in text


def test_setup_keeps_browser_engine_and_wired_into_image():
    setup = (ROOT / "browser/bin/faction-browser-chrome-setup").read_text()
    assert "--keep-engine" in setup and 'KEEP_ENGINE" = 1' in setup
    assert "$SRC/bin/faction-paramount" in (ROOT / "browser/install.sh").read_text()
    backend = (ROOT / "shell/faction_shell/backend.py").read_text()
    assert '"paramount": [["faction-paramount"]]' in backend and '"faction.paramount"' in backend
    browser = (ROOT / "browser/bin/faction-browser").read_text()
    assert "FACTION_BROWSER_HW_DECODE" in browser


def test_chrome_setup_installs_through_package_service(tmp_path):
    """The TV user can't write the system Flatpak installation and has no user Flathub remote,
    so Chrome goes through faction-pkg store-install (the Store's service)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "log"
    fake(bindir, "flatpak", f'echo "flatpak $*" >> "{log}"; [ "$1" != info ]')
    fake(bindir, "faction-pkg", f'echo "faction-pkg $*" >> "{log}"; exit 1')
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(ROOT / "browser/bin/faction-browser-chrome-setup"), "--keep-engine"],
                       env=env, capture_output=True, text=True)
    lines = log.read_text().splitlines()
    assert r.returncode != 0
    assert "faction-pkg store-install com.google.Chrome --name Google Chrome" in lines
    assert not any(l.startswith("flatpak install") for l in lines)


def test_image_ships_chrome_policy_that_force_installs_the_overlay(tmp_path):
    """Flathub Chrome reads managed policy only from the host's /etc/opt/chrome/policies (its
    launcher links them into the sandbox); per-user folders are ignored. Without this file the TV
    overlay (highlight, on-screen keyboard, cursor) never loaded in Paramount+."""
    import json
    (tmp_path / "usr/share/faction/browser").mkdir(parents=True)
    (tmp_path / "usr/share/faction/browser/chrome-update-url").write_text("https://example.invalid/update.xml\n")
    subprocess.run(["bash", str(ROOT / "browser/install.sh"), str(tmp_path)], check=True)
    policy = json.loads((tmp_path / "etc/opt/chrome/policies/managed/faction.json").read_text())
    assert policy["ExtensionInstallForcelist"] == ["mokjfccjecogefgboilnhdkgbcpimamh;https://example.invalid/update.xml"]
    assert policy["NativeMessagingAllowlist"] == ["org.faction.browser"]
