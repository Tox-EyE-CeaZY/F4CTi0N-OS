"""faction.sound: the leveling/EQ filter graph and how the shell's apply starts, updates and stops it."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from faction import sound  # noqa: E402
from faction.common import paths  # noqa: E402
from faction.sound import graph  # noqa: E402
from faction.sound import __main__ as cli  # noqa: E402


# ---------------------------------------------------------------- graph

def _graph_names(conf: str):
    nodes = set(re.findall(r"name = (\w+) label", conf))
    links = re.findall(r'output = "(\w+):[^"]+" input = "(\w+):[^"]+"', conf)
    return nodes, links


@pytest.mark.parametrize("limiter", ["ffmpeg", "clamp"])
def test_render_is_one_smart_filter_with_consistent_links(limiter):
    conf = graph.render(graph.controls("normal", True, [3] * 10), limiter)
    assert "filter.smart     = true" in conf and 'node.name        = "faction.sound.in"' in conf
    assert "media.class      = Audio/Sink" in conf
    nodes, links = _graph_names(conf)
    assert links and all(a in nodes and b in nodes for a, b in links)
    assert {f"eq{ch}{i}" for ch in "LR" for i in range(1, 11)} <= nodes
    assert ("alimiter" in conf) == (limiter == "ffmpeg")
    assert conf.count("{") == conf.count("}") and conf.count("[") == conf.count("]")


def test_graph_shape_does_not_depend_on_settings():
    # Same shape = every mode/EQ change applies live, without a gap in the sound.
    strip = lambda s: re.sub(r'control = \{[^}]*\}', "", s)  # noqa: E731
    a = graph.render(graph.controls("off", False, []))
    b = graph.render(graph.controls("night", True, [12, -12, 3, 0, 0, 0, 0, 0, 5, 1]))
    assert strip(a) == strip(b)


def test_controls_modes_and_eq_headroom():
    off = graph.controls("off", False, [])
    assert off["slowClamp:Min"] == off["slowClamp:Max"] == off["catchClamp:Min"] == 1.0
    assert off["preL:Mult"] == 1.0 and off["eqL3:Gain"] == 0.0

    normal = graph.controls("normal", False, [])
    assert normal["slowGain:Target LUFS"] == -18.0
    assert normal["slowClamp:Max"] == pytest.approx(graph.db(10)) and normal["slowClamp:Min"] < 1
    assert normal["catchClamp:Max"] == 1.0          # the fast stage only ever turns down
    assert normal["catchGain:Target LUFS"] > normal["slowGain:Target LUFS"]

    night = graph.controls("night", False, [])
    assert night["catchGain:Target LUFS"] < normal["catchGain:Target LUFS"]

    eq = graph.controls("off", True, [6, 0, 0, 0, 0, 0, 0, 0, 0, 40])   # 40 is clamped to 12
    assert eq["eqR10:Gain"] == 12.0 and eq["eqL1:Gain"] == 6.0
    assert eq["preL:Mult"] == pytest.approx(graph.db(-12))
    assert graph.controls("off", False, [6] * 10)["eqL1:Gain"] == 0.0    # EQ off = flat


def test_params_pod_is_pw_cli_props():
    pod = graph.params_pod({"eqL1:Gain": 3.0, "slowGain:Target LUFS": -18.0})
    assert pod == '{ params = [ "eqL1:Gain" 3 "slowGain:Target LUFS" -18 ] }'


# ---------------------------------------------------------------- apply

class FakeSystem:
    def __init__(self, active=False, healthy=True):
        self.active, self.healthy, self.calls = active, healthy, []
        self.healthy_after = {}

    def __call__(self, argv):
        self.calls.append(argv)
        ok = subprocess.CompletedProcess(argv, 0, "", "")
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return subprocess.CompletedProcess(argv, 0 if self.active else 3, "", "")
        if argv[:3] == ["systemctl", "--user", "show"]:
            h = self.healthy
            return subprocess.CompletedProcess(argv, 0, f"ActiveState={'active' if h else 'activating'}\n"
                                                        f"NRestarts={0 if h else 2}\n", "")
        if argv[:2] == ["systemctl", "--user"] and argv[2] == "stop":
            self.active = False
        if argv[0] == "systemd-run":
            self.active = True
            self.healthy = self.healthy_after.get("next", self.healthy)
        return ok

    def ran(self, name):
        return [c for c in self.calls if c[0] == name or c[:3] == ["systemctl", "--user", name]]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RUNTIME", tmp_path / "run")
    monkeypatch.setattr(paths, "CONFIG", tmp_path / "cfg")
    monkeypatch.setattr(paths, "SETTINGS", tmp_path / "cfg" / "settings.json")
    monkeypatch.setattr(paths, "SYSTEM_CONFIG", tmp_path / "etc")
    monkeypatch.setattr(paths, "DATA", tmp_path / "data")
    monkeypatch.setattr(paths, "APP_DATA", tmp_path / "data" / "appdata")
    monkeypatch.setattr(paths, "REMOTES", tmp_path / "cfg" / "remotes")
    monkeypatch.setattr(sound, "has_ffmpeg_plugin", lambda: True)
    return tmp_path


def cfg(leveling="normal", enabled=False, gains=None):
    return {"leveling": leveling, "eq": sound.normalize_eq({"enabled": enabled, "gains": gains or []})}


def test_default_is_leveling_on(home):
    assert sound.load()["leveling"] == "normal"
    assert sound.wanted(sound.load())


def test_nothing_runs_when_leveling_off_and_eq_flat(home):
    sysd = FakeSystem(active=True)
    sound.apply(cfg("off", True, [0] * 10), run=sysd, sleep=lambda s: None)
    assert sysd.ran("stop") and not sysd.ran("systemd-run")


def test_first_apply_starts_a_transient_unit_in_the_tv_session(home):
    sysd = FakeSystem()
    st = sound.apply(cfg(), run=sysd, sleep=lambda s: None)
    (run,) = sysd.ran("systemd-run")
    assert "--user" in run and f"--unit={sound.UNIT}" in run and "PartOf=faction-tv.target" in run
    assert run[-3:] == ["pipewire", "-c", str(home / "run" / "sound-filter.conf")]
    assert "alimiter" in (home / "run" / "sound-filter.conf").read_text()
    assert st["running"] and st["limiter"] == "ffmpeg"


def test_changes_apply_live_without_restarting(home):
    sysd = FakeSystem()
    sound.apply(cfg(), run=sysd, sleep=lambda s: None)
    sysd.calls.clear()
    sound.apply(cfg("night", True, [4] + [0] * 9), run=sysd, sleep=lambda s: None)
    assert not sysd.ran("systemd-run")
    (live,) = sysd.ran("pw-cli")
    assert live[:4] == ["pw-cli", "set-param", "faction.sound.in", "Props"]
    assert '"eqL1:Gain" 4' in live[4] and '"slowGain:Target LUFS" -20' in live[4]
    # the file follows, so a restart comes back the same
    assert "Gain\" = 4" in (home / "run" / "sound-filter.conf").read_text()


def test_falls_back_to_hard_ceiling_when_ffmpeg_limiter_fails(home):
    sysd = FakeSystem(healthy=False)
    sysd.healthy_after["next"] = False
    sound.apply(cfg(), run=sysd, sleep=lambda s: None)
    assert len(sysd.ran("systemd-run")) == 2
    conf = (home / "run" / "sound-filter.conf").read_text()
    assert "alimiter" not in conf and "limitL" in conf
    assert json.loads((home / "run" / "sound-filter.json").read_text())["limiter"] == "clamp"


def test_cli_validates_and_saves(home, monkeypatch, capsys):
    monkeypatch.setattr(sound, "apply", lambda *a, **k: {"ok": True})
    assert cli.main(["eq", "set", "1,2,3,4,5,6,7,8,9,10", "--preset", "custom"]) == 0
    saved = json.loads((home / "cfg" / "settings.json").read_text())
    assert saved["sound.eq"] == {"enabled": True, "preset": "custom", "gains": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]}
    assert cli.main(["leveling", "night"]) == 0
    assert json.loads((home / "cfg" / "settings.json").read_text())["sound.leveling"] == "night"
    with pytest.raises(SystemExit):
        cli.main(["eq", "set", "1,2"])
    with pytest.raises(ValueError):
        sound.save({"sound.leveling": "loud"})
