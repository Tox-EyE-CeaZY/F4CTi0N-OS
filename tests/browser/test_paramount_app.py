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
         f'echo "setup $*" >> "{log}"; ' + (f'touch "{flag}"' if setup_ok else "exit 1"))
    fake(bindir, "faction-browser", f'echo "browser $* hw=${{FACTION_BROWSER_HW_DECODE:-}}" >> "{log}"')
    fake(bindir, "busctl", f'echo "notify $*" >> "{log}"')
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "XDG_CONFIG_HOME": str(tmp_path / "config"), "XDG_STATE_HOME": str(tmp_path / "state")}
    return env, log


def run(env, *args):
    return subprocess.run(["bash", str(LAUNCHER), *args], env=env, capture_output=True, text=True)


def test_script_parses():
    subprocess.run(["bash", "-n", str(LAUNCHER)], check=True)


def test_first_launch_installs_chrome_then_opens_app(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False)
    r = run(env)
    assert r.returncode == 0, r.stderr
    lines = log.read_text().splitlines()
    assert any(l.startswith("notify") and "Installing Google Chrome" in l for l in lines)
    assert "setup --keep-engine" in lines
    assert lines[-1] == "browser --engine chrome --app https://www.paramountplus.com/ hw=off"


def test_later_launch_skips_setup(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False)
    run(env)
    log.write_text("")
    r = run(env)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["browser --engine chrome --app https://www.paramountplus.com/ hw=off"]


def test_hardware_decode_setting(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=True)
    (tmp_path / "config/faction").mkdir(parents=True)
    (tmp_path / "config/faction/settings.json").write_text('{"paramount.hardware_decode": "on"}')
    run(env)
    assert log.read_text().splitlines()[-1].endswith("hw=")


def test_failed_setup_reports_and_does_not_launch(tmp_path):
    env, log = setup_env(tmp_path, chrome_installed=False, setup_ok=False)
    r = run(env)
    assert r.returncode == 1
    text = log.read_text()
    assert "couldn't be set up" in text and "browser --engine" not in text


def test_setup_keeps_browser_engine_and_wired_into_image():
    setup = (ROOT / "browser/bin/faction-browser-chrome-setup").read_text()
    assert "--keep-engine" in setup and 'KEEP_ENGINE" = 1' in setup
    assert "$SRC/bin/faction-paramount" in (ROOT / "browser/install.sh").read_text()
    backend = (ROOT / "shell/faction_shell/backend.py").read_text()
    assert '"paramount": [["faction-paramount"]]' in backend and '"faction.paramount"' in backend
    browser = (ROOT / "browser/bin/faction-browser").read_text()
    assert "FACTION_BROWSER_HW_DECODE" in browser
