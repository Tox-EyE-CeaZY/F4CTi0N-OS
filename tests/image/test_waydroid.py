"""Android tile: root setup (waydroid-setup) and the launcher that gives Waydroid a display."""
import os
import subprocess
from pathlib import Path

FILES = Path(__file__).resolve().parents[2] / "image/files"
SETUP = FILES / "usr/libexec/faction/waydroid-setup"
LAUNCH = FILES / "usr/libexec/faction/waydroid-launch"


def _stubs(tmp_path, scripts: dict[str, str]):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    calls = tmp_path / "calls"
    for name, body in scripts.items():
        f = bindir / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\n{body}\n')
        f.chmod(0o755)
    return bindir, calls


def _env(tmp_path, bindir, **extra):
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "GAMESCOPE_WAYLAND_DISPLAY")}
    env.update(PATH=f"{bindir}:/usr/bin:/bin", HOME=str(tmp_path), XDG_STATE_HOME=str(tmp_path / "state"),
               FACTION_WAYDROID_CONF=str(tmp_path / "none.conf"), **extra)
    return env


def test_setup_downloads_once_then_starts_container(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    init = f'[ "$1" = init ] && {{ echo x > "{lib}/waydroid.cfg"; echo ro.hardware.gralloc=default > "{lib}/waydroid_base.prop"; }}; ' \
           f'[ "$1" = status ] && [ ! -s "{lib}/waydroid.cfg" ] && echo "WayDroid is not initialized"; exit 0'
    bindir, calls = _stubs(tmp_path, {"waydroid": init, "systemctl": "exit 0", "modprobe": "exit 0",
                                      "restorecon": "exit 0"})
    env = _env(tmp_path, bindir, FACTION_WAYDROID_LIB=str(lib))
    r = subprocess.run(["bash", str(SETUP)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    log = calls.read_text()
    assert "waydroid init -f -s VANILLA" in log and "systemctl start waydroid-container.service" in log
    prop = (lib / "waydroid_base.prop").read_text()
    assert "ro.hardware.gralloc=minigbm_gbm_mesa" in prop and "persist.waydroid.udev=true" in prop
    calls.unlink()
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert "init" not in calls.read_text()          # second start: no download


XWININFO = """echo '  0x200007 "faction-shell": ("faction-shell" "faction-shell")  1920x1080+0+0  +0+0'
echo '  0x400003 "wlroots - X11-1": ()  1920x1080+0+0  +0+0'"""


def test_launch_under_gamescope_uses_cage_and_marks_its_window(tmp_path):
    bindir, calls = _stubs(tmp_path, {"waydroid": "exit 0", "systemctl": "exit 0", "cage": "sleep 1",
                                      "xwininfo": XWININFO, "xprop": "exit 0", "gdbus": "exit 0"})
    env = _env(tmp_path, bindir, GAMESCOPE_WAYLAND_DISPLAY="gamescope-0", DISPLAY=":0")
    assert subprocess.run(["bash", str(LAUNCH)], env=env).returncode == 0
    log = calls.read_text().splitlines()
    assert log[0] == "systemctl start faction-waydroid.service"
    assert log[1].startswith("cage -- bash -c") and log[1].endswith("show-full-ui")
    # wlroots sets no _NET_WM_PID: without it the window was never tagged and stayed behind Home
    tag = [l for l in log if l.startswith("xprop")]
    assert tag and tag[0].startswith("xprop -id 0x400003 -f _NET_WM_PID 32c -set _NET_WM_PID ")
    assert "waydroid session stop" in log and "systemctl stop --no-block faction-waydroid.service" in log
    assert not any(l.startswith("gdbus") for l in log)      # no error toast on a normal run


def test_android_closing_while_starting_shows_a_toast(tmp_path):
    bindir, calls = _stubs(tmp_path, {"waydroid": "exit 0", "systemctl": "exit 0", "cage": "exit 1",
                                      "xwininfo": "exit 0", "xprop": "exit 0", "gdbus": "exit 0"})
    env = _env(tmp_path, bindir, DISPLAY=":0", FACTION_WAYDROID_TAG_TRIES="2")
    assert subprocess.run(["bash", str(LAUNCH)], env=env).returncode == 1
    assert "Android didn't open" in calls.read_text()


def test_launch_stops_when_setup_fails(tmp_path):
    bindir, calls = _stubs(tmp_path, {"waydroid": "exit 0", "systemctl": "exit 1", "cage": "exit 0",
                                      "journalctl": "exit 0", "gdbus": "exit 0"})
    env = _env(tmp_path, bindir, DISPLAY=":0")
    assert subprocess.run(["bash", str(LAUNCH)], env=env).returncode == 1
    assert "cage" not in calls.read_text()
    assert "Android didn't start" in calls.read_text()     # shown on screen, not just logged
    assert "faction-waydroid.service failed" in (tmp_path / "state/faction/waydroid.log").read_text()
