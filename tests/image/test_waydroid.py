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
               FACTION_WAYDROID_CONF=str(tmp_path / "none.conf"), FACTION_WAYDROID_PADS_WAIT_S="0",
               FACTION_INPUT_SYSFS=str(tmp_path / "no-sysfs"), **extra)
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
    # cage and the window search run at once, so their lines can come in either order.
    cage = [l for l in log if l.startswith("cage ")]
    assert cage and cage[0].startswith("cage -- bash -c") and cage[0].endswith("show-full-ui")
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


def _setup_env(tmp_path, lib):
    init = f'[ "$1" = init ] && {{ echo x > "{lib}/waydroid.cfg"; echo ro.hardware.gralloc=default > "{lib}/waydroid_base.prop"; }}; ' \
           f'[ "$1" = status ] && [ ! -s "{lib}/waydroid.cfg" ] && echo "WayDroid is not initialized"; exit 0'
    bindir, calls = _stubs(tmp_path, {"waydroid": init, "systemctl": "exit 0", "modprobe": "exit 0",
                                      "restorecon": "exit 0"})
    return _env(tmp_path, bindir, FACTION_WAYDROID_LIB=str(lib), FACTION_WAYDROID_RETRY_S="0"), calls


def test_setup_switches_flavor_and_marks_it(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    assert subprocess.run(["bash", str(SETUP), "tv"], env=env).returncode == 0
    log = calls.read_text()
    assert "waydroid init -f -s GAPPS -c https://waydroid-atv.github.io/ota/a16-tv/system " \
           "-v https://waydroid-atv.github.io/ota/a16-tv/vendor -r lineage" in log
    assert (lib / "faction-flavor").read_text().strip() == "tv"
    prop = (lib / "waydroid_base.prop").read_text()
    assert "ro.hardware.gralloc=default" in prop                  # TV keeps its own
    assert "atv.setup.bt_remote_pairing=false" in prop            # no "hold Back + Home" pairing screen
    calls.unlink()
    assert subprocess.run(["bash", str(SETUP), "tv"], env=env).returncode == 0
    assert "init" not in calls.read_text()          # already tv: nothing downloaded
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert "init" not in calls.read_text()          # plain start keeps the chosen flavor
    assert subprocess.run(["bash", str(SETUP), "tablet"], env=env).returncode == 0
    log = calls.read_text()
    assert "systemctl stop waydroid-container.service" in log
    assert "waydroid init -f -s VANILLA -c https://ota.waydro.id/system" in log
    assert (lib / "faction-flavor").read_text().strip() == "tablet"


def test_setup_without_a_choice_uses_the_stock_image(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert "ota.waydro.id" in calls.read_text() and "waydroid-atv" not in calls.read_text()


def test_setup_rejects_unknown_flavors(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    r = subprocess.run(["bash", str(SETUP), "https://evil.example/ota"], env=env, capture_output=True, text=True)
    assert r.returncode == 2 and not calls.exists()


def test_launch_keeps_each_flavors_data_apart(tmp_path):
    lib, share = tmp_path / "lib", tmp_path / "share"
    lib.mkdir()
    (share / "waydroid/data").mkdir(parents=True)
    (share / "waydroid/data/tablet-app").write_text("x")
    (share / "applications").mkdir()
    (share / "applications/waydroid.com.example.desktop").write_text("[Desktop Entry]\n")
    (share / "applications/other.desktop").write_text("[Desktop Entry]\n")
    bindir, calls = _stubs(tmp_path, {"waydroid": "exit 0", "systemctl": "exit 0", "cage": "exit 0"})
    env = _env(tmp_path, bindir, GAMESCOPE_WAYLAND_DISPLAY="gamescope-0", DISPLAY=":0",
               FACTION_WAYDROID_LIB=str(lib), XDG_DATA_HOME=str(share))
    # The MacBook case: tablet Android set up before flavors, now switched to Android TV.
    (lib / "faction-flavor").write_text("tv\n")
    assert subprocess.run(["bash", str(LAUNCH)], env=env).returncode == 0
    assert (share / "waydroid-tablet/data/tablet-app").exists() and not (share / "waydroid").exists()
    assert (share / "waydroid-tablet/applications/waydroid.com.example.desktop").exists()
    assert (share / "applications/other.desktop").exists()
    # Android TV makes its own data; switching back brings the tablet apps back and parks TV's.
    (share / "waydroid/data").mkdir(parents=True)
    (lib / "faction-flavor").write_text("tablet\n")
    assert subprocess.run(["bash", str(LAUNCH)], env=env).returncode == 0
    assert (share / "waydroid/data/tablet-app").exists() and (share / "waydroid-tv/data").exists()
    assert (share / "applications/waydroid.com.example.desktop").exists()
    assert (tmp_path / "state/faction/waydroid-flavor").read_text().strip() == "tablet"


def _boot_env(tmp_path, ready: bool, cage="sleep 20"):
    lib = tmp_path / "lib"
    lib.mkdir(exist_ok=True)
    (lib / "waydroid.log").write_text("old run: Android with user 0 is ready\n")   # must not count
    wd = f'echo "[x] Android with user 0 is ready" >> "{lib}/waydroid.log"' if ready else ""
    # `prop get` lies ("session is stopped") for the TV user, so it must not be used
    bindir, calls = _stubs(tmp_path, {"waydroid": f'[ "$1" = show-full-ui ] && {{ {wd or ":"}; }}; '
                                                  f'[ "$1" = prop ] && echo "session is stopped"; exit 0',
                                      "systemctl": "exit 0", "cage": f"waydroid show-full-ui; {cage}",
                                      "xwininfo": "exit 0", "xprop": "exit 0",
                                      "gdbus": "exit 0"})
    env = _env(tmp_path, bindir, DISPLAY=":0", FACTION_WAYDROID_TAG_TRIES="1", FACTION_WAYDROID_LIB=str(lib),
               FACTION_WAYDROID_BOOT_S="2", FACTION_WAYDROID_BOOT_STEP_S="1")
    return env, calls


def test_android_stuck_booting_is_closed_with_a_toast(tmp_path):
    # Android never says it's ready: the TV used to sit on a loading screen for an hour.
    env, calls = _boot_env(tmp_path, ready=False)
    r = subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20)
    assert r.returncode != 0
    assert "Android didn't start" in calls.read_text()
    assert "still not booted" in (tmp_path / "state/faction/waydroid.log").read_text()


def test_android_that_boots_is_left_alone(tmp_path):
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 4")
    assert subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20).returncode == 0
    assert "gdbus" not in calls.read_text()
    assert "android booted" in (tmp_path / "state/faction/waydroid.log").read_text()


def test_setup_loads_the_selinux_module_once(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    pol = FILES / "usr/share/faction/selinux/faction-waydroid.cil"
    assert "(allow spc_t container_runtime_t (binder (call transfer)))" in pol.read_text()
    bindir = Path(env["PATH"].split(":")[0])
    for name, body in {"selinuxenabled": "exit 0", "semodule": f'[ "$1" = -l ] && cat "{tmp_path}/mods" 2>/dev/null; '
                       f'[ "$1" = -i ] && echo faction-waydroid > "{tmp_path}/mods"; exit 0'}.items():
        (bindir / name).write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\n{body}\n')
        (bindir / name).chmod(0o755)
    env["FACTION_WAYDROID_POLICY"] = str(pol)
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert f"semodule -i {pol}" in calls.read_text()
    calls.unlink()
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert "semodule -i" not in calls.read_text()        # already loaded, same version


def test_setup_passes_connected_controllers_to_android_once_it_is_ready(tmp_path):
    lib, sysfs = tmp_path / "lib", tmp_path / "sys"
    lib.mkdir()
    for n in ("event3", "event18"):           # event3: a mouse, event18: the Xbox pad
        (sysfs / n).mkdir(parents=True)
        (sysfs / n / "uevent").write_text("")
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    (bindir / "udevadm").write_text('#!/bin/bash\ncase "$*" in *event18*) echo ID_INPUT_JOYSTICK=1;; '
                                    '*) echo ID_INPUT_MOUSE=1;; esac\n')
    (bindir / "udevadm").chmod(0o755)
    (lib / "waydroid.log").write_text("earlier session: Android with user 0 is ready\n")
    env.update(FACTION_INPUT_SYSFS=str(sysfs), FACTION_WAYDROID_PADS_WAIT_S="10", FACTION_WAYDROID_BOOT_STEP_S="1")
    proc = subprocess.Popen(["bash", str(SETUP)], env=env)
    assert proc.wait(timeout=10) == 0           # setup itself doesn't wait for Android
    import time
    time.sleep(1.5)
    assert (sysfs / "event18/uevent").read_text() == ""      # old "ready" lines don't count
    with open(lib / "waydroid.log", "a") as f:
        f.write("Android with user 0 is ready\n")
    for _ in range(30):
        if (sysfs / "event18/uevent").read_text():
            break
        time.sleep(0.2)
    assert (sysfs / "event18/uevent").read_text().strip() == "add"
    assert (sysfs / "event3/uevent").read_text() == ""       # mice and keyboards are left alone
