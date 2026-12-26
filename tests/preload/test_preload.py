"""When Steam and Android are started in the background (src/faction/preload.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from faction import preload  # noqa: E402

GIB = 1 << 30
ROOMY = {"MemTotal": 16 * GIB, "MemAvailable": 10 * GIB}


def steam_root(tmp_path, remember="1"):
    root = tmp_path / "Steam"
    (root / "config").mkdir(parents=True)
    (root / "steamapps").mkdir()
    (root / "config/loginusers.vdf").write_text(
        '"users"\n{\n\t"7656"\n\t{\n\t\t"AccountName"\t\t"maven"\n'
        f'\t\t"RememberPassword"\t\t"{remember}"\n\t\t"MostRecent"\t\t"1"\n\t}}\n}}\n')
    return root


def test_steam_starts_when_signed_in_and_idle(tmp_path):
    roots = [steam_root(tmp_path)]
    assert preload.steam_reason({}, ROOMY, "full", roots, False, False) is None


def test_steam_reasons_not_to_start(tmp_path):
    roots = [steam_root(tmp_path)]
    assert preload.steam_reason({"steam.preload": False}, ROOMY, "full", roots, False, False)
    assert preload.steam_reason({}, ROOMY, "lite", roots, False, False) == "Lite tier"
    assert preload.steam_reason({}, ROOMY, "full", [], False, False) == "Steam isn't installed"
    assert preload.steam_reason({}, ROOMY, "full", roots, True, False) == "already running"
    assert preload.steam_reason({}, ROOMY, "full", roots, False, True) == "an app is open"
    assert "RAM" in preload.steam_reason({}, {"MemTotal": 3 * GIB, "MemAvailable": 2 * GIB},
                                         "full", roots, False, False)
    assert "low memory" in preload.steam_reason({}, {"MemTotal": 8 * GIB, "MemAvailable": GIB},
                                                "full", roots, False, False)


def test_steam_waits_for_a_remembered_sign_in(tmp_path):
    roots = [steam_root(tmp_path, remember="0")]
    assert preload.steam_reason({}, ROOMY, "full", roots, False, False) == "nobody is signed in to Steam"


class FakeProc:
    def __init__(self, rc):
        self.returncode = rc

    def poll(self):
        return self.returncode


def test_steam_starts_silently_in_a_low_priority_scope():
    calls = []
    unit = preload.start_steam(False, popen=lambda argv, **kw: calls.append(argv) or FakeProc(None),
                               which=lambda n: "/usr/bin/" + n, sleep=lambda s: None, clock=lambda: 42)
    assert unit == "faction-steam-preload-42"
    assert calls[0][:3] == ["systemd-run", "--user", "--scope"]
    assert "CPUWeight=10" in calls[0] and "IOWeight=10" in calls[0]
    assert calls[0][-2:] == ["steam", "-silent"]


def test_steam_starts_without_a_scope_when_systemd_run_fails():
    calls = []
    procs = iter([FakeProc(1), FakeProc(None)])
    unit = preload.start_steam(True, popen=lambda argv, **kw: calls.append(argv) or next(procs),
                               which=lambda n: "/usr/bin/" + n, sleep=lambda s: None)
    assert unit is None
    assert calls[1] == ["flatpak", "run", "com.valvesoftware.Steam", "-silent"]


def test_settle_gives_steam_normal_priority():
    runs = []
    preload.settle_steam("faction-steam-preload-42", run=lambda argv, **kw: runs.append(argv))
    assert runs[0][-3:] == ["faction-steam-preload-42.scope", "CPUWeight=100", "IOWeight=100"]


def android(settings=None, mem=ROOMY, since=300.0, init=True, flavor="tv", freeze=True, tracked=False,
            front=False, tier="full"):
    s = {"android.preload": True} if settings is None else settings
    return preload.android_reason(s, mem, tier, since, init, flavor, freeze, tracked, front)


def test_android_preload_is_off_unless_turned_on():
    assert android(settings={}) == "off (android.preload)"
    assert android() is None


def test_android_reasons_not_to_boot():
    assert android(tier="lite") == "Lite tier"
    assert android(tracked=True) == "already running"
    assert android(init=False) == "Android isn't set up"
    assert android(flavor="") == "Android isn't set up"
    assert android(flavor="tablet") == "Android TV switch not offered yet"
    assert android(settings={"android.preload": True, "android.tv_offered": True}, flavor="tablet") is None
    assert "Pause" in android(freeze=False) or "pausing" in android(freeze=False)
    assert android(since=60.0) == "too soon after start-up"
    assert android(front=True) == "an app is open"
    assert "RAM" in android(mem={"MemTotal": 4 * GIB, "MemAvailable": 3 * GIB})
    assert "low memory" in android(mem={"MemTotal": 8 * GIB, "MemAvailable": 2 * GIB})


def test_never_opened_android_is_dropped_on_low_memory():
    assert preload.should_drop_android({"MemTotal": 8 * GIB, "MemAvailable": GIB // 2})
    assert not preload.should_drop_android({"MemTotal": 8 * GIB, "MemAvailable": 2 * GIB})
    assert not preload.should_drop_android({})


def fake_world(monkeypatch, hidden=(), front=False, client=False, roots=(), tracked=False):
    import faction.games as g
    from faction.games import ingame, launcher, steam
    did = []
    monkeypatch.setattr(g, "hidden_ids", lambda: list(hidden))
    monkeypatch.setattr(g, "quit_game", lambda i: did.append(("quit", i)))
    monkeypatch.setattr(g, "running_apps", lambda: [{"id": "x", "front": front}] if front else [])
    monkeypatch.setattr(g, "is_running", lambda i: tracked)
    monkeypatch.setattr(g, "preload", lambda e: did.append(("preload", e["id"])))
    monkeypatch.setattr(launcher, "tier", lambda: "full")
    monkeypatch.setattr(steam, "steam_roots", lambda: list(roots))
    monkeypatch.setattr(ingame, "steam_client_pids", lambda procs: [1] if client else [])
    monkeypatch.setattr(ingame, "_proc_cmdlines", lambda: {})

    class S:
        def available(self):
            return True

        def freeze_enabled(self):
            return True
    monkeypatch.setattr(ingame, "session", lambda: S())
    monkeypatch.setattr(preload, "android_initialized", lambda: True)
    monkeypatch.setattr(preload, "android_flavor", lambda: "tv")
    monkeypatch.setattr(preload.os, "access", lambda p, m: True)
    monkeypatch.setattr(preload, "start_steam", lambda flat: did.append(("steam", flat)) or "unit")
    return did


def test_tick_starts_steam_and_boots_android(monkeypatch, tmp_path):
    did = fake_world(monkeypatch, roots=[steam_root(tmp_path)])
    settled = []
    r = preload.tick(300.0, settings={"android.preload": True}, mem=lambda: ROOMY, settle=settled.append)
    assert r == {"steam": "started", "android": "started"}
    assert did == [("steam", False), ("preload", "builtin:waydroid")]
    assert settled == ["unit"]


def test_tick_drops_a_never_opened_android_when_memory_is_short(monkeypatch):
    did = fake_world(monkeypatch, hidden=["builtin:waydroid"])
    r = preload.tick(300.0, settings={"android.preload": True},
                     mem=lambda: {"MemTotal": 8 * GIB, "MemAvailable": GIB // 4})
    assert r == {"android": "dropped"}
    assert did == [("quit", "builtin:waydroid")]


def test_tick_leaves_everything_alone_while_an_app_is_open(monkeypatch, tmp_path):
    did = fake_world(monkeypatch, front=True, roots=[steam_root(tmp_path)])
    r = preload.tick(300.0, settings={"android.preload": True}, mem=lambda: ROOMY)
    assert r == {"steam": "an app is open", "android": "an app is open"}
    assert did == []
