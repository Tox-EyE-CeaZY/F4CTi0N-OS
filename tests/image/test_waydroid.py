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
    init = f'[ "$1 $3" = "shell getprop" ] && {{ cat "{lib}/booted" 2>/dev/null; exit; }}; ' \
           f'[ "$1" = init ] && {{ echo x > "{lib}/waydroid.cfg"; echo ro.hardware.gralloc=default > "{lib}/waydroid_base.prop"; }}; ' \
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
    (lib / "waydroid.log").write_text("")      # Waydroid's root log never carries the ready line
    (tmp_path / "state/faction").mkdir(parents=True, exist_ok=True)
    (tmp_path / "state/faction/waydroid.log").write_text("old run: Android with user 0 is ready\n")   # must not count
    wd = 'echo "[x] Android with user 0 is ready"' if ready else ""   # show-full-ui's own output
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
    (lib / "waydroid.log").write_text("earlier session: Android with user 0 is ready\n")   # not a signal
    env.update(FACTION_ANDROID_PADS="1", FACTION_INPUT_SYSFS=str(sysfs), FACTION_WAYDROID_PADS_WAIT_S="10", FACTION_WAYDROID_BOOT_STEP_S="1")
    proc = subprocess.Popen(["bash", str(SETUP)], env=env)
    assert proc.wait(timeout=10) == 0           # setup itself doesn't wait for Android
    import time
    time.sleep(1.5)
    assert (sysfs / "event18/uevent").read_text() == ""      # not booted yet: nothing replayed
    (lib / "booted").write_text("1\n")                     # Android: sys.boot_completed=1
    for _ in range(30):
        if (sysfs / "event18/uevent").read_text():
            break
        time.sleep(0.2)
    assert (sysfs / "event18/uevent").read_text().strip() == "add"
    assert (sysfs / "event3/uevent").read_text() == ""       # mice and keyboards are left alone


def _wait_for(pred, secs=10):
    import time
    for _ in range(int(secs / 0.2)):
        if pred():
            return True
        time.sleep(0.2)
    return pred()


def test_setup_closes_android_when_its_display_service_never_comes_back(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    dead = "W ServiceManagement: Waited one second for android.hardware.graphics.composer@2.1::IComposer/default"
    init = (bindir / "waydroid").read_text().replace(
        "exit 0\n", f'[ "$1" = shell ] && {{ for i in 1 2 3 4 5 6; do echo "{dead}"; done; }}; exit 0\n')
    (bindir / "waydroid").write_text(init)
    (lib / "waydroid.log").write_text("")
    env.update(FACTION_WAYDROID_PADS_WAIT_S="10", FACTION_WAYDROID_BOOT_STEP_S="1")
    assert subprocess.Popen(["bash", str(SETUP)], env=env).wait(timeout=10) == 0
    (lib / "booted").write_text("1\n")                     # Android: sys.boot_completed=1
    assert _wait_for(lambda: (lib / "faction-display-lost").exists())
    assert _wait_for(lambda: calls.read_text().count("systemctl stop waydroid-container.service") >= 1)


def test_launch_explains_a_display_crash(tmp_path):
    import time
    lib = tmp_path / "lib"
    lib.mkdir()
    bindir, calls = _stubs(tmp_path, {"waydroid": "exit 0", "systemctl": "exit 0", "xwininfo": "exit 0",
                                      "xprop": "exit 0", "gdbus": "exit 0",
                                      "cage": f'sleep 1; date +%s > "{lib}/faction-display-lost"; exit 1'})
    env = _env(tmp_path, bindir, DISPLAY=":0", FACTION_WAYDROID_TAG_TRIES="1", FACTION_WAYDROID_LIB=str(lib))
    (lib / "faction-display-lost").write_text(str(int(time.time()) - 3600))   # an old crash: not this one
    subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20)
    assert "Android stopped responding" in calls.read_text()


def test_gpu_props_apply_per_gpu_and_are_undone(tmp_path):
    lib, drm = tmp_path / "lib", tmp_path / "drm"
    lib.mkdir()
    (drm / "renderD128/device").mkdir(parents=True)
    (drm / "renderD128/device/vendor").write_text("0x8086\n")
    (drm / "renderD128/device/device").write_text("0x162b\n")      # Broadwell Iris 6100
    rules = tmp_path / "gpu-props.conf"
    rules.write_text("# comment\ntablet 8086:16* never.this=1\ntv 8086:16* media.sf.hwaccel=0 x.y=2\n* 10de:* nv=1\n")
    env, calls = _setup_env(tmp_path, lib)
    env.update(FACTION_DRM_SYSFS=str(drm), FACTION_GPU_PROPS=str(rules))
    assert subprocess.run(["bash", str(SETUP), "tv"], env=env).returncode == 0
    prop = (lib / "waydroid_base.prop").read_text()
    assert "media.sf.hwaccel=0" in prop and "x.y=2" in prop and "never.this" not in prop and "nv=1" not in prop
    rules.write_text("tv 8086:16* x.y=3\n")                         # rule changed: hwaccel goes away
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    prop = (lib / "waydroid_base.prop").read_text()
    assert "media.sf.hwaccel" not in prop and "x.y=3" in prop
    (drm / "renderD128/device/vendor").write_text("0x1002\n")       # another GPU: nothing of ours left
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert "x.y" not in (lib / "waydroid_base.prop").read_text()


def test_setup_tells_the_shell_what_android_shows(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    (lib / "faction-android-top").write_text("com.stale.app\n")       # from an earlier session
    shell = ('[ "$1" = shell ] && case "$*" in '
             '*resolve-activity*) echo "priority=0 preferredOrder=0"; '
             'echo "com.google.android.apps.tv.launcherx/.home.HomeActivity";; '
             '*events*) sleep 1; echo "12-26 05:00:00.1  612  640 I wm_set_resumed_activity: '
             '[0,com.cbs.ott/com.cbs.app.Main,resumeTopActivity]"; sleep 1;; esac\n')
    init = (bindir / "waydroid").read_text().replace("exit 0\n", shell + "exit 0\n")
    (bindir / "waydroid").write_text(init)
    (lib / "waydroid.log").write_text("")
    env.update(FACTION_WAYDROID_PADS_WAIT_S="10", FACTION_WAYDROID_BOOT_STEP_S="1")
    assert subprocess.Popen(["bash", str(SETUP)], env=env).wait(timeout=10) == 0
    assert _wait_for(lambda: not (lib / "faction-android-top").exists(), 5)   # stale one gone at once
    (lib / "booted").write_text("1\n")                     # Android: sys.boot_completed=1
    home = lib / "faction-android-home"
    assert _wait_for(lambda: home.exists() and home.read_text().strip())
    assert home.read_text().strip() == "com.google.android.apps.tv.launcherx"
    top = lib / "faction-android-top"
    assert _wait_for(lambda: top.exists() and top.read_text().strip() == "com.cbs.ott")
    assert oct(top.stat().st_mode & 0o777) == "0o644"


def test_android_app_list_is_refreshed_once_android_is_ready(tmp_path):
    # Faction's Apps page lists Android apps from a list only a running Android can give.
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    tool = tmp_path / "android-apps"
    tool.write_text(f'#!/bin/bash\necho "android-apps $*" >> "{calls}"\n')
    tool.chmod(0o755)
    env.update(FACTION_ANDROID_APPS=str(tool), FACTION_ANDROID_APPS_S="1", FACTION_ANDROID_APPS_FIRST_S="0")
    assert subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20).returncode == 0
    lists = [l for l in calls.read_text().splitlines() if l == "android-apps list"]
    assert len(lists) >= 2                          # at ready, then again while Android runs


def test_android_app_list_waits_for_android(tmp_path):
    env, calls = _boot_env(tmp_path, ready=False)
    tool = tmp_path / "android-apps"
    tool.write_text(f'#!/bin/bash\necho "android-apps $*" >> "{calls}"\n')
    tool.chmod(0o755)
    env["FACTION_ANDROID_APPS"] = str(tool)
    subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20)
    assert "android-apps" not in calls.read_text()


ANDROID_APPS = FILES / "usr/libexec/faction/android-apps"
FAKE_PLATFORM = '''
import json, os
CALLS = os.environ["FAKE_CALLS"]
def _log(*a):
    with open(CALLS, "a") as f:
        f.write(" ".join(map(str, a)) + "\\n")
class _Svc:
    def getAppsInfo(self):
        L, TV = "android.intent.category.LAUNCHER", "android.intent.category.LEANBACK_LAUNCHER"
        return [{"name": "Paramount+", "packageName": "com.cbs.ott", "categories": [TV]},
                {"name": "Kodi", "packageName": "org.xbmc.kodi", "categories": [L, TV]},
                {"name": "Settings", "packageName": "com.android.tv.settings", "categories": [TV]},
                {"name": "TV home", "packageName": "com.example.home", "categories": [TV]},
                {"name": "Service", "packageName": "com.example.svc", "categories": []}]
    def setprop(self, k, v): _log("setprop", k, v)
    def launchApp(self, p): _log("launchApp", p)
    def settingsPutString(self, n, k, v): _log("settings", n, k, v)
def get_service(args):
    _log("binder", args.BINDER_DRIVER if hasattr(args, "BINDER_DRIVER") else args.config)
    return _Svc()
'''


def _fake_waydroid(tmp_path):
    tools = tmp_path / "wd/tools/interfaces"
    tools.mkdir(parents=True)
    (tmp_path / "wd/tools/__init__.py").write_text("")
    (tools / "__init__.py").write_text("")
    (tools / "IPlatform.py").write_text(FAKE_PLATFORM)
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "faction-android-home").write_text("com.example.home\n")
    calls = tmp_path / "calls"
    env = dict(os.environ, FACTION_WAYDROID_TOOLS=str(tmp_path / "wd"), FACTION_WAYDROID_LIB=str(lib),
               XDG_STATE_HOME=str(tmp_path / "state"), FAKE_CALLS=str(calls))
    return env, calls


def test_android_apps_lists_phone_and_tv_apps_without_androids_own_parts(tmp_path):
    import json
    env, calls = _fake_waydroid(tmp_path)
    r = subprocess.run([str(ANDROID_APPS), "list"], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = tmp_path / "state/faction/android-apps.json"
    apps = json.loads(out.read_text())
    assert apps == [{"package": "org.xbmc.kodi", "name": "Kodi", "tv": True},
                    {"package": "com.cbs.ott", "name": "Paramount+", "tv": True}]
    mtime = out.stat().st_mtime_ns
    r = subprocess.run([str(ANDROID_APPS), "list"], env=env, capture_output=True, text=True)
    assert "unchanged" in r.stdout and out.stat().st_mtime_ns == mtime    # no rewrite, no shell wake-up


def test_android_apps_launch_opens_the_app_full_screen(tmp_path):
    env, calls = _fake_waydroid(tmp_path)
    assert subprocess.run([str(ANDROID_APPS), "launch", "com.cbs.ott"], env=env).returncode == 0
    log = calls.read_text().splitlines()[1:]
    # Full-UI mode stays: a package in waydroid.active_apps blacked out the one cage window.
    assert log == ["setprop waydroid.active_apps Waydroid", "settings 2 policy_control null*",
                   "launchApp com.cbs.ott"]
    assert not any("com.cbs.ott" in l for l in log if l.startswith("setprop"))
    assert subprocess.run([str(ANDROID_APPS), "bogus"], env=env, capture_output=True).returncode == 2


def test_android_apps_launch_asks_again_when_the_app_did_not_come_to_front(tmp_path):
    env, calls = _fake_waydroid(tmp_path)
    lib = tmp_path / "lib"
    (lib / "faction-android-top").write_text("org.lineageos.tv.launcher\n")    # still on Android's home
    env["FACTION_ANDROID_LAUNCH_CHECK_S"] = "0.3"
    r = subprocess.run([str(ANDROID_APPS), "launch", "com.cbs.ott"], env=env, capture_output=True, text=True)
    assert r.returncode == 0
    assert calls.read_text().count("launchApp com.cbs.ott") == 2 and "asking again" in r.stderr
    # In front: asked once
    calls.write_text("")
    (lib / "faction-android-top").write_text("com.cbs.ott\n")
    subprocess.run([str(ANDROID_APPS), "launch", "com.cbs.ott"], env=env, check=True)
    assert calls.read_text().count("launchApp com.cbs.ott") == 1


def test_android_apps_refresh_redraws_like_waydroid_show_full_ui(tmp_path):
    env, calls = _fake_waydroid(tmp_path)
    (tmp_path / "wd/tools/interfaces/IStatusBarService.py").write_text(
        FAKE_PLATFORM.split("class _Svc")[0]
        + "class _Bar:\n    def expand(self): _log('expand')\n    def collapse(self): _log('collapse')\n"
        + "def get_service(args):\n    return _Bar()\n")
    r = subprocess.run([str(ANDROID_APPS), "refresh"], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    # Also puts back full-UI mode, so an Android left in per-app window mode (black) recovers
    assert [l for l in calls.read_text().splitlines() if not l.startswith("binder")] == [
        "setprop waydroid.active_apps Waydroid", "settings 2 policy_control null*", "expand", "collapse"]


def test_shipped_gpu_props_give_broadwell_the_intel_gralloc_only(tmp_path):
    rules = FILES / "usr/share/faction/waydroid/gpu-props.conf"
    for dev, flavor, want in (("0x162b", "tv", True), ("0x1616", "tv", True),
                              ("0x162b", "tablet", False), ("0x9bc4", "tv", False)):
        lib, drm = tmp_path / f"lib{dev}{flavor}", tmp_path / f"drm{dev}{flavor}"
        lib.mkdir()
        (drm / "renderD128/device").mkdir(parents=True)
        (drm / "renderD128/device/vendor").write_text("0x8086\n")
        (drm / "renderD128/device/device").write_text(dev + "\n")
        (tmp_path / f"e{dev}{flavor}").mkdir()
        env, _ = _setup_env(tmp_path / f"e{dev}{flavor}", lib)
        env.update(FACTION_DRM_SYSFS=str(drm), FACTION_GPU_PROPS=str(rules))
        assert subprocess.run(["bash", str(SETUP), flavor], env=env).returncode == 0
        prop = (lib / "waydroid_base.prop").read_text()
        assert ("ro.hardware.gralloc=minigbm_intel" in prop) is want, (dev, flavor)


def test_display_watch_also_knows_the_lazy_composer_failure(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    dead = ("E servicemanager: Could not find android.hardware.graphics.composer@2.1::IComposer/default "
            "in the VINTF manifest. No alternative instances declared")
    init = (bindir / "waydroid").read_text().replace(
        "exit 0\n", f'[ "$1" = shell ] && {{ for i in 1 2 3 4 5 6; do echo "{dead}"; done; }}; exit 0\n')
    (bindir / "waydroid").write_text(init)
    (lib / "waydroid.log").write_text("")
    env.update(FACTION_WAYDROID_PADS_WAIT_S="10", FACTION_WAYDROID_BOOT_STEP_S="1")
    assert subprocess.Popen(["bash", str(SETUP)], env=env).wait(timeout=10) == 0
    (lib / "booted").write_text("1\n")                     # Android: sys.boot_completed=1
    assert _wait_for(lambda: (lib / "faction-display-lost").exists())


def test_android_app_list_skips_a_frozen_android(tmp_path):
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    tool = tmp_path / "android-apps"
    tool.write_text(f'#!/bin/bash\necho "android-apps $*" >> "{calls}"\n')
    tool.chmod(0o755)
    run = tmp_path / "run"
    (run / "faction").mkdir(parents=True)
    (run / "faction/android-frozen").write_text("")
    env.update(FACTION_ANDROID_APPS=str(tool), FACTION_ANDROID_APPS_S="1", FACTION_ANDROID_APPS_FIRST_S="0", XDG_RUNTIME_DIR=str(run))
    assert subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20).returncode == 0
    assert "android-apps" not in calls.read_text()


def test_android_apps_launch_waits_for_a_thaw(tmp_path):
    import threading
    import time
    env, calls = _fake_waydroid(tmp_path)
    run = tmp_path / "run"
    (run / "faction").mkdir(parents=True)
    marker = run / "faction/android-frozen"
    marker.write_text("")
    env["XDG_RUNTIME_DIR"] = str(run)
    threading.Timer(0.5, marker.unlink).start()
    t = time.monotonic()
    assert subprocess.run([str(ANDROID_APPS), "launch", "com.cbs.ott"], env=env).returncode == 0
    assert time.monotonic() - t >= 0.4 and "launchApp com.cbs.ott" in calls.read_text()


def test_controller_replay_can_be_turned_off(tmp_path):
    import time
    lib, sysfs = tmp_path / "lib", tmp_path / "sys"
    lib.mkdir()
    (sysfs / "event18").mkdir(parents=True)
    (sysfs / "event18/uevent").write_text("")
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    (bindir / "udevadm").write_text('#!/bin/bash\necho ID_INPUT_JOYSTICK=1\n')
    (bindir / "udevadm").chmod(0o755)
    (lib / "booted").write_text("1\n")
    env.update(FACTION_ANDROID_PADS="0", FACTION_INPUT_SYSFS=str(sysfs), FACTION_WAYDROID_PADS_WAIT_S="5",
               FACTION_WAYDROID_BOOT_STEP_S="1")
    assert subprocess.Popen(["bash", str(SETUP)], env=env).wait(timeout=10) == 0
    assert _wait_for(lambda: (lib / "faction-android-home").exists() or "getprop" in calls.read_text(), 5)
    time.sleep(1.5)
    assert (sysfs / "event18/uevent").read_text() == ""

def test_launch_starts_waydroid_again_after_it_dies_on_a_signal(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "waydroid.log").write_text("")
    n = tmp_path / "n"
    # first run aborts (as the dbus-glib heap corruption did), the second one runs normally
    wd = (f'[ "$1" = show-full-ui ] && {{ echo x >> "{n}"; [ "$(wc -l < "{n}")" = 1 ] && kill -ABRT $$; '
          'echo "[x] Android with user 0 is ready"; }; exit 0')
    bindir, calls = _stubs(tmp_path, {"waydroid": wd, "systemctl": "exit 0", "wlr-randr": "exit 0",
                                      "cage": '[ "$1" = -- ] && shift; exec "$@"', "xwininfo": "exit 0",
                                      "xprop": "exit 0", "gdbus": "exit 0"})
    env = _env(tmp_path, bindir, DISPLAY=":0", FACTION_WAYDROID_TAG_TRIES="1", FACTION_WAYDROID_LIB=str(lib),
               FACTION_WAYDROID_BOOT_S="5", FACTION_WAYDROID_BOOT_STEP_S="1")
    assert subprocess.run(["bash", str(LAUNCH)], env=env, timeout=30).returncode == 0
    assert n.read_text().count("x") == 2
    assert "died on signal 6" in (tmp_path / "state/faction/waydroid.log").read_text()


def test_launch_does_not_retry_a_normal_exit(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    n = tmp_path / "n"
    bindir, calls = _stubs(tmp_path, {"waydroid": f'[ "$1" = show-full-ui ] && echo x >> "{n}"; exit 0',
                                      "systemctl": "exit 0", "wlr-randr": "exit 0",
                                      "cage": '[ "$1" = -- ] && shift; exec "$@"', "xwininfo": "exit 0",
                                      "xprop": "exit 0", "gdbus": "exit 0"})
    env = _env(tmp_path, bindir, DISPLAY=":0", FACTION_WAYDROID_TAG_TRIES="1", FACTION_WAYDROID_LIB=str(lib),
               FACTION_WAYDROID_BOOT_S="5", FACTION_WAYDROID_BOOT_STEP_S="1")
    subprocess.run(["bash", str(LAUNCH)], env=env, timeout=30)
    assert n.read_text().count("x") == 1


def test_one_app_starts_the_full_ui_then_opens_the_app_when_ready(tmp_path):
    # A cold `waydroid app launch` left the TV black (no show-full-ui display refresh).
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    tool = tmp_path / "android-apps"
    tool.write_text(f'#!/bin/bash\necho "android-apps $*" >> "{calls}"\n')
    tool.chmod(0o755)
    env.update(FACTION_ANDROID_APPS=str(tool), FACTION_ANDROID_APPS_FIRST_S="5")
    assert subprocess.run(["bash", str(LAUNCH), "app", "launch", "com.cbs.ott"], env=env, timeout=20).returncode == 0
    log = calls.read_text().splitlines()
    cage = [l for l in log if l.startswith("cage ")]
    assert cage and cage[0].endswith("show-full-ui")
    assert "android-apps launch com.cbs.ott" in log
    assert "opened com.cbs.ott" in (tmp_path / "state/faction/waydroid.log").read_text()


def test_one_app_keeps_androids_window_hidden_until_the_app_is_open(tmp_path):
    # Faction's "Opening Paramount+..." stays up through Android's boot screen: the cage window is
    # only tagged for gamescope (via _NET_WM_PID) after the app was opened.
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    stub = tmp_path / "bin"
    (stub / "xwininfo").write_text(f'#!/bin/bash\necho "xwininfo $*" >> "{calls}"\n{XWININFO}\n')
    tool = tmp_path / "android-apps"
    # The app comes to the front a moment after it is asked for (waydroid-setup's top-app file).
    tool.write_text(f'#!/bin/bash\necho "android-apps $*" >> "{calls}"\n'
                    f'[ "$1" = launch ] && (sleep 0.6; echo "$2" > "$FACTION_WAYDROID_LIB/faction-android-top") &\n')
    tool.chmod(0o755)
    env.update(FACTION_ANDROID_APPS=str(tool), FACTION_ANDROID_APPS_FIRST_S="5", FACTION_WAYDROID_TAG_TRIES="5",
               FACTION_ANDROID_HIDE_BOOT="1")
    (Path(env["FACTION_WAYDROID_LIB"]) / "faction-android-top").write_text("org.lineageos.tv.launcher\n")
    assert subprocess.run(["bash", str(LAUNCH), "app", "launch", "com.cbs.ott"], env=env, timeout=20).returncode == 0
    log = [l for l in calls.read_text().splitlines() if l.startswith(("android-apps launch", "xprop"))]
    assert log[0] == "android-apps launch com.cbs.ott" and log[1].startswith("xprop -id 0x400003")
    assert "com.cbs.ott on screen" in (tmp_path / "state/faction/waydroid.log").read_text()


def test_full_android_ui_is_shown_at_once(tmp_path):
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    stub = tmp_path / "bin"
    (stub / "xwininfo").write_text(f'#!/bin/bash\n{XWININFO}\n')
    env.update(FACTION_WAYDROID_TAG_TRIES="5", FACTION_ANDROID_APPS=str(tmp_path / "none"))
    assert subprocess.run(["bash", str(LAUNCH)], env=env, timeout=20).returncode == 0
    lines = (tmp_path / "state/faction/waydroid.log").read_text()
    assert lines.index("tagged cage window") < lines.index("android booted")


def test_home_follows_a_launcher_changed_while_android_runs(tmp_path):
    # Waydroid options > Google TV mode swaps the launcher without restarting Android.
    lib = tmp_path / "lib"
    lib.mkdir()
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    launcher = lib / "launcher"
    launcher.write_text("org.lineageos.catapult/.MainActivity\n")
    shell = ('[ "$1" = shell ] && case "$*" in '
             f'*resolve-activity*) cat "{launcher}";; '
             '*events*) sleep 2; echo "x I wm_set_resumed_activity: '
             '[0,com.google.android.apps.tv.launcherx/.home.HomeActivity,resumeTopActivity]"; sleep 2;; esac\n')
    init = (bindir / "waydroid").read_text().replace("exit 0\n", shell + "exit 0\n")
    (bindir / "waydroid").write_text(init)
    (lib / "booted").write_text("1\n")
    env.update(FACTION_WAYDROID_PADS_WAIT_S="10", FACTION_WAYDROID_BOOT_STEP_S="1")
    assert subprocess.Popen(["bash", str(SETUP)], env=env).wait(timeout=10) == 0
    home, top = lib / "faction-android-home", lib / "faction-android-top"
    assert _wait_for(lambda: home.exists() and home.read_text().strip() == "org.lineageos.catapult")
    launcher.write_text("com.google.android.apps.tv.launcherx/.home.HomeActivity\n")   # switched
    assert _wait_for(lambda: top.exists() and "launcherx" in top.read_text())
    assert home.read_text().strip() == "com.google.android.apps.tv.launcherx"


# ---- TV banners read from installed APKs (android-apps)
import struct
import zipfile


def _pool(strings):
    data, offs = b"", []
    for s in strings:
        e = s.encode()
        offs.append(len(data))
        data += bytes([len(s), len(e)]) + e + b"\0"
    data += b"\0" * (-len(data) % 4)
    hdr = 28
    start = hdr + 4 * len(strings)
    body = b"".join(struct.pack("<I", o) for o in offs) + data
    return struct.pack("<HHIIIIII", 1, hdr, hdr + len(body), len(strings), 0, 0x100, start, 0) + body


def _axml(package, banner_on="application", banner=0x7F010000):
    strings = ["banner", "package", "manifest", "application", package]
    pool = _pool(strings)
    resmap = struct.pack("<HHI", 0x0180, 8, 12) + struct.pack("<I", 0x010103F2)

    def elem(name, attrs):
        body = struct.pack("<iIHHHHHH", -1, name, 20, 20, len(attrs), 0, 0, 0)
        for aname, raw, dtype, data in attrs:
            body += struct.pack("<iIiHBBI", -1, aname, raw, 8, 0, dtype, data)
        return struct.pack("<HHIIi", 0x0102, 16, 16 + len(body), 1, -1) + body
    chunks = pool + resmap + elem(2, [(1, 4, 0x03, 4)])
    chunks += elem(3, [(0, -1, 0x01, banner)] if banner_on == "application" else [])
    return struct.pack("<HHI", 3, 8, 8 + len(chunks)) + chunks


def _arsc(files):
    """files: [(density, path)] for resource 0x7f010000."""
    pool = _pool([p for _, p in files])
    pkg_body = b""
    for i, (dens, _) in enumerate(files):
        cfg = struct.pack("<IHHHHBBH", 64, 0, 0, 0, 0, 0, 0, dens).ljust(64, b"\0")
        entry = struct.pack("<HHI", 8, 0, 0) + struct.pack("<HBBI", 8, 0, 0x03, i)
        hdr = 20 + len(cfg)
        body = struct.pack("<I", 0) + entry
        pkg_body += struct.pack("<HHIBBHII", 0x0201, hdr, hdr + len(body), 1, 0, 0, 1, hdr + 4) + cfg + body
    pkg_hdr = struct.pack("<HHII", 0x0200, 288, 288 + len(pkg_body), 0x7F) + b"\0" * 256 + b"\0" * 20
    pkg = pkg_hdr + pkg_body
    return struct.pack("<HHII", 2, 12, 12 + len(pool) + len(pkg), 1) + pool + pkg


def _apk(path, package, files, banner=True, pictures=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", _axml(package, "application" if banner else "none"))
        z.writestr("resources.arsc", _arsc(files))
        for name, data in pictures:
            z.writestr(name, data)


def _helper():
    from importlib.machinery import SourceFileLoader
    import types
    loader = SourceFileLoader("android_apps_helper", str(ANDROID_APPS))
    mod = types.ModuleType(loader.name)
    loader.exec_module(mod)
    return mod


def test_banner_comes_from_the_sharpest_bitmap_in_the_installed_apk(tmp_path):
    m = _helper()
    data = tmp_path / "data"
    files = [(160, "res/a.png"), (320, "res/b.png"), (0xFFFF, "res/c.xml")]
    base = data / "app/~~x1/com.cbs.ott-y2/base.apk"
    _apk(base, "com.cbs.ott", files, pictures=[("res/a.png", b"mdpi")])
    # Play installs keep density bitmaps in split APKs next to base.apk
    with zipfile.ZipFile(base.parent / "split_config.xhdpi.apk", "w") as z:
        z.writestr("res/b.png", b"xhdpi")
    _apk(data / "app/~~x3/com.phone.app-z/base.apk", "com.phone.app", files, banner=False)
    out = tmp_path / "banners"
    (out).mkdir()
    (out / "com.gone.app.png").write_bytes(b"old")
    apps = [{"package": "com.cbs.ott", "name": "Paramount+"}, {"package": "com.phone.app", "name": "Phone"},
            {"package": "com.not.found", "name": "Elsewhere"}]
    assert m.save_banners(apps, data, out) == 1
    assert apps[0]["banner"] == str(out / "com.cbs.ott.png") and (out / "com.cbs.ott.png").read_bytes() == b"xhdpi"
    assert "banner" not in apps[1] and "banner" not in apps[2]
    assert not (out / "com.gone.app.png").exists()          # uninstalled: its banner goes
    assert (out / "com.phone.app.none").exists()            # no banner: not parsed again
    assert m.save_banners([dict(a) for a in apps], data, out) == 0


def test_banner_from_xml_only_is_skipped(tmp_path):
    m = _helper()
    apk = tmp_path / "base.apk"
    _apk(apk, "com.vector.app", [(0xFFFF, "res/v.xml")])
    assert m.manifest_info(zipfile.ZipFile(apk).read("AndroidManifest.xml")) == ("com.vector.app", 0x7F010000)
    assert m.apk_banner([apk]) == ("", b"")


def test_one_entry_from_home_opens_through_android_recs_when_ready(tmp_path):
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    for name in ("android-apps", "android-recs"):
        tool = tmp_path / name
        tool.write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\n')
        tool.chmod(0o755)
    env.update(FACTION_ANDROID_APPS=str(tmp_path / "android-apps"), FACTION_ANDROID_APPS_FIRST_S="5",
               FACTION_ANDROID_RECS_TOOL=str(tmp_path / "android-recs"))
    r = subprocess.run(["bash", str(LAUNCH), "app", "open", "tv.twitch.android.app", "android:w12"],
                       env=env, timeout=20)
    assert r.returncode == 0
    log = calls.read_text().splitlines()
    assert "android-recs open android:w12 tv.twitch.android.app" in log
    assert "android-apps launch tv.twitch.android.app" not in log


def test_an_entry_that_cant_be_opened_falls_back_to_its_app(tmp_path):
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    (tmp_path / "android-apps").write_text(f'#!/bin/bash\necho "android-apps $*" >> "{calls}"\n')
    (tmp_path / "android-recs").write_text("#!/bin/bash\nexit 1\n")
    for name in ("android-apps", "android-recs"):
        (tmp_path / name).chmod(0o755)
    env.update(FACTION_ANDROID_APPS=str(tmp_path / "android-apps"), FACTION_ANDROID_APPS_FIRST_S="5",
               FACTION_ANDROID_RECS_TOOL=str(tmp_path / "android-recs"))
    subprocess.run(["bash", str(LAUNCH), "app", "open", "com.cbs.ott", "android:p3"], env=env, timeout=20)
    assert "android-apps launch com.cbs.ott" in calls.read_text().splitlines()


def test_one_app_shows_androids_boot_when_hiding_is_off(tmp_path):
    env, calls = _boot_env(tmp_path, ready=True, cage="sleep 3")
    (tmp_path / "bin/xwininfo").write_text(f'#!/bin/bash\n{XWININFO}\n')
    tool = tmp_path / "android-apps"
    tool.write_text("#!/bin/bash\n")
    tool.chmod(0o755)
    env.update(FACTION_ANDROID_APPS=str(tool), FACTION_ANDROID_APPS_FIRST_S="5", FACTION_WAYDROID_TAG_TRIES="5",
               FACTION_ANDROID_HIDE_BOOT="0")
    assert subprocess.run(["bash", str(LAUNCH), "app", "launch", "com.cbs.ott"], env=env, timeout=20).returncode == 0
    lines = (tmp_path / "state/faction/waydroid.log").read_text()
    assert lines.index("tagged cage window") < lines.index("android booted")


def test_android_recs_control_requests_are_narrow(tmp_path):
    from importlib.machinery import SourceFileLoader
    import types
    loader = SourceFileLoader("android_recs_helper", str(FILES / "usr/libexec/faction/android-recs"))
    m = types.ModuleType(loader.name)
    loader.exec_module(m)
    assert m.control("home")[-1] == "android.intent.category.HOME"
    assert m.control("stop:com.cbs.ott") == ["am", "force-stop", "com.cbs.ott"]
    for bad in ("stop:android", "stop:com.android.systemui", "stop:x; reboot", "stop:", "stop:com..x", "reboot"):
        assert m.control(bad) is None, bad


def _run_slim(tmp_path, rules, enabled, slim="1"):
    """Run waydroid-setup's slim() alone against a fake Android whose enabled packages are a file."""
    import re as _re
    body = _re.search(r"^slim\(\) \{.*?^\}\n", SETUP.read_text(), _re.S | _re.M).group(0)
    lib = tmp_path / "lib"
    lib.mkdir(exist_ok=True)
    (lib / "faction-flavor").write_text("tv\n")
    en = tmp_path / "enabled"
    if not en.exists():
        en.write_text("".join(p + "\n" for p in enabled))
    conf = tmp_path / "slim.conf"
    conf.write_text(rules)
    bindir = tmp_path / "slimbin"
    bindir.mkdir(exist_ok=True)
    (bindir / "waydroid").write_text(
        f'#!/bin/bash\nshift 3; case "$1 $2" in '
        f'"list packages") grep -qx "$4" "{en}" && echo "package:$4";; '
        f'"disable-user --user") grep -vx "$4" "{en}" > "{en}.n"; mv "{en}.n" "{en}";; '
        f'"enable "*) echo "$2" >> "{en}";; esac; exit 0\n')
    (bindir / "waydroid").chmod(0o755)
    script = f'PATH="{bindir}:$PATH"; LIB="{lib}"; MARK="$LIB/faction-flavor"; FACTION_SLIM_CONF="{conf}"; ' \
             f'FACTION_ANDROID_SLIM={slim}\n' + body + "slim\n"
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return set(en.read_text().split()), set((lib / "faction-slimmed").read_text().split())


def test_slim_switches_listed_android_parts_off_and_back_on(tmp_path):
    rules = ("# comment\ntv com.google.android.katniss\ntablet com.only.tablet\n* com.google.android.apps.mediashell\n"
             "tv not-a-package;rm\ntv com.not.installed\n")
    apps = ["com.google.android.katniss", "com.google.android.apps.mediashell", "com.android.vending", "com.cbs.ott"]
    enabled, slimmed = _run_slim(tmp_path, rules, apps)
    assert enabled == {"com.android.vending", "com.cbs.ott"}          # Play Store and apps untouched
    assert slimmed == {"com.google.android.katniss", "com.google.android.apps.mediashell"}
    enabled, slimmed = _run_slim(tmp_path, rules, apps)                # next start: still off, still ours
    assert slimmed == {"com.google.android.katniss", "com.google.android.apps.mediashell"}
    enabled, slimmed = _run_slim(tmp_path, "tv com.google.android.katniss\n", apps)   # line removed
    assert "com.google.android.apps.mediashell" in enabled and slimmed == {"com.google.android.katniss"}
    enabled, slimmed = _run_slim(tmp_path, "tv com.google.android.katniss\n", apps, slim="0")   # turned off
    assert "com.google.android.katniss" in enabled and slimmed == set()


def test_slim_conf_never_lists_play_store_or_services():
    conf = (FILES / "usr/share/faction/waydroid/slim.conf").read_text()
    pkgs = [l.split()[1] for l in conf.splitlines() if l.strip() and not l.startswith("#")]
    assert pkgs and not {"com.android.vending", "com.google.android.gms", "com.google.android.gsf"} & set(pkgs)


_CODECS = """<MediaCodecs>
    <Decoders>
        <MediaCodec name="c2.ffmpeg.av1.decoder"   type="video/av01">
            <Limit name="size" min="2x2" max="2048x2048" />
        </MediaCodec>
        <MediaCodec name="c2.ffmpeg.h264.decoder"   type="video/avc">
            <Limit name="size" min="2x2" max="4096x4096" />
        </MediaCodec>
        <MediaCodec name="c2.ffmpeg.vp9.decoder" type="video/x-vnd.on2.vp9" />
    </Decoders>
</MediaCodecs>
"""


def test_gpu_rule_hides_codecs_through_the_vendor_overlay_and_undoes_it(tmp_path):
    import xml.dom.minidom
    lib, drm, src = tmp_path / "lib", tmp_path / "drm", tmp_path / "src"
    (lib / "images").mkdir(parents=True)
    (lib / "images/vendor.img").write_text("img")
    src.mkdir()
    (src / "media_codecs_ffmpeg_c2.xml").write_text(_CODECS)
    (drm / "renderD128/device").mkdir(parents=True)
    (drm / "renderD128/device/vendor").write_text("0x8086\n")
    (drm / "renderD128/device/device").write_text("0x162b\n")
    rules = tmp_path / "gpu-props.conf"
    rules.write_text("tv 8086:16* a.b=1 faction.hide_codecs=c2.ffmpeg.av1.decoder,c2.ffmpeg.vp9.decoder\n")
    env, calls = _setup_env(tmp_path, lib)
    bindir = Path(env["PATH"].split(":")[0])
    # debugfs -R "dump /etc/<f> <dest>" <img>: hand out the fixture, if there is one
    (bindir / "debugfs").write_text(f'#!/bin/bash\nset -- $2\nf=${{2#/etc/}}; [ -f "{src}/$f" ] && cp "{src}/$f" "$3"; exit 0\n')
    (bindir / "debugfs").chmod(0o755)
    env.update(FACTION_DRM_SYSFS=str(drm), FACTION_GPU_PROPS=str(rules))
    assert subprocess.run(["bash", str(SETUP), "tv"], env=env).returncode == 0
    out = lib / "overlay/vendor/etc/media_codecs_ffmpeg_c2.xml"
    text = out.read_text()
    assert "h264" in text and "av1" not in text and "vp9" not in text
    xml.dom.minidom.parseString(text)                                   # still valid XML
    assert not (lib / "overlay/vendor/etc/media_codecs_google_c2_video.xml").exists()   # not in image
    prop = (lib / "waydroid_base.prop").read_text()
    assert "a.b=1" in prop and "hide_codecs" not in prop                # not a prop
    rules.write_text("tv 8086:16* a.b=1\n")                             # rule dropped: overlay goes
    assert subprocess.run(["bash", str(SETUP)], env=env).returncode == 0
    assert not out.exists()
