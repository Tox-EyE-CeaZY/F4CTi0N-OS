import json

import pytest

from conftest import spin


def test_tier_precedence(tmp_path):
    from faction_shell import tier
    cmd = tmp_path / "cmdline"
    cmd.write_text("quiet faction.tier=lite splash")
    etc = tmp_path / "etc-tier"
    rd = tmp_path / "run"
    rd.mkdir()
    assert tier.detect(None, env={}, runtime_dir=rd, etc=etc, cmdline=cmd) == "lite"
    etc.write_text("full\n")
    assert tier.detect(None, env={}, runtime_dir=rd, etc=etc, cmdline=cmd) == "full"
    (rd / "tier").write_text("lite")
    assert tier.detect(None, env={}, runtime_dir=rd, etc=etc, cmdline=cmd) == "lite"
    assert tier.detect(None, env={"FACTION_TIER": "full"}, runtime_dir=rd, etc=etc, cmdline=cmd) == "full"
    assert tier.detect("lite", env={"FACTION_TIER": "full"}, runtime_dir=rd, etc=etc, cmdline=cmd) == "lite"
    assert tier.detect("bogus", env={}, runtime_dir=tmp_path / "x", etc=tmp_path / "y", cmdline=tmp_path / "z") == "full"


def test_passkey_normalize():
    from faction_shell.profiles import normalize_passkey
    assert normalize_passkey(["A", "b", "x", "Y", "lb", "up"]) == "a b x y lb up"
    assert normalize_passkey(list("123456")) == "1 2 3 4 5 6"
    with pytest.raises(ValueError):
        normalize_passkey(["a", "b"])
    with pytest.raises(ValueError):
        normalize_passkey(["a", "b", "x", "y", "lb", "start"])


def test_normalize_source(tmp_path):
    from faction_shell.backend import normalize_source
    f = tmp_path / "My App.faction"
    f.write_text("x")
    assert normalize_source("file://" + str(f).replace(" ", "%20")) == str(f)
    assert normalize_source(str(f)) == str(f)
    assert normalize_source("https://github.com/a/b") == "https://github.com/a/b"


def test_safe_mode(tmp_path):
    from faction_shell.profiles import safe_mode_requested
    cmd = tmp_path / "cmdline"
    cmd.write_text("quiet")
    assert not safe_mode_requested(env={}, cmdline=cmd, state_dir=tmp_path)
    assert safe_mode_requested(env={"FACTION_SAFE_MODE": "1"}, cmdline=cmd, state_dir=tmp_path)
    cmd.write_text("quiet faction.safe=1")
    assert safe_mode_requested(env={}, cmdline=cmd, state_dir=tmp_path)
    cmd.write_text("quiet")
    (tmp_path / "safe-mode").write_text("1")
    assert safe_mode_requested(env={}, cmdline=cmd, state_dir=tmp_path)


def test_changelog_unseen(qapp, tmp_path):
    from faction_shell.profiles import Changelog

    class S:
        def __init__(self, v): self.v = v
        def get(self, k): return self.v.get(k)
    share = tmp_path / "share"
    share.mkdir()
    entries = [{"version": "1.2", "items": []}, {"version": "1.1", "items": []}, {"version": "1.0", "items": []}]
    (share / "changelog.json").write_text(json.dumps(entries))
    state = tmp_path / "state"
    c = Changelog(S({}), use_mock=False, share=share, var=tmp_path, state_dir=state)
    assert c.unseen == []                      # first run: nothing to announce
    state.mkdir()
    (state / "seen-version").write_text("1.0\n")
    assert [e["version"] for e in c.unseen] == ["1.2", "1.1"]
    c.markSeen()
    assert c.unseen == []
    (state / "seen-version").write_text("1.0\n")
    off = Changelog(S({"updates.show_changelog": False}), use_mock=False, share=share, var=tmp_path, state_dir=state)
    assert off.unseen == []


def make_shell(tmp_path, tier="full", greeter=False):
    from faction_shell.bus import Bus
    from faction_shell.providers import Providers
    from faction_shell.backend import Shell
    bus = Bus(mock=True, connect=False)
    return Shell(bus, tier, True, Providers(use_mock=True), pins_file=tmp_path / "pins.json", greeter=greeter)


def test_home_rows_and_pins(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh.start()
    assert spin(qapp, until=lambda: any(r["id"] == "games" for r in sh.home))
    ids = [r["id"] for r in sh.home]
    assert ids[0] == "jf-continue" and "apps" in ids and "usb" in ids
    sh.apps.pin("com.netflix.web")
    spin(qapp)
    apps_row = next(r for r in sh.home if r["id"] == "apps")
    assert apps_row["items"][-1]["id"] == "com.netflix.web"
    sh.apps.movePin("com.netflix.web", -1)
    assert json.loads((tmp_path / "pins.json").read_text())["pins"][-2] == "com.netflix.web"


def test_lite_tier_hides_games(qapp, tmp_path):
    sh = make_shell(tmp_path, tier="lite")
    sh.start()
    spin(qapp, 400)
    assert not any(r["id"] == "games" for r in sh.home)
    assert not any(a["id"] in ("faction.steam", "faction.android") for a in sh.apps.apps)


def test_install_prompt_dedupe_and_risk(qapp, tmp_path):
    sh = make_shell(tmp_path)
    p = sh.prompts
    f = tmp_path / "glass-theme.faction"
    f.write_text("x")
    # mediad and the browser report the same file in two forms
    sh.bus.factionSignal.emit("Media", "PackageFound", [str(f), "usb"])
    sh.bus.factionSignal.emit("Downloads", "PackageFound", ["file://" + str(f), "downloads"])
    assert spin(qapp, until=lambda: bool(p.current))
    assert p.current["kind"] == "install" and p.current["risk"] == "unsafe"
    assert len(p._queue) == 0
    p.answer("Install")
    assert spin(qapp, until=lambda: not p.jobs and any(a["name"] == "Glass Theme" for a in sh.apps.apps), timeout=4000)


def test_shell_prompt_browser_shape(qapp, tmp_path):
    sh = make_shell(tmp_path)
    got = []
    sh.prompt(json.dumps({"kind": "generic", "title": "Allow?", "accept": "Allow", "cancel": "Deny"}), got.append)
    assert spin(qapp, until=lambda: bool(sh.prompts.current))
    assert sh.prompts.current["options"] == ["Allow", "Deny"]
    sh.prompts.answer("Allow")
    assert json.loads(got[0]) == {"accepted": True, "choice": "Allow"}
    f = tmp_path / "x.faction"
    f.write_text("x")
    sh.prompt(json.dumps({"kind": "install", "title": "Install?", "path": str(f)}), got.append)
    assert spin(qapp, until=lambda: sh.prompts.current.get("kind") == "install", timeout=1500)
    sh.prompts.answer("Not now")
    assert json.loads(got[1])["accepted"] is False
    # same file again -> duplicate, answered immediately
    sh.prompt(json.dumps({"kind": "install", "path": str(f)}), got.append)
    assert json.loads(got[2]).get("duplicate") is True


def test_osk_external_injects_text(qapp, tmp_path):
    sh = make_shell(tmp_path)
    calls = []
    sh.bus.call = lambda comp, member, *a, cb=None: calls.append((comp, member, a))
    sh.osk.show_external(json.dumps({"hint": "Search", "mode": "search"}))
    assert sh.osk.open and sh.osk.mode == "search"
    sh.osk.finish("cats", True)
    assert ("Input", "InjectText", ("cats",)) in calls
    assert not sh.osk.open


def test_pairing_passkey_and_overlay(qapp, tmp_path):
    sh = make_shell(tmp_path)
    reasons = []
    sh.devices.overlayRequested.connect(reasons.append)
    sh.bus.factionSignal.emit("Pairing", "StateChanged", [json.dumps({"state": "seeking", "reason": "boot", "candidates": []})])
    sh.bus.factionSignal.emit("Pairing", "PasskeyRequested", ["AA", "K380", "123456"])
    spin(qapp)
    assert reasons[0] == "boot"
    assert sh.devices.passkey["code"] == "123456"
    sh.bus.factionSignal.emit("Pairing", "Paired", ["AA", "K380", "keyboard"])
    spin(qapp)
    assert sh.devices.passkey == {}


def test_who_is_this_and_guide(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh.profiles.refresh()
    spin(qapp, until=lambda: len(sh.profiles.profiles) == 2)
    who, offers = [], []
    sh.profiles.whoIsThis.connect(lambda d, n: who.append(d))
    sh.profiles.switchOffer.connect(offers.append)
    devs = [{"id": "bt:xbox", "kind": "gamepad", "name": "Xbox"}]
    sh.bus.factionSignal.emit("Input", "DevicesChanged", [json.dumps(devs)])
    sh.bus.factionSignal.emit("Input", "DevicesChanged", [json.dumps(devs + [{"id": "bt:ds", "kind": "gamepad", "name": "DS"}])])
    spin(qapp)
    assert who == ["bt:ds"]
    sh.profiles._active = "p2"
    sh.bus.factionSignal.emit("Input", "Action", ["home", "bt:xbox"])   # linked to p1
    spin(qapp)
    assert offers == ["p1"]


def test_mode_switch_actions(qapp, tmp_path):
    sh = make_shell(tmp_path)
    opened, quick, remote = [], [], []
    sh.modes.openRequested.connect(lambda over: opened.append(over))
    sh.modes.quickMenuRequested.connect(lambda over: quick.append(over))
    sh.remoteAction.connect(lambda a, d: remote.append(a))
    sh.bus.factionSignal.emit("Input", "Action", ["mode_switch", "bt:xbox"])
    assert spin(qapp, until=lambda: opened)
    sh.bus.factionSignal.emit("Input", "Action", ["quick_menu", "bt:xbox"])
    assert spin(qapp, until=lambda: quick)
    assert remote == []                     # signal-only: nothing leaks into the normal remote path
    tiles = {t["id"]: t for t in sh.modes.tiles}
    assert set(tiles) == {"tv", "steam", "desktop", "terminal", "claude"} and tiles["tv"]["current"]


def test_steam_tile_rules(qapp, tmp_path):
    sh = make_shell(tmp_path)               # mock, full tier
    sh.modes.refresh()
    assert spin(qapp, until=lambda: next(t for t in sh.modes.tiles if t["id"] == "steam")["enabled"])
    sh.modes._steam = {"ok": False, "reason": "Steam isn't installed"}
    sh.modes._rebuild()
    st = next(t for t in sh.modes.tiles if t["id"] == "steam")
    assert not st["enabled"] and st["reason"] == "Steam isn't installed"
    toasts = []
    sh.modes.toast.connect(lambda *a: toasts.append(a))
    sh.modes._steam = {"ok": False, "reason": "Steam isn't installed"}
    sh.modes._go_steam()
    assert toasts and toasts[-1][0] == "Steam unavailable"


def test_steam_tile_lite_tier(qapp, tmp_path):
    sh = make_shell(tmp_path, tier="lite")
    sh.modes._steam = {"ok": True, "reason": ""}
    sh.modes._rebuild()
    st = next(t for t in sh.modes.tiles if t["id"] == "steam")
    assert not st["enabled"] and "full tier" in st["reason"]


def test_direct_switch_desktop_and_tv(qapp, tmp_path):
    sh = make_shell(tmp_path)
    calls, nav = [], []
    sh.switchToDesktop = lambda: calls.append("desktop")
    sh.navigate.connect(nav.append)
    sh.bus.factionSignal.emit("Input", "Action", ["switch:desktop", "x"])
    spin(qapp)
    assert calls == ["desktop"]
    sh.modes._current = "steam"
    sh.bus.factionSignal.emit("Input", "Action", ["switch:tv", "x"])
    spin(qapp)
    assert sh.modes.current == "tv" and nav == ["home"]


def test_greeter_ignores_mode_switch(qapp, tmp_path):
    sh = make_shell(tmp_path, greeter=True)
    opened = []
    sh.modes.openRequested.connect(lambda over: opened.append(1))
    sh.bus.factionSignal.emit("Input", "Action", ["mode_switch", "x"])
    spin(qapp)
    assert not opened


def test_remap_rows(qapp, tmp_path):
    from faction_shell.backend import build_remap_rows
    cat = [{"action": "select", "label": "Select"}, {"action": "mode_switch", "label": "Mode switcher"},
           {"action": "home", "label": "Home"}]
    b = {"keys": {"BTN_SOUTH": "select", "BTN_MODE": "home"}, "scancodes": {},
         "hold": {"home": {"ms": 700, "action": "mode_switch"}},
         "learned": {"keys": {"BTN_SOUTH": None, "BTN_WEST": "select"}}}
    rows = {r["action"]: r for r in build_remap_rows(cat, b, [{"action": "launch:netflix", "label": "Open Netflix"}])}
    assert rows["select"]["buttons"] == "X"             # learned override replaced A
    assert rows["home"]["buttons"] == "Guide"
    assert rows["mode_switch"]["buttons"].startswith("hold") and rows["mode_switch"]["system"]
    assert rows["launch:netflix"]["buttons"] == ""


def test_remap_load_and_unbound(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh.devices.refresh()
    spin(qapp, until=lambda: sh.devices.devices)
    sh.devices.loadRemap("bt:xbox")
    assert spin(qapp, until=lambda: sh.devices.remap.get("rows"))
    assert sh.devices.remap["name"].startswith("Xbox")
    seen = []
    sh.devices.unbound.connect(lambda i, c, n: seen.append((i, c, n)))
    sh.bus.factionSignal.emit("Input", "Unbound", ["bt:xbox", "BTN_TL"])
    spin(qapp)
    assert seen and seen[0][0] == "bt:xbox"


def test_remap_keeps_rows_and_parses_hold_and_sweep(qapp, tmp_path):
    from faction_shell.backend import parse_learned_code, sweep_steps
    assert parse_learned_code("hold:KEY_PROG1") == ("KEY_PROG1", True)
    assert parse_learned_code("scan:0x1e") == ("scan:0x1e", False)
    steps = sweep_steps([{"action": "home", "label": "Home"}, {"action": "up", "label": "Up"},
                         {"action": "launch:x", "label": "Open X"}])
    assert [s["action"] for s in steps] == ["up", "home"]
    sh = make_shell(tmp_path)
    sh.devices.refresh()
    spin(qapp, until=lambda: sh.devices.devices)
    sh.devices.loadRemap("bt:siri")
    assert spin(qapp, until=lambda: sh.devices.remap.get("rows") and not sh.devices.remap.get("loading"))
    assert sh.devices.remap["sweep"][0]["action"] == "up"
    states = []
    sh.devices.remapChanged.connect(lambda: states.append(len(sh.devices.remap.get("rows") or [])))
    got = []
    sh.devices.learned.connect(lambda *a: got.append(a))
    skipped = []
    sh.devices.learnSkipped.connect(lambda *a: skipped.append(a))
    sh.bus.factionSignal.emit("Input", "Learned", ["quick_menu", "bt:siri", "hold:KEY_PROG1"])
    spin(qapp, until=lambda: len(states) >= 2)
    assert got == [("quick_menu", "bt:siri", "KEY_PROG1", True)] and sh.devices.learn["hold"]
    assert 0 not in states                       # the list never empties while it reloads
    sh.bus.factionSignal.emit("Input", "LearnSkipped", ["down", "bt:siri", "KEY_UP"])
    spin(qapp)
    assert skipped == [("down", "bt:siri", "KEY_UP")]


def test_volume_problem_notice_and_badge(qapp, tmp_path):
    sh = make_shell(tmp_path)
    shown = []
    sh.prompts.currentChanged.connect(lambda: shown.append(dict(sh.prompts.current)))
    p = {"kind": "ntfs_dirty", "title": "Drive opened read-only", "body": "Shut Windows down fully.",
         "volume_id": "usb-windows", "label": "WINDOWS_USB", "fstype": "ntfs"}
    sh.bus.factionSignal.emit("Media", "VolumeProblem", [json.dumps(p)])
    sh.bus.factionSignal.emit("Media", "VolumeProblem", [json.dumps(p)])     # same problem: one notice
    assert spin(qapp, until=lambda: shown)
    assert shown[0]["title"] == "Drive opened read-only" and shown[0]["options"] == ["Close"]
    assert len(sh.prompts._queue) == 0
    sh.media.refresh()
    assert spin(qapp, until=lambda: any(v.get("read_only") for v in sh.media.volumes))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def power_shell(tmp_path, monkeypatch, tier="full"):
    from faction_shell import backend
    ran = []
    monkeypatch.setattr(backend, "_run", lambda argv: ran.append(argv) or True)
    monkeypatch.setattr(backend, "settings_store", None)      # keep settings in memory, never on disk
    sh = make_shell(tmp_path, tier=tier)
    clk = Clock()
    sh.power_._clock = clk
    sh.power_._last_input = sh.power_._last_active = clk.t
    sh.power_._entered = clk.t - 100
    return sh, clk, ran


def test_power_action_screen_off_and_wake_swallowed(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    pa = []
    sh.remoteAction.connect(lambda a, d: pa.append(a))
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])
    spin(qapp)
    assert sh.power_.screenOff and ["wlopm", "--off", "*"] in ran
    sh.bus.factionSignal.emit("Input", "Action", ["select", "bt:onn"])      # bounce right after: ignored
    spin(qapp)
    assert sh.power_.screenOff
    clk.t += 5
    sh.bus.factionSignal.emit("Input", "Action", ["select", "bt:onn"])      # any button wakes
    spin(qapp)
    assert not sh.power_.screenOff and ["wlopm", "--on", "*"] in ran
    assert "select" not in pa and "power" not in pa                       # the wake press never reaches the UI


def test_power_suspend_mode(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    calls = []
    sh.power = lambda what: calls.append(what)
    sh.power_.setSleepMode("suspend")
    assert sh.power_.sleepMode == "suspend"
    sh.power_.sleep()
    assert calls == ["suspend"] and not sh.power_.screenOff


def test_power_idle_timeout(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    assert sh.power_.idleMinutes == 30
    sh.power_.checkIdle()
    spin(qapp)
    assert not sh.power_.screenOff
    clk.t += 31 * 60
    sh.modes._current = "steam"                  # Steam/game up: never idle out
    sh.power_.checkIdle(); spin(qapp)
    assert not sh.power_.screenOff
    sh.modes._current = "tv"
    sh.power_.setIdleMinutes(0)                  # Never
    sh.power_.checkIdle(); spin(qapp)
    assert not sh.power_.screenOff
    sh.power_.setIdleMinutes(30)
    sh.power_.checkIdle()
    assert spin(qapp, until=lambda: sh.power_.screenOff)


def test_power_idle_never_while_playing(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    clk.t += 31 * 60
    sh.modes._current = "tv"
    monkeypatch.setattr(type(sh.player), "playing", property(lambda s: True))
    sh.power_.checkIdle(); spin(qapp)
    assert not sh.power_.screenOff
    monkeypatch.setattr(type(sh.player), "playing", property(lambda s: False))
    clk.t += 31 * 60
    sh.power_.checkIdle()
    assert spin(qapp, until=lambda: sh.power_.screenOff)


def test_inhibitor_detection():
    from faction_shell.backend import inhibited
    assert inhibited([[["idle:sleep", "mpv", "Playing video", "block", 1000, 42]]])
    assert not inhibited([[["sleep", "upower", "x", "delay", 0, 1]]])
    assert not inhibited(None)


def test_input_watcher_swallows_wake_press(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from faction_shell.backend import InputWatcher
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    w = InputWatcher(sh.power_)
    press = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
    rel = QKeyEvent(QEvent.KeyRelease, Qt.Key_Return, Qt.NoModifier)
    assert not w.eventFilter(None, press)                                 # screen on: normal
    sh.power_.enterScreenOff()
    clk.t += 5
    assert w.eventFilter(None, press) and not sh.power_.screenOff         # wakes, press eaten
    assert w.eventFilter(None, rel)                                       # release eaten too
    assert sh.power_.welcoming                                            # Welcome back waits for OK
    clk.t += 1
    assert w.eventFilter(None, press) and not sh.power_.welcoming         # OK continues, press eaten
    spin(qapp, until=lambda: not sh.power_.swallowing, timeout=1500)
    assert not w.eventFilter(None, press)
    pk = QKeyEvent(QEvent.KeyPress, Qt.Key_PowerOff, Qt.NoModifier)
    clk.t += 5
    assert w.eventFilter(None, pk) and sh.power_.screenOff                # power key = screen off


def tv_calls(ran):
    return [a[1:] for a in ran if a and a[0].endswith("tv-power")]


def test_welcome_back_ok_continues(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    pa = []
    sh.remoteAction.connect(lambda a, d: pa.append(a))
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])
    spin(qapp)
    assert sh.power_.screenOff and tv_calls(ran)[-1] == ["--send", "off", "--next", "on"]
    clk.t += 600
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])      # next morning: Power wakes
    spin(qapp)
    assert not sh.power_.screenOff and sh.power_.welcoming
    assert tv_calls(ran)[-1] == ["--send", "on", "--next", "on"]
    clk.t += 2
    sh.bus.factionSignal.emit("Input", "Action", ["down", "bt:onn"])       # ignored behind Welcome back
    spin(qapp)
    assert sh.power_.welcoming and "down" not in pa
    sh.bus.factionSignal.emit("Input", "Action", ["select", "bt:onn"])     # OK
    spin(qapp)
    assert not sh.power_.welcoming and not sh.power_.screenOff
    assert tv_calls(ran)[-1] == ["--next", "off"]
    assert "select" not in pa                                             # the OK never reaches the page


def test_welcome_back_power_resends_on_instead_of_sleeping(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    sh.power_.enterScreenOff()
    clk.t += 600
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])
    spin(qapp)
    assert sh.power_.welcoming
    clk.t += 0.2
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])      # bounce of the wake press
    spin(qapp)
    n = len(tv_calls(ran))
    clk.t += 25                                                           # TV still off: press Power again
    retried = []
    sh.power_.welcomeRetried.connect(lambda: retried.append(1))
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])
    spin(qapp)
    assert sh.power_.welcoming and not sh.power_.screenOff and retried
    assert tv_calls(ran)[n:] == [["--send", "on", "--next", "on"]]
    clk.t += 20                                                           # countdown restarted by the retry
    sh.power_._welcome_tick()
    assert sh.power_.welcoming and sh.power_.welcomeLeft == 10


def test_welcome_back_times_out_to_sleep(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    raised, resumed = [], []
    sh.providers.focus_shell = lambda cb=lambda _r: None: (raised.append(1), cb(True))
    sh.providers.resume_game = lambda: resumed.append(1)
    sh.power_.enterScreenOff()                                            # a game was in front
    clk.t += 600
    assert sh.power_.wake() and sh.power_.welcoming and not resumed       # game stays behind until OK
    clk.t += 31
    sh.power_._welcome_tick()
    assert sh.power_.screenOff and not sh.power_.welcoming
    assert tv_calls(ran)[-1] == ["--send", "off", "--next", "on"]
    clk.t += 600
    sh.power_.wake()
    clk.t += 1
    sh.power_.confirmWake()
    assert resumed == [1] and len(raised) == 1                            # the game comes back after OK


def test_welcome_back_off_wakes_straight_through(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    sh.power_.setWelcomeBack(False)
    assert not sh.power_.welcomeBack
    sh.power_.enterScreenOff()
    clk.t += 600
    sh.power_.wake()
    assert not sh.power_.welcoming and tv_calls(ran)[-1] == ["--send", "on", "--next", "off"]
    assert sh.power_.welcomeSeconds == 30
    sh.power_.cycleWelcomeSeconds()
    assert sh.power_.welcomeSeconds == 60


def test_remote_reports_what_its_power_sent(qapp, tmp_path, monkeypatch):
    """onn remote: its Power fires the stored IR code before we can change it. Believe what it sent."""
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    sh.power_.enterScreenOff()                                            # idle screen-off, TV left on
    clk.t += 600
    sh.bus.factionSignal.emit("Input", "Action", ["tv_off", "onn-ir"])    # stored Off: TV just went off
    spin(qapp)
    assert sh.power_.screenOff and not sh.power_.welcoming               # stays asleep
    assert tv_calls(ran)[-1] == ["--next", "on"]
    clk.t += 5
    sh.bus.factionSignal.emit("Input", "Action", ["tv_on", "onn-ir"])     # next press: On
    spin(qapp)
    assert not sh.power_.screenOff and sh.power_.welcoming
    clk.t += 10
    sh.bus.factionSignal.emit("Input", "Action", ["tv_on", "onn-ir"])     # TV missed it, pressed again
    spin(qapp)
    assert sh.power_.welcoming and sh.power_.welcomeLeft == sh.power_.welcomeSeconds
    clk.t += 2
    sh.power_.confirmWake()
    assert tv_calls(ran)[-1] == ["--next", "off"]
    clk.t += 60
    sh.bus.factionSignal.emit("Input", "Action", ["tv_off", "onn-ir"])    # Power while awake: TV off
    spin(qapp)
    assert sh.power_.screenOff and tv_calls(ran)[-1] == ["--send", "off", "--next", "on"]


def test_tv_actions_are_injectable_not_remappable():
    from faction.input.core import action_catalog, signal_only, valid_action
    assert valid_action("tv_on") and valid_action("tv_off") and signal_only("tv_off")
    assert not any(a["action"].startswith("tv_") for a in action_catalog())


def test_tv_power_hook_runs_backends(tmp_path):
    import subprocess
    from pathlib import Path
    hook = Path(__file__).resolve().parents[2] / "image/files/usr/libexec/faction/tv-power"
    text = hook.read_text()
    assert "/etc/faction/tv-power.d" in text and "--next" in text
    run = tmp_path / "run"
    p = subprocess.run(["bash", str(hook), "--send", "on", "--next", "on"], env={"XDG_RUNTIME_DIR": str(run),
                       "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert (run / "faction" / "tv-power").read_text().split(None, 1)[1].strip() == "--send on --next on"


def test_power_restore_toggle(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    assert sh.power_.restoreSupported and not sh.power_.restoreEnabled
    sh.power_.setRestore(True)
    assert spin(qapp, until=lambda: sh.power_.restoreEnabled)
    sh.power_.setRestore(False)
    assert spin(qapp, until=lambda: not sh.power_.restoreEnabled)
    assert not any(a[0] == "pkexec" for a in ran)


def test_terminal_and_claude_tiles_call_console(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh._mock = False
    calls, toasts = [], []
    sh.modes.toast.connect(lambda t, b, i: toasts.append((t, b)))
    sh.bus.call = lambda comp, member, *a, cb=None: (calls.append((comp, member) + a), cb and cb("", ""))
    sh.modes.switchTo("terminal")
    sh.modes.switchTo("claude")
    assert calls == [("Console", "ShowTerminal", 2), ("Console", "StartClaudeRemote")]
    assert toasts == []
    sh.bus.call = lambda comp, member, *a, cb=None: cb("Only a F4CTi0N profile can start Claude Code", "")
    sh.modes.switchTo("claude")
    assert toasts == [("Couldn't open Claude Code", "Only a F4CTi0N profile can start Claude Code")]


def test_menus_open_over_a_showing_app(qapp, tmp_path):
    """Input / hold Home / Home while YouTube shows: menus go in the overlay window over the app, and the
    app is never sent behind Faction for them (it was: 'goes back to faction to show the menu')."""
    sh = make_shell(tmp_path)
    front, raised, resumed = [True], [], []
    sh.providers.app_in_front = lambda cb: cb(front[0])
    sh.providers.focus_shell = lambda cb=lambda _r: None: (raised.append(1), cb(True))
    sh.providers.resume_game = lambda: resumed.append(1)
    sh.providers.game_overlay = lambda cb, over_ok=False: cb([{"id": "home", "label": "Back to Faction"}], front[0] and over_ok)
    shown = []
    sh.providers.show_overlay = lambda wid, on: shown.append(on)
    sh.providers.tag_overlay = lambda wid: None
    opened, quick, guide = [], [], []
    sh.modes.openRequested.connect(opened.append)
    sh.modes.quickMenuRequested.connect(quick.append)
    sh.gameOverlay.connect(lambda acts, over: guide.append(over))

    sh.set_app_overlay(0x600001)
    assert sh.appOverlayReady
    sh.bus.factionSignal.emit("Input", "Action", ["mode_switch", "r"])
    assert spin(qapp, until=lambda: opened)
    sh.bus.factionSignal.emit("Input", "Action", ["quick_menu", "r"])
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert spin(qapp, until=lambda: quick and guide)
    assert opened == [True] and quick == [True] and guide == [True] and raised == []
    sh.modes.dismissed()
    assert resumed == []                   # the app never left, nothing to resume
    sh.showAppOverlay(True)
    assert shown == [True]
    closed = []
    sh.appOverlayClose.connect(lambda: closed.append(1))
    sh._home_at = -1e9                     # a while later (two quick taps would open recents)
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])   # Home with a menu up: close it
    spin(qapp)
    assert closed == [1] and guide == [True]
    sh.showAppOverlay(False)

    # Faction already in front (app in the background): menus open in the shell, app stays behind
    front[0] = False
    sh.bus.factionSignal.emit("Input", "Action", ["quick_menu", "r"])
    assert spin(qapp, until=lambda: len(quick) == 2)
    assert quick[-1] is False and raised == []
    sh.modes.dismissed()
    assert resumed == []                   # was: closing the menu pulled the background app forward


def test_menus_without_overlay_window_raise_shell(qapp, tmp_path):
    """Lite tier / no gamescope overlay: old behaviour, shell raised for the menu, app resumed after."""
    sh = make_shell(tmp_path)
    raised, resumed, opened = [], [], []
    sh.providers.app_in_front = lambda cb: cb(True)
    sh.providers.focus_shell = lambda cb=lambda _r: None: (raised.append(1), cb(True))
    sh.providers.resume_game = lambda: resumed.append(1)
    sh.modes.openRequested.connect(opened.append)
    sh.modes.open()
    assert spin(qapp, until=lambda: opened)
    assert opened == [False] and raised == [1]
    sh.modes.dismissed()
    assert resumed == [1]


def _fake_games(entry, calls):
    import sys
    import types

    def back_to_home():
        # Count only calls made by game_overlay: _module is patched for the whole process, so a
        # shell left over from an earlier test on this worker can call focus_shell() meanwhile.
        if sys._getframe(1).f_code.co_qualname.startswith("Providers.game_overlay."):
            calls.append("home")
    return types.SimpleNamespace(
        running=lambda: entry,
        back_to_home=back_to_home,
        overlay_actions=lambda: [{"id": "home", "label": "Back to Faction"}, {"id": "quit", "label": "Quit"}])


def test_home_over_browser_goes_straight_to_faction(qapp, monkeypatch):
    # The browser runs under gamescope as an "app": Home brings the shell to the front, no overlay.
    from faction_shell import providers
    calls, got = [], []
    monkeypatch.setattr(providers, "_module", lambda n: _fake_games({"id": "builtin:browser", "kind": "app"}, calls))
    p = providers.Providers(use_mock=True)
    p.game_overlay(lambda acts, over: got.append(acts), over_ok=True)
    assert spin(qapp, until=lambda: got)
    assert got == [[]] and calls == ["home"]


def test_home_over_game_shows_shell_then_overlay(qapp, monkeypatch):
    # The overlay is drawn by the shell, which sits behind the game: focus the shell first.
    from faction_shell import providers
    calls, got = [], []
    monkeypatch.setattr(providers, "_module", lambda n: _fake_games({"id": "g", "kind": "game"}, calls))
    p = providers.Providers(use_mock=True)
    p.game_overlay(lambda acts, over: got.append(acts))     # no overlay window (lite tier)
    assert spin(qapp, until=lambda: got)
    assert [a["id"] for a in got[0]] == ["home", "quit"] and calls == ["home"]


def test_video_plays_like_an_app_under_gamescope(qapp, tmp_path, monkeypatch):
    """OK on a video did nothing: mpv's window was never tagged, so gamescope kept the shell.
    The video's mpv also gets an IPC socket (Player pauses/seeks it) and our key bindings."""
    sh = make_shell(tmp_path)
    film = tmp_path / "film.mkv"
    film.write_bytes(b"x")
    sh._mock = False
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-0")
    monkeypatch.setattr("faction_shell.backend.shutil.which", lambda exe: "/usr/bin/" + exe)
    launched, opening = [], []
    monkeypatch.setattr(sh.providers, "game_launch", launched.append)
    sh.launching.connect(opening.append)
    sh.launch({"title": "Film", "kind": "video", "path": str(film), "action": {"type": "media"}})
    argv = launched[0]["exec"]
    assert argv[0] == "mpv" and argv[-1] == str(film)
    assert any(a.startswith("--input-ipc-server=") for a in argv)
    assert any(a.startswith("--input-conf=") for a in argv)
    assert opening == ["Film"]
    assert sh.player.kind == "video" and sh.player.title == "Film"


def test_song_plays_inside_faction(qapp, tmp_path, monkeypatch):
    """Music no longer opens a separate mpv window you can't stop: it plays in the shell's player."""
    sh = make_shell(tmp_path)
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    sh._mock = False
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-0")
    launched, queued = [], []
    monkeypatch.setattr(sh.providers, "game_launch", launched.append)
    monkeypatch.setattr(sh.player, "playQueue", lambda q, i: queued.append((q, i)))
    sh.launch({"title": "Song", "kind": "audio", "path": str(song), "action": {"type": "media"}})
    assert not launched
    assert queued and queued[0][0][0]["path"] == str(song)


def test_media_unreadable_file_says_why(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh._mock = False
    toasts = []
    sh.toast.connect(lambda *a: toasts.append(a))
    sh.launch({"title": "Gone", "kind": "video", "path": str(tmp_path / "nope.mkv"), "action": {"type": "media"}})
    assert toasts and toasts[0][0] == "Can't play"


def test_home_over_showing_game_draws_sidebar_over_it(qapp, monkeypatch):
    # With the overlay window the game stays on screen: no back_to_home, sidebar over the game.
    from faction_shell import providers
    calls, got = [], []
    g = _fake_games({"id": "g", "kind": "game"}, calls)
    g.in_front = lambda: True
    monkeypatch.setattr(providers, "_module", lambda n: g)
    p = providers.Providers(use_mock=True)
    p.game_overlay(lambda acts, over: got.append((acts, over)), over_ok=True)
    assert spin(qapp, until=lambda: got)
    assert got[0][1] is True and calls == []


def test_double_tap_home_opens_recents(qapp, tmp_path):
    """Apple TV style: two quick Home taps on any remote or pad show what's open."""
    sh = make_shell(tmp_path)
    raised, dismissed, asked, closed = [], [], [], []
    sh.providers.focus_shell = lambda cb=lambda _r: None: (raised.append(1), cb(True))
    sh.providers.running_apps = lambda cb: cb([{"id": "builtin:youtube", "title": "YouTube", "kind": "app"},
                                               {"id": "steam:620", "title": "Portal 2", "image": "/c.jpg"}])
    sh.providers.game_overlay = lambda cb, over_ok=False: cb([], False)
    sh.appOverlayDismiss.connect(lambda: dismissed.append(1))
    sh.recentsRequested.connect(lambda: asked.append(1))
    sh.recentsClose.connect(lambda: closed.append(1))
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert asked == []
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert asked == [1] and dismissed == [1] and raised == [1]
    assert [r["id"] for r in sh.recents] == ["builtin:youtube", "steam:620"]
    assert sh.recents[0]["icon"] == "youtube" and sh.recents[1]["image"] == "/c.jpg"
    sh.recentsShown(True)
    sh._home_at = -1e9
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])    # one more tap closes it
    assert closed == [1] and asked == [1]


def test_double_tap_home_uses_arrival_time_and_drops_stale_menu(qapp, tmp_path):
    """Off the main Home screen the first tap switches pages; the Qt thread was busy for that and
    timed the second tap late, so it never counted as a double-tap. The bus thread stamps each
    press; the first tap's late game-menu answer must not land over the switcher."""
    sh = make_shell(tmp_path)
    asked, guide, pending = [], [], []
    sh.providers.focus_shell = lambda cb=lambda _r: None: cb(True)
    sh.providers.running_apps = lambda cb: cb([])
    sh.providers.game_overlay = lambda cb, over_ok=False: pending.append(cb)   # answers later
    sh.recentsRequested.connect(lambda: asked.append(1))
    sh.gameOverlay.connect(lambda acts, over: guide.append(acts))
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r", 100.0])
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r", 100.4])     # handled late, arrived in time
    assert asked == [1]
    pending[0]([{"id": "quit", "label": "Quit"}], False)                    # the first tap's answer
    assert guide == []
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r", 200.0])
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r", 201.0])     # too slow: two single taps
    assert asked == [1]
    pending[-1]([{"id": "quit", "label": "Quit"}], False)
    assert guide == [[{"id": "quit", "label": "Quit"}]]


def test_bus_stamps_input_actions():
    from types import SimpleNamespace
    from faction_shell.bus import Bus, MessageType
    b = Bus(connect=False)
    got = []
    b._sig.disconnect()
    b._sig.connect(lambda c, m, a: got.append(a))
    msg = SimpleNamespace(message_type=MessageType.SIGNAL, member="Action", interface="org.faction.Input",
                          path="/org/faction/Input", body=["home", "r"])
    b._on_message("system", msg)
    assert got[0][:2] == ["home", "r"] and isinstance(got[0][2], float)


def test_recents_switch_and_close(qapp, tmp_path):
    sh = make_shell(tmp_path)
    switched, quit_ = [], []
    sh.providers.switch_app = lambda i, cb=lambda _r: None: (switched.append(i), cb(True))
    sh.providers.quit_app = lambda i, cb=lambda _r: None: quit_.append(i)
    sh._recents = [{"id": "a"}, {"id": "b"}]
    sh.switchToApp("a")
    sh.quitApp("b")
    assert switched == ["a"] and quit_ == ["b"] and [r["id"] for r in sh.recents] == ["a"]


def test_open_app_comes_forward_instead_of_waiting(qapp, tmp_path, monkeypatch):
    """Tapping Browser while it's open in the background did nothing for 25 s (the start guard)."""
    sh = make_shell(tmp_path)
    sh._mock = False
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-0")
    monkeypatch.setattr("faction_shell.backend.shutil.which", lambda exe: "/usr/bin/" + exe)
    launched, opening = [], []
    monkeypatch.setattr(sh.providers, "game_launch", launched.append)
    sh.launching.connect(opening.append)
    item = {"name": "Browser", "action": {"type": "builtin", "id": "browser"}}
    sh.launch(item)
    assert len(launched) == 1 and opening == ["Browser"]
    monkeypatch.setattr(sh.providers, "tracked", lambda key: key == "builtin:browser")
    sh.launch(item)                        # open in the background: straight to it, no "Opening…"
    assert len(launched) == 2 and opening == ["Browser"]
def test_remote_button_launches_builtin_by_id(tmp_path, monkeypatch):
    """A remote button saved as launch:faction.youtube opened the "faction.youtube" package (nothing)."""
    sh = make_shell(tmp_path)
    sh._mock = False
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-0")
    monkeypatch.setattr("faction_shell.backend.shutil.which", lambda exe: "/usr/bin/" + exe)
    launched, opening = [], []
    monkeypatch.setattr(sh.providers, "game_launch", launched.append)
    sh.launching.connect(opening.append)
    sh.launchApp("faction.youtube")
    assert opening == ["YouTube"] and launched[0]["exec"] == ["faction-youtube"]


def test_parse_wpctl_volume():
    from faction_shell.backend import parse_wpctl_volume
    assert parse_wpctl_volume("Volume: 0.45\n") == (45, False)
    assert parse_wpctl_volume("Volume: 0.30 [MUTED]\n") == (30, True)
    assert parse_wpctl_volume("Volume: 1.20") == (100, False)
    assert parse_wpctl_volume("") is None and parse_wpctl_volume("error") is None


def test_volume_buttons_set_system_volume(qapp):
    """The remote's volume buttons did nothing in the TV session: only Plasma (Desktop) and mpv (its own
    volume) handled KEY_VOLUMEUP. The shell now drives PipeWire from inputd's Action signal."""
    from faction_shell.backend import Volume
    state = {"v": 0.40, "m": False}
    calls = []

    def wpctl(args):
        calls.append(args)
        if args[0] == "set-volume":
            amt = args[-1]
            if amt.endswith("%+"):
                state["v"] = min(1.0, state["v"] + int(amt[:-2]) / 100)
            elif amt.endswith("%-"):
                state["v"] = max(0.0, state["v"] - int(amt[:-2]) / 100)
            else:
                state["v"] = float(amt)
        elif args[0] == "set-mute":
            state["m"] = (not state["m"]) if args[-1] == "toggle" else args[-1] == "1"
        return f"Volume: {state['v']:.2f}{' [MUTED]' if state['m'] else ''}\n"

    vol = Volume(runner=wpctl)
    vol.refresh()
    assert spin(qapp, until=lambda: vol.known)
    assert (vol.level, vol.muted) == (40, False)
    assert vol.press("vol_up")
    assert vol.level == 45                      # the HUD moves at once, before wpctl answers
    assert spin(qapp, until=lambda: abs(state["v"] - 0.45) < 1e-6 and vol.level == 45)
    assert ["set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"] in calls   # never above 100 %
    vol.press("mute")
    assert spin(qapp, until=lambda: vol.muted and state["m"])
    vol.press("vol_up")                          # turning it up unmutes, like a TV
    assert spin(qapp, until=lambda: not state["m"] and not vol.muted and vol.level == 50)
    vol.press("vol_down")
    assert spin(qapp, until=lambda: abs(state["v"] - 0.45) < 1e-6 and vol.level == 45)
    assert not vol.press("home")


def test_volume_without_pipewire_stays_quiet(qapp):
    from faction_shell.backend import Volume

    def broken(args):
        raise FileNotFoundError("wpctl")
    vol = Volume(runner=broken)
    vol.press("vol_up")
    spin(qapp, ms=200)
    assert not vol.known


def test_volume_action_shows_hud_over_app(qapp, tmp_path):
    sh = make_shell(tmp_path)
    front = [True]
    sh.providers.app_in_front = lambda cb: cb(front[0])
    sh.providers.tag_overlay = lambda wid: None
    shown = []
    sh.providers.show_overlay = lambda wid, on, focus=None: shown.append((on, focus))
    hud, remote = [], []
    sh.volumeHud.connect(hud.append)
    sh.remoteAction.connect(lambda a, d: remote.append(a))
    start = sh.volume.level

    sh.bus.factionSignal.emit("Input", "Action", ["vol_up", "r"])
    assert spin(qapp, until=lambda: hud)
    assert hud == [False]                 # no overlay window (lite / not under gamescope): shell HUD
    assert sh.volume.level == start + 5 and remote == []
    sh.set_app_overlay(0x600001)
    sh.bus.factionSignal.emit("Input", "Action", ["vol_down", "r"])
    assert spin(qapp, until=lambda: len(hud) == 2)
    assert hud[-1] is True                # app in front: drawn over it
    front[0] = False
    sh.bus.factionSignal.emit("Input", "Action", ["mute", "r"])
    assert spin(qapp, until=lambda: len(hud) == 3)
    assert hud[-1] is False and sh.volume.muted
    sh.setAppOverlay(True, False)         # HUD over the app: visible, app keeps the remote
    assert shown[-1] == (True, False) and not sh._overlay_shown
    sh.setAppOverlay(True, True)
    assert sh._overlay_shown


def test_player_ignores_volume_keys(tmp_path, monkeypatch):
    """mpv must not change its own volume too, or player and system volume drift apart."""
    from faction.common import paths
    from faction_shell.backend import Media
    conf = tmp_path / "input.conf"
    monkeypatch.setattr(paths, "MPV_INPUT_CONF", conf)
    assert not any(a.startswith("--input-conf") for a in Media.player_argv("/x.mp4"))
    conf.write_text("VOLUME_UP ignore\n")
    argv = Media.player_argv("/x.mp4")
    assert f"--input-conf={conf}" in argv and argv[-2:] == ["--", "/x.mp4"]


def test_jellyfin_tile_and_ctl(qapp):
    from faction_shell.backend import BUILTINS
    from faction_shell.jellyfin_ctl import JellyfinCtl, _norm_address
    assert any(b["id"] == "faction.jellyfin" for b in BUILTINS)
    assert _norm_address("192.168.1.10:8096/") == "http://192.168.1.10:8096"
    assert _norm_address("https://jf.example") == "https://jf.example"
    ctl = JellyfinCtl(use_mock=True)
    ctl.refresh()
    assert ctl.account["user_name"] == "demo"
    toasts = []
    ctl.toast.connect(lambda *a: toasts.append(a))
    ctl.signInQuickConnect("")
    assert toasts and toasts[0][2] == "warning"


def test_unified_search(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh._games = [{"title": "City Racer", "action": {"type": "game"}}]
    sh.search("youtube")
    assert sh.results[0]["action"]["id"] == "youtube"
    sh.search(" CiTy ")
    assert spin(qapp, until=lambda: not sh.searchStatus)
    assert {i["action"]["type"] for i in sh.results} == {"game", "media", "jellyfin"}
    sh.search("city")
    sh.search("")
    spin(qapp)
    assert not sh.results and not sh.searchStatus


def test_unavailable_update_status(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh.bus.call_json = lambda *args, cb, **kw: cb(None, "timeout")
    sh.updates.refresh()
    assert sh.updates.status["error"]
    sh.updates._on_signal("Updater", "CheckFinished", [False, "network"])
    assert sh.updates.checkFailed
    sh.bus.call_json = lambda *args, cb, **kw: cb({"os": {"current": "1"}}, "")
    sh.updates._on_signal("Updater", "CheckFinished", [True, ""])
    assert not sh.updates.checkFailed and not sh.updates.status.get("error")


def test_pad_routing_rejects_old_reply(qapp, tmp_path):
    from faction.games.padroute import PadRouter
    sh = make_shell(tmp_path)
    requests, profiles, touch = [], [], []
    sh.providers.front_app_id = requests.append
    sh._pads = PadRouter(profiles.append, touch.append)
    sh._route_pads()
    sh._route_pads()
    requests[1]("builtin:browser")
    requests[0]("steam:620")
    assert profiles == ["browser"] and touch == [False]


def test_store_failure_survives_reopening_until_retry(qapp, tmp_path):
    sh = make_shell(tmp_path)
    app = {"id": "tv.kodi.Kodi", "name": "Kodi"}
    sh.bus.call = lambda *args, cb: cb("job", "")
    sh.store.install(app)
    reason = "Operation not permitted"
    sh.store._on_signal("Packages", "JobFinished", ["job", False, reason])
    assert not sh.store.progress
    sh.store._finish_load([app])
    assert sh.store.failures[app["id"]] == reason
    sh.store.install(app)
    assert not sh.store.failures and sh.store.progress
    sh.store._availability("Packages", False)
    assert not sh.store.progress


def test_update_button_directions(qapp, tmp_path):
    from pathlib import Path
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest

    sh = make_shell(tmp_path)
    view = QQuickView()
    qml = Path(__file__).resolve().parents[2] / "shell/qml"
    view.engine().addImportPath(str(qml))
    for name, obj in {"Updates": sh.updates, "Settings": sh.settings, "Net": sh.network,
                      "Changelog": sh.changelog, "Shell": sh, "Osk": sh.osk}.items():
        view.rootContext().setContextProperty(name, obj)
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.resize(1920, 1080)
    view.setSource(QUrl.fromLocalFile(str(qml / "Faction/SettingsPage.qml")))
    view.show()
    view.rootObject().openCategory("updates")
    spin(qapp)

    def press(key, expected):
        QTest.keyClick(view, key)
        item = view.activeFocusItem()
        assert (item.property("text") or item.property("label")) == expected

    try:
        press(Qt.Key_Down, "Check now")
        press(Qt.Key_Right, "Check now")
        sh.updates._ready = True
        sh.updates.statusChanged.emit()
        press(Qt.Key_Right, "Restart to update")
        press(Qt.Key_Left, "Check now")
        press(Qt.Key_Down, "Update apps")
        press(Qt.Key_Up, "Check now")
        press(Qt.Key_Right, "Restart to update")
        press(Qt.Key_Down, "Update apps")
        press(Qt.Key_Up, "Check now")
        press(Qt.Key_Up, "System")
        press(Qt.Key_Down, "Check now")
        press(Qt.Key_Right, "Restart to update")
        sh.updates._ready = False
        sh.updates.statusChanged.emit()
        assert view.activeFocusItem().property("text") == "Check now"
    finally:
        view.close()


def test_app_settings_navigation(qapp, tmp_path):
    from pathlib import Path
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest

    sh = make_shell(tmp_path)
    view = QQuickView()
    qml = Path(__file__).resolve().parents[2] / "shell/qml"
    view.engine().addImportPath(str(qml))
    for name, obj in {"Settings": sh.settings, "Net": sh.network, "Jellyfin": sh.jellyfin,
                      "Shell": sh, "Osk": sh.osk}.items():
        view.rootContext().setContextProperty(name, obj)
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.resize(1920, 1080)
    view.setSource(QUrl.fromLocalFile(str(qml / "Faction/SettingsPage.qml")))
    view.show()
    page = view.rootObject()
    try:
        page.openCategory("apps")
        spin(qapp)
        assert view.activeFocusItem().property("label") == "Browser"
        QTest.keyClick(view, Qt.Key_Return)
        assert view.activeFocusItem().property("label") == "Browser engine"
        QTest.keyClick(view, Qt.Key_Escape)
        spin(qapp)
        assert view.activeFocusItem().property("label") == "Browser"
        QTest.keyClick(view, Qt.Key_Down)
        QTest.keyClick(view, Qt.Key_Down)
        QTest.keyClick(view, Qt.Key_Return)
        assert view.activeFocusItem().property("label") == "Hardware acceleration"
        QTest.keyClick(view, Qt.Key_Left)
        spin(qapp)
        assert view.activeFocusItem().property("label") == "YouTube"
        page.openCategory("jellyfin")
        spin(qapp)
        assert page.property("cat") == "apps"
        assert view.activeFocusItem().property("text") == "Open library"
    finally:
        view.close()


def test_android_setup_state_and_failure_text(tmp_path):
    from faction_shell.backend import android_failure, android_initialized
    cfg = tmp_path / "waydroid.cfg"
    assert not android_initialized(cfg)
    cfg.write_text("[waydroid]\n")
    assert android_initialized(cfg)
    assert "allowed" in android_failure("Failed to start: Access denied")
    assert "network" in android_failure("Job failed")


def test_desktop_choice_asked_first_then_remembered(qapp, tmp_path):
    sh = make_shell(tmp_path)
    switched, pickers = [], []
    sh.switchToDesktop = lambda: switched.append(1)
    sh.desktopPicker.connect(lambda o, t: pickers.append((o, t)))
    sh.requestDesktop(False)
    spin(qapp)
    assert switched == [] and pickers and {o["id"] for o in pickers[0][0]} >= {"kde", "gnome"} and pickers[0][1]
    sh.chooseDesktop("kde", True)
    spin(qapp)
    assert switched == [1]
    sh.requestDesktop(False)
    spin(qapp)
    assert switched == [1, 1] and len(pickers) == 1
    sh.requestDesktop(True)
    spin(qapp)
    assert len(pickers) == 2 and pickers[1][1] is False


def test_store_install_shows_a_card_in_apps(qapp, tmp_path):
    """Installing from the Store puts a card with live progress at the end of Apps."""
    sh = make_shell(tmp_path)
    sh.store.install({"id": "org.videolan.VLC", "name": "VLC"})
    assert spin(qapp, until=lambda: sh.apps.installs)
    card = sh.apps.installs[0]
    assert (card["id"], card["name"], card["installing"], card["failed"]) == ("org.videolan.VLC", "VLC", True, False)
    assert spin(qapp, until=lambda: sh.apps.installProgress.get(card["key"], {}).get("percent", 0) >= 40)
    assert "Downloading" in sh.apps.installProgress[card["key"]]["message"]
    assert spin(qapp, until=lambda: not sh.apps.installs)
    assert spin(qapp, until=lambda: any(a["id"] == "org.videolan.VLC" for a in sh.apps.apps))


def test_failed_install_card_explains_and_retries(qapp, tmp_path):
    from faction_shell.backend import _install_card
    sh = make_shell(tmp_path)
    apps = sh.apps
    apps._on_signal("Packages", "JobProgress", ["j1", 0, "Starting…"])   # unknown job: ask the service
    apps.sync_jobs()   # mock Jobs() has nothing; add the card the way a Jobs() answer would
    apps._installs["j1"] = _install_card("j1", {"id": "tv.kodi.Kodi", "name": "Kodi", "store": True})
    apps._on_signal("Packages", "JobProgress", ["j1", 37, "Downloading 2 of 3 · 1.0 MB/s"])
    assert apps.installProgress["j1"] == {"percent": 37, "message": "Downloading 2 of 3 · 1.0 MB/s"}
    apps._on_signal("Packages", "JobFinished", ["j1", False,
                    "Couldn't install Kodi: error: While pulling runtime/org.kde.Platform: Timeout was reached\nInfo: x"])
    [card] = apps.installs
    assert card["failed"] and card["message"] == "While pulling runtime/org.kde.Platform: Timeout was reached"
    retried = []
    apps.retry_install = retried.append
    apps.installAction(card)
    assert retried == [{"id": "tv.kodi.Kodi", "name": "Kodi"}] and not apps.installs


def test_install_prompt_questions_are_not_failures(qapp, tmp_path):
    from faction_shell.backend import _install_card
    sh = make_shell(tmp_path)
    sh.apps._installs["j2"] = _install_card("j2", {"id": "install:/x.zip", "name": "x.zip"})
    sh.apps._on_signal("Packages", "JobFinished", ["j2", False, '{"needs_choice": [], "src": "/x.zip"}'])
    assert not sh.apps.installs


def test_interrupted_installs_are_marked_failed(qapp, tmp_path):
    from faction_shell.backend import _install_card
    sh = make_shell(tmp_path)
    sh.apps._installs["j3"] = _install_card("j3", {"id": "tv.kodi.Kodi", "name": "Kodi", "store": True})
    sh.apps._availability("Packages", False)
    [card] = sh.apps.installs
    assert card["failed"] and "interrupted" in card["message"]
    sh.apps.dismissInstall(card)
    assert not sh.apps.installs


def test_other_jobs_are_not_asked_about_twice(qapp, tmp_path):
    sh = make_shell(tmp_path)
    asked = []
    sh.bus.call_json = lambda comp, member, *a, cb=None, default=None: (asked.append(member), cb([], ""))
    for _ in range(3):
        sh.apps._on_signal("Packages", "JobProgress", ["update-job", 10, "Updating"])
    assert asked == ["Jobs"] and not sh.apps.installs


def test_mouse_mode_toast_names_the_shortcut():
    from faction_shell.backend import mouse_toast, build_remap_rows, sweep_steps
    title, body, icon = mouse_toast(True, "hold Play/Pause")
    assert title == "Mouse mode on" and "Hold Play/Pause to turn it off." in body and icon == "mouse"
    assert mouse_toast(False, "press the right stick")[1] == "Press the right stick to turn it back on."
    assert "quick menu" in mouse_toast(True, "")[1]
    rows = build_remap_rows([{"action": "play_pause", "label": "Play / pause"},
                             {"action": "mouse_mode", "label": "Mouse mode (on / off)"}],
                            {"keys": {}, "hold": {"play_pause": {"ms": 700, "action": "mouse_mode"}}})
    assert rows[1]["buttons"] == "hold Play / pause" and rows[1]["system"]
    assert sweep_steps(rows)[-1]["action"] == "mouse_mode"


def test_open_app_from_dbus_opens_paramount_only_when_nothing_else_is_on_screen(qapp, tmp_path, monkeypatch):
    """faction-paramount asks the shell to open the tile once Chrome has installed, so the launch
    goes through gamescope like a press. Never over another app or a menu, never other ids."""
    sh = make_shell(tmp_path)
    launched, answers = [], []
    monkeypatch.setattr(sh, "launch", launched.append)
    sh.open_app("faction.paramount", answers.append)
    assert answers == [True] and launched[0]["action"] == {"type": "builtin", "id": "paramount"}
    sh.open_app("faction.steam", answers.append)          # not on the allowlist
    sh._front_id = "builtin:youtube"
    sh.open_app("faction.paramount", answers.append)      # YouTube is on screen
    sh._front_id = None
    sh._overlay_shown = True
    sh.open_app("faction.paramount", answers.append)      # a menu is open
    assert answers == [True, False, False, False] and len(launched) == 1


def test_back_cancels_a_launch_that_is_still_starting(qapp, tmp_path, monkeypatch):
    """Back on the "Opening …" screen stops the app that is starting; one that was already open
    is only brought back, so cancelling leaves it running."""
    sh = make_shell(tmp_path)
    cancelled = []
    monkeypatch.setattr(sh.providers, "cancel_launch", cancelled.append)
    monkeypatch.setattr(sh.providers, "tracked", lambda key: False)
    assert not sh._opening("app:x", "X")
    sh.cancelLaunch()
    assert cancelled == ["app:x"]
    sh.cancelLaunch()                       # nothing pending any more
    assert cancelled == ["app:x"]
    monkeypatch.setattr(sh.providers, "tracked", lambda key: True)
    assert not sh._opening("app:y", "Y")
    sh.cancelLaunch()
    assert cancelled == ["app:x"]


class FakeMpris:
    def __init__(self, playing):
        self.playing, self.calls = list(playing), []

    def playing_names(self):
        return list(self.playing)

    def control_player(self, name, method, *args):
        self.calls.append((name, method))


def still_shell(tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    sh.modes._current = "tv"
    state = {"playing": True}
    monkeypatch.setattr(type(sh.player), "playing", property(lambda s: state["playing"]))
    sh.player._mpris = FakeMpris(["org.mpris.MediaPlayer2.chromium.instance42"])
    raised = []
    monkeypatch.setattr(sh.providers, "focus_shell", lambda cb=None: raised.append(1) or (cb and cb(True)))
    resumed = []
    monkeypatch.setattr(sh.providers, "resume_game", lambda: resumed.append(1))
    return sh, clk, ran, state, raised, resumed


def test_still_watching_pauses_first_then_ok_plays_on(qapp, tmp_path, monkeypatch):
    sh, clk, ran, state, raised, resumed = still_shell(tmp_path, monkeypatch)
    p, mp = sh.power_, sh.player._mpris
    assert p.stillHours == 3
    clk.t += 2 * 3600                                    # 2 h of video, no button: keep playing
    p.checkIdle(); spin(qapp)
    assert not p.askingStillWatching and not p.screenOff
    clk.t += 3600 + 1                                    # 3 h: pause, then ask over the app
    p.checkIdle(); spin(qapp)
    assert p.askingStillWatching and not p.screenOff and raised
    assert mp.calls == [("org.mpris.MediaPlayer2.chromium.instance42", "Pause")]
    pa = []
    sh.remoteAction.connect(lambda a, d: pa.append(a))
    clk.t += 5
    sh.bus.factionSignal.emit("Input", "Action", ["down", "bt:onn"])   # ignored behind the question
    spin(qapp)
    assert p.askingStillWatching and "down" not in pa
    sh.bus.factionSignal.emit("Input", "Action", ["select", "bt:onn"]) # OK: play on, app back in front
    spin(qapp)
    assert not p.askingStillWatching and not p.screenOff and "select" not in pa
    assert mp.calls[-1] == ("org.mpris.MediaPlayer2.chromium.instance42", "Play") and resumed
    clk.t += 3600                                        # the clock starts again from the OK
    p.checkIdle(); spin(qapp)
    assert not p.askingStillWatching


def test_still_watching_no_answer_sleeps(qapp, tmp_path, monkeypatch):
    sh, clk, ran, state, raised, resumed = still_shell(tmp_path, monkeypatch)
    p = sh.power_
    clk.t += 3 * 3600 + 1
    p.checkIdle(); spin(qapp)
    assert p.askingStillWatching
    clk.t += 61
    p._ask_tick()
    assert p.screenOff and not p.askingStillWatching
    assert tv_calls(ran)[-1] == ["--send", "off", "--next", "on"]
    assert len(raised) == 1                              # already on top: not raised a second time
    assert sh.player._mpris.calls[-1][1] == "Pause"     # stays paused; Play is the user's call


def test_still_watching_power_sleeps_now_and_off_setting(qapp, tmp_path, monkeypatch):
    sh, clk, ran, state, raised, resumed = still_shell(tmp_path, monkeypatch)
    p = sh.power_
    clk.t += 3 * 3600 + 1
    p.checkIdle(); spin(qapp)
    clk.t += 2
    sh.bus.factionSignal.emit("Input", "Action", ["power", "bt:onn"])
    spin(qapp)
    assert p.screenOff and not p.askingStillWatching
    sh2, clk2, *_ = still_shell(tmp_path, monkeypatch)
    for _ in range(3):                                   # 3 -> 4 -> 6 -> Never
        sh2.power_.cycleStillHours()
    assert sh2.power_.stillHours == 0
    clk2.t += 12 * 3600
    sh2.power_.checkIdle(); spin(qapp)
    assert not sh2.power_.askingStillWatching and not sh2.power_.screenOff


def test_idle_counts_from_when_playback_stopped(qapp, tmp_path, monkeypatch):
    sh, clk, ran, state, raised, resumed = still_shell(tmp_path, monkeypatch)
    p = sh.power_
    clk.t += 3600                                        # an hour of video, then it ends
    p.checkIdle(); spin(qapp)
    state["playing"] = False
    clk.t += 20 * 60
    p.checkIdle(); spin(qapp)
    assert not p.screenOff                               # only 20 min since it stopped
    clk.t += 11 * 60
    p.checkIdle()
    assert spin(qapp, until=lambda: p.screenOff)


def test_idle_never_over_a_game(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    sh.modes._current = "tv"
    monkeypatch.setattr(sh.providers, "game_in_front", lambda cb: cb(True))
    clk.t += 31 * 60
    sh.power_.checkIdle(); spin(qapp, ms=300)
    assert not sh.power_.screenOff
    monkeypatch.setattr(sh.providers, "game_in_front", lambda cb: cb(False))
    clk.t += 31 * 60
    sh.power_.checkIdle()
    assert spin(qapp, until=lambda: sh.power_.screenOff)


def test_player_pause_all_resumes_only_what_it_paused(qapp):
    from faction_shell.player import Player
    pl = Player(mock=True)
    pl._mpris = FakeMpris(["a", "b"])
    pl._ext = {"name": "a", "status": "Playing", "title": "x", "length": 1}
    tok = pl.pause_all()
    assert tok["web"] == ["a", "b"] and pl._ext["status"] == "Paused"
    assert pl._mpris.calls == [("a", "Pause"), ("b", "Pause")]
    pl.resume_all(tok)
    assert pl._mpris.calls[-2:] == [("a", "Play"), ("b", "Play")] and pl._ext["status"] == "Playing"
    pl._mpris = FakeMpris([])
    tok = pl.pause_all()
    pl.resume_all(tok)
    assert pl._mpris.calls == []


def test_kodi_playing_keeps_screen_on_and_gets_paused(qapp, tmp_path, monkeypatch):
    sh, clk, ran = power_shell(tmp_path, monkeypatch)
    sh.modes._current = "tv"
    kodi = {"ids": [1]}
    paused = []
    monkeypatch.setattr(sh.providers, "kodi_playing", lambda cb: cb(list(kodi["ids"])))
    monkeypatch.setattr(sh.providers, "kodi_set_paused", lambda ids, p: paused.append((list(ids), p)))
    monkeypatch.setattr(sh.providers, "game_in_front", lambda cb: cb(False))
    monkeypatch.setattr(sh.providers, "focus_shell", lambda cb=None: cb and cb(False))
    p = sh.power_
    clk.t += 31 * 60                                     # a Kodi movie, 31 min without a button
    p.checkIdle(); spin(qapp, ms=300)
    assert not p.screenOff and not p.askingStillWatching
    clk.t += 3 * 3600                                    # 3 h: Kodi paused, then the question
    p.checkIdle()
    assert spin(qapp, until=lambda: p.askingStillWatching)
    assert paused == [([1], True)]
    clk.t += 2
    p.confirmWatching()
    assert paused[-1] == ([1], False)
    kodi["ids"] = []                                     # Kodi stopped: idle counts from here
    clk.t += 31 * 60
    p.checkIdle()
    assert spin(qapp, until=lambda: p.screenOff)


def test_kodi_jsonrpc_client():
    import json
    import socket
    import threading
    from faction_shell import kodi
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    calls = []

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            with c:
                req = json.loads(c.recv(65536))
                calls.append((req["method"], req.get("params")))
                res = {"Player.GetActivePlayers": [{"playerid": 1, "type": "video"}, {"playerid": 0, "type": "audio"}],
                       "Player.GetProperties": {"speed": 1 if (req.get("params") or {}).get("playerid") == 1 else 0},
                       "Player.PlayPause": {"speed": 0}}[req["method"]]
                # a notification first, then the reply split over two sends
                c.sendall(b'{"jsonrpc":"2.0","method":"Player.OnAVChange","params":{}}')
                body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": res}).encode()
                c.sendall(body[:7])
                c.sendall(body[7:])
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        assert kodi.playing(port=port) == [1]
        kodi.set_paused([1], True, port=port)
        assert calls[-1] == ("Player.PlayPause", {"playerid": 1, "play": False})
    finally:
        srv.close()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    free = s.getsockname()[1]
    s.close()
    assert kodi.playing(port=free) == []                 # no Kodi: nothing playing, no error


def test_android_flavor(tmp_path):
    from faction_shell.backend import android_flavor
    cfg, mark = tmp_path / "waydroid.cfg", tmp_path / "faction-flavor"
    assert android_flavor(cfg, mark) == ""            # not set up: ask first
    cfg.write_text("[waydroid]\n")
    assert android_flavor(cfg, mark) == "tablet"      # set up before flavors existed
    mark.write_text("tv\n")
    assert android_flavor(cfg, mark) == "tv"
    mark.write_text("garbage")
    assert android_flavor(cfg, mark) == "tablet"


def test_android_in_app(tmp_path):
    from faction_shell.backend import android_in_app
    home, top = tmp_path / "home", tmp_path / "top"
    assert not android_in_app(home, top)              # Android not running / unknown: Faction's Home
    home.write_text("com.google.android.apps.tv.launcherx\n")
    top.write_text("com.google.android.apps.tv.launcherx\n")
    assert not android_in_app(home, top)              # on Android's home screen
    top.write_text("com.cbs.ott\n")
    assert android_in_app(home, top)


def test_home_inside_an_android_app_goes_to_androids_home(qapp, tmp_path, monkeypatch):
    import faction_shell.backend as be
    sh = make_shell(tmp_path)
    sh.start()
    in_app = [True]
    monkeypatch.setattr(be, "android_in_app", lambda: in_app[0])
    monkeypatch.setattr(sh, "ANDROID_HOME_CHECK_MS", 50)
    sh._set_front("builtin:waydroid")
    sh._home_at = -1e9
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    in_app[0] = False                                 # Android went to its home screen
    spin(qapp, ms=200)
    assert sh._front_id == "builtin:waydroid"         # Faction stayed out of the way
    sh._home_at = -1e9
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])   # Home on Android's home: Faction
    spin(qapp)
    assert sh._front_id is None
    # Android stuck in an app (key lost, or frozen): Faction's Home happens after the check
    sh._set_front("builtin:waydroid")
    in_app[0] = True
    sh._home_at = -1e9
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert sh._front_id == "builtin:waydroid"
    assert spin(qapp, until=lambda: sh._front_id is None)


def test_app_updates_glyph_store_tab_and_actions(qapp, tmp_path):
    sh = make_shell(tmp_path)
    sh.start()
    u = sh.app_updates
    assert spin(qapp, until=lambda: u.has("tv.kodi.Kodi") and u.has("steam:2"), timeout=4000)
    kinds = {i["id"]: i["kind"] for i in u.items}
    assert kinds["steam:2"] == "steam" and kinds["com.spotify.Client"] == "flatpak"
    assert u.canCheck({"id": "steam:0"}) and not u.canCheck({"id": "steam:bigpicture"})
    assert u.canCheck({"id": "tv.kodi.Kodi", "action": {"type": "app"}, "type": "flatpak"})
    assert not u.canCheck({"id": "com.netflix.web", "action": {"type": "app"}, "type": "web"})
    assert not u.canCheck({"id": "faction.store", "builtin": True, "action": {"type": "navigate"}})
    # Store > Updates: Update all + Check card, then every app and game with an update
    sh.store.setMode("updates")
    ids = [i["id"] for i in sh.store.items]
    assert ids[:2] == ["updates:all", "updates:check"] and {"tv.kodi.Kodi", "steam:2"} <= set(ids)
    # update one app: busy, then gone from the list and the badge map
    u.update({"id": "tv.kodi.Kodi", "name": "Kodi"})
    assert u.busy.get("tv.kodi.Kodi") == "updating"
    assert spin(qapp, until=lambda: not u.has("tv.kodi.Kodi") and not u.busy, timeout=5000)
    assert "tv.kodi.Kodi" not in [i["id"] for i in sh.store.items]
    toasts = []
    u.toast.connect(lambda *a: toasts.append(a))
    u.check({"id": "com.spotify.Client", "name": "Spotify"})
    assert spin(qapp, until=lambda: any(t[0] == "Update available" for t in toasts), timeout=4000)


def test_android_apps_become_tiles(tmp_path):
    from faction_shell.backend import android_apps
    listing = tmp_path / "android-apps.json"
    banner = tmp_path / "com.cbs.ott.png"
    banner.write_bytes(b"png")
    listing.write_text(json.dumps([{"package": "com.cbs.ott", "name": "Paramount+", "tv": True, "banner": str(banner)},
                                   {"package": "org.xbmc.kodi", "name": "Kodi", "tv": True}]))
    desk = tmp_path / "applications"
    desk.mkdir()
    (desk / "waydroid.com.spotify.music.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Spotify\n\n[Desktop Action app-settings]\nName=App Settings\n")
    (desk / "waydroid.org.xbmc.kodi.desktop").write_text("[Desktop Entry]\nName=Kodi (desktop)\n")
    (desk / "waydroid.com.example.hidden.desktop").write_text("[Desktop Entry]\nName=Hidden\nNoDisplay=true\n")
    (desk / "waydroid.com.android.vending.desktop").write_text("[Desktop Entry]\nName=Android part\n")
    (desk / "waydroid.com.google.android.tv.remote.service.desktop").write_text("[Desktop Entry]\nName=Android TV Remote\n")
    (desk / "waydroid.com.example.pkg.desktop").write_text("[Desktop Entry]\nName=Installed as package\n")
    icons = tmp_path / "icons"
    icons.mkdir()
    (icons / "com.cbs.ott.png").write_bytes(b"png")
    tiles = android_apps(listing, desk, icons, skip={"com.example.pkg"})
    assert [t["name"] for t in tiles] == ["Kodi", "Paramount+", "Spotify"]
    p = tiles[1]
    assert p["id"] == "android:com.cbs.ott" and p["icon"] == str(icons / "com.cbs.ott.png")
    assert p["action"] == {"type": "android", "package": "com.cbs.ott"} and not p["builtin"]
    assert tiles[0]["icon"] == "android"                  # no icon yet: the Android glyph
    assert p["banner"] == str(banner) and tiles[0]["banner"] == ""   # Android TV's own tile, when the app has one
    assert android_apps(tmp_path / "none.json", tmp_path / "none", icons) == []


def _android_shell(tmp_path, monkeypatch, tracked):
    import faction_shell.backend as be
    sh = make_shell(tmp_path)
    sh.start()
    sh._mock = False
    started, shown = [], []
    monkeypatch.setattr(be.shutil, "which", lambda c: "/usr/bin/" + c)
    monkeypatch.setattr(be, "android_initialized", lambda *a: True)
    monkeypatch.setattr(be, "_start", lambda argv: started.append(argv) or 4242)
    monkeypatch.setattr(sh.providers, "tracked", lambda key: tracked and key == "builtin:waydroid")
    monkeypatch.setattr(sh, "_via_gamescope", lambda key, name, argv: shown.append((key, argv)) or True)
    monkeypatch.setattr(sh.providers, "android_thaw", lambda hold_s, cb: cb(True))
    # The tile shows Android once the app is in front (waydroid-setup's top-app file); by default
    # here it already is, and timers run at once.
    top = tmp_path / "android-top"
    top.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(be, "ANDROID_TOP_PKG", top)
    sh._test_top = top
    sh._test_timers = []

    class Timer(be.QTimer):
        @staticmethod
        def singleShot(ms, fn):
            sh._test_timers.append(fn)

    monkeypatch.setattr(be, "QTimer", Timer)
    return sh, started, shown


def _run_timers(sh, limit=200):
    for _ in range(limit):
        if not sh._test_timers:
            return
        sh._test_timers.pop(0)()


def test_android_tile_starts_android_with_that_app(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=False)
    sh.launch({"id": "android:com.cbs.ott", "name": "Paramount+",
               "action": {"type": "android", "package": "com.cbs.ott"}})
    assert shown == [("builtin:waydroid", ["/usr/libexec/faction/waydroid-launch", "app", "launch", "com.cbs.ott"])]
    assert started == [] and sh._android_direct


def test_android_tile_switches_a_running_android_to_that_app(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    opening = []
    sh.launching.connect(opening.append)
    sh._test_top.write_text("com.google.android.tvlauncher\n")      # Android's home screen behind Faction
    sh.launchApp("android:com.cbs.ott", "Paramount+")      # remote button / recents use the tile id
    assert opening == ["Paramount+"]                       # Faction's Opening screen, not Android's home
    assert len(started) == 1 and started[0][0] == "sh"
    assert started[0][3:5] == ["/usr/libexec/faction/android-apps", "com.cbs.ott"]
    assert sh._android_direct
    sh._test_timers.pop(0)()                               # still the launcher: keep waiting
    assert shown == []
    sh._test_top.write_text("com.cbs.ott\n")              # the app is on screen
    _run_timers(sh)
    assert shown == [("builtin:waydroid", ["/usr/libexec/faction/waydroid-launch"])]


def test_android_tile_shows_android_after_a_time_limit(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    sh._test_top.write_text("com.google.android.tvlauncher\n")
    monkeypatch.setattr(sh, "ANDROID_SHOW_MAX_S", 0.0)
    sh.launchAndroid("com.cbs.ott", "Paramount+")
    assert shown == [("builtin:waydroid", ["/usr/libexec/faction/waydroid-launch"])]   # never stuck


def test_back_on_opening_screen_keeps_android_hidden(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    sh._test_top.write_text("com.google.android.tvlauncher\n")
    sh.launchAndroid("com.cbs.ott", "Paramount+")
    sh.cancelLaunch()
    sh._test_top.write_text("com.cbs.ott\n")
    _run_timers(sh)
    assert shown == []


def test_android_tile_old_way_when_turned_off(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    sh.settings._values["android.apps_own"] = False
    sh.launchAndroid("com.cbs.ott", "Paramount+")
    assert shown == [("builtin:waydroid", ["/usr/libexec/faction/waydroid-launch"])]   # window first
    assert started[0][3:5] == ["/usr/libexec/faction/android-apps", "com.cbs.ott"]


def test_home_from_an_android_tile_app_goes_straight_to_faction(qapp, tmp_path, monkeypatch):
    import faction_shell.backend as be
    sh = make_shell(tmp_path)
    sh.start()
    monkeypatch.setattr(be, "android_in_app", lambda: True)
    sh._android_direct = True
    sh._set_front("builtin:waydroid")
    sh._home_at = -1e9
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert sh._front_id is None                       # no stop on Android's home screen
    # The Android Apps tile (Android's own home screen) keeps the two-step Home
    sh._builtin("waydroid", {"name": "Android Apps"})
    assert not sh._android_direct


def test_android_tile_app_shows_as_itself_in_open_apps(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=False)
    tile = {"id": "android:com.cbs.ott", "name": "Paramount+", "icon": "/icons/com.cbs.ott.png", "color": "#0064ff",
            "action": {"type": "android", "package": "com.cbs.ott"}}
    sh.apps._apps.append(tile)
    sh.launch(tile)
    r = sh._recent_item({"id": "builtin:waydroid", "title": "Android Apps", "kind": "app"})
    assert r["title"] == "Paramount+" and r["image"] == "/icons/com.cbs.ott.png"
    sh._builtin("waydroid", {"name": "Android Apps"})      # Android's own home screen: Android Apps again
    r = sh._recent_item({"id": "builtin:waydroid", "title": "Android Apps", "kind": "app"})
    assert r["title"] == "Android Apps" and r["icon"] == "android"


def test_opening_screen_shows_the_apps_own_picture(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=False)
    sh.launch({"id": "android:com.cbs.ott", "name": "Paramount+", "icon": "/icons/com.cbs.ott.png",
               "action": {"type": "android", "package": "com.cbs.ott"}})
    assert sh.launchIcon == "/icons/com.cbs.ott.png"
    sh.launch({"id": "faction.store", "name": "Store", "icon": "store", "action": {"type": "navigate", "page": "store"}})
    assert sh.launchIcon == ""                            # a glyph name isn't a picture


def test_android_recs_on_home():
    from faction_shell.androidrecs import home_parts, merge_continue, channels
    data = {"watch_next": [{"id": "android:w1", "title": "Ep", "package": "tv.twitch.android.app",
                            "openable": True, "wide": True}],
            "watchlist": [{"id": "android:w2", "title": "Later", "package": "com.vod"}],
            "channels": [{"key": f"com.vod:Row {n}", "package": "com.vod", "title": f"Row {n}",
                          "items": [{"id": f"android:p{n}", "title": "x", "package": "com.vod", "wide": False}]}
                         for n in range(8)]}
    names = {"tv.twitch.android.app": "Twitch", "com.vod": "Vod"}
    cont, extra, rows = home_parts(data, names, {})
    assert cont[0]["action"] == {"type": "androidrec", "id": "android:w1", "package": "tv.twitch.android.app",
                                 "openable": True, "app": "Twitch"}
    assert cont[0]["subtitle"] == "Twitch"
    assert extra[0]["id"] == "android.watchlist"
    assert len(rows) == 6 and rows[0]["title"] == "Vod: Row 0" and rows[0]["style"] == "poster"
    cont2, _, rows2 = home_parts(data, names, {"android.hidden_rows": ["com.vod:Row 0"], "android.watch_next": False})
    assert cont2 == [] and rows2[0]["title"] == "Vod: Row 1"
    assert home_parts(data, names, {"android.home_rows": False}) == ([], [], [])
    assert home_parts({}, names, {}) == ([], [], [])
    jf = [{"id": "jellyfin.resume", "title": "Continue Watching", "items": [{"id": "j1"}]}]
    merged = merge_continue(jf, cont)
    assert [i["id"] for i in merged[0]["items"]] == ["j1", "android:w1"] and merged[0]["id"] == "jellyfin.resume"
    assert merge_continue([], cont)[0]["id"] == "android.continue"
    assert merge_continue(jf, []) is jf
    assert channels(data, names)[0] == {"key": "com.vod:Row 0", "title": "Row 0", "app": "Vod"}


def test_android_entry_from_home_opens_that_entry(qapp, tmp_path, monkeypatch):
    item = {"id": "android:w12", "title": "Stream", "action": {"type": "androidrec", "id": "android:w12",
            "package": "tv.twitch.android.app", "openable": True, "app": "Twitch"}}
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=False)
    sh.launch(item)
    assert shown == [("builtin:waydroid", ["/usr/libexec/faction/waydroid-launch", "app", "open",
                                           "tv.twitch.android.app", "android:w12"])]
    sh, started, shown = _android_shell(tmp_path / "b", monkeypatch, tracked=True)
    sh.launch(item)
    assert started[0][3:6] == ["/usr/libexec/faction/android-recs", "android:w12", "tv.twitch.android.app"]
    sh, started, shown = _android_shell(tmp_path / "c", monkeypatch, tracked=False)
    sh.launch(dict(item, action=dict(item["action"], openable=False)))     # no link: just the app
    assert shown[0][1][-2:] == ["launch", "tv.twitch.android.app"]


def test_android_apps_are_their_own_entries_in_open_apps(qapp, tmp_path, monkeypatch):
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    for pkg, name in (("com.cbs.ott", "Paramount+"), ("com.google.android.youtube.tv", "YouTube")):
        sh.apps._apps.append({"id": "android:" + pkg, "name": name, "icon": f"/i/{pkg}.png", "banner": f"/b/{pkg}.png",
                              "color": "#123456", "action": {"type": "android", "package": pkg}})
    monkeypatch.setattr(sh.providers, "focus_shell", lambda cb: cb(True))
    monkeypatch.setattr(sh.providers, "running_apps",
                        lambda cb: cb([{"id": "builtin:waydroid", "title": "Android Apps", "kind": "app", "front": True}]))
    sh._builtin("waydroid", {"name": "Android Apps"})          # Android itself first
    sh.launchAndroid("com.cbs.ott", "Paramount+")
    sh.launchAndroid("com.google.android.youtube.tv", "YouTube")
    sh.openRecents()
    ids = [r["id"] for r in sh.recents]
    assert ids[0] == "android:com.google.android.youtube.tv" and sh.recents[0]["front"]   # on screen now
    assert set(ids) == {"android:com.google.android.youtube.tv", "android:com.cbs.ott", "builtin:waydroid"}
    assert next(r for r in sh.recents if r["id"] == "android:com.cbs.ott")["image"] == "/b/com.cbs.ott.png"
    # Picking Paramount+ switches Android to it
    started.clear()
    sh.switchToApp("android:com.cbs.ott")
    assert started[-1][3:5] == ["/usr/libexec/faction/android-apps", "com.cbs.ott"]
    # Closing YouTube closes only that app; Android keeps running
    quit_calls = []
    monkeypatch.setattr(sh.providers, "quit_app", lambda aid, cb=None: quit_calls.append(aid))
    started.clear()
    sh.quitApp("android:com.google.android.youtube.tv")
    assert started == [["/usr/libexec/faction/android-recs", "stop", "com.google.android.youtube.tv"]]
    assert quit_calls == []
    # Android itself, picked while an app is in front: its home screen
    started.clear()
    sh.switchToApp("builtin:waydroid")
    assert ["/usr/libexec/faction/android-recs", "home"] in started and not sh._android_direct
    # Closing the last entries closes Android
    sh.quitApp("builtin:waydroid")
    assert quit_calls == []
    sh.quitApp("android:com.cbs.ott")
    assert quit_calls == ["builtin:waydroid"]


def test_back_out_of_a_tile_opened_android_app_goes_to_faction_home(qapp, tmp_path, monkeypatch):
    import faction_shell.backend as be
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    home, top = tmp_path / "android-home", tmp_path / "android-top"
    monkeypatch.setattr(be, "ANDROID_HOME_PKG", home)
    monkeypatch.setattr(be, "ANDROID_TOP_PKG", top)
    went_home = []
    monkeypatch.setattr(sh, "_go_home", lambda: went_home.append(True))
    home.write_text("com.google.android.tvlauncher\n")
    top.write_text("com.google.android.tvlauncher\n")
    sh.launchAndroid("com.cbs.ott", "Paramount+")
    sh._android_back_out()                      # Android's launcher before the app came up: not a Back
    assert went_home == [] and sh._android_direct
    top.write_text("com.cbs.ott\n")
    sh._android_back_out()                      # the app is on screen
    assert went_home == []
    top.write_text("com.google.android.tvlauncher\n")
    sh._android_back_out()                      # Back on its first screen: the launcher would show
    assert went_home == [True] and not sh._android_direct
    assert "com.cbs.ott" not in sh._android_opened
    sh._android_back_out()                      # once
    assert went_home == [True]


def test_back_out_ignores_missing_android_state(qapp, tmp_path, monkeypatch):
    import faction_shell.backend as be
    sh, started, shown = _android_shell(tmp_path, monkeypatch, tracked=True)
    monkeypatch.setattr(be, "ANDROID_HOME_PKG", tmp_path / "nope-home")
    monkeypatch.setattr(be, "ANDROID_TOP_PKG", tmp_path / "nope-top")
    monkeypatch.setattr(sh, "_go_home", lambda: pytest.fail("went home without knowing what Android shows"))
    sh.launchAndroid("com.cbs.ott", "Paramount+")
    sh._android_back_out()
