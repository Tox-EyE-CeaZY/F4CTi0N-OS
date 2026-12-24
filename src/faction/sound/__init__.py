"""System-wide sound: volume leveling and equalizer for everything the TV plays.

Settings (per profile, settings.json):
  sound.leveling = "normal" | "night" | "off"     (default normal)
  sound.eq       = {"enabled": bool, "preset": str, "gains": [10 x dB, -12..12]}

The filter itself is graph.py. It runs as its own small PipeWire process in a transient user
unit (faction-sound.service, part of faction-tv.target, so Desktop mode costs nothing), started
by the shell at login and on every change: no unit file or config in the image, so all of this
ships as a Faction app update. When leveling is off and the EQ is off or flat, nothing runs.

Changes that keep the filter's shape (every mode and EQ change) are applied live with
`pw-cli set-param`, so the sound never drops out; the config file is rewritten too so a restart
comes back the same. If the filter fails to start, WirePlumber links apps straight to the output
as before: the worst case is no leveling, never no sound.

CLI: faction-sound (src/faction/sound/__main__.py).
"""
from __future__ import annotations

import glob
import hashlib
import json
import logging
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

from faction.common import paths, settings as store

from . import graph

log = logging.getLogger("faction.sound")

UNIT = "faction-sound.service"
MODES = ("normal", "night", "off")
DEFAULT_MODE = "normal"
FFMPEG_PLUGIN_GLOBS = ("/usr/lib*/spa-0.2/filter-graph/libspa-filter-graph-plugin-ffmpeg.so",
                       "/usr/lib/*/spa-0.2/filter-graph/libspa-filter-graph-plugin-ffmpeg.so")

Runner = Callable[[list[str]], subprocess.CompletedProcess]


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    exe = shutil.which(argv[0])
    if not exe:
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]} not found")
    try:
        return subprocess.run([exe, *argv[1:]], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(argv, 1, "", str(e))


# ---------------------------------------------------------------- settings

def normalize_eq(eq) -> dict:
    eq = eq if isinstance(eq, dict) else {}
    gains = eq.get("gains") if isinstance(eq.get("gains"), list) else []
    gains = [round(graph.clamp_db(g), 1) for g in (gains + [0.0] * 10)[:10]]
    preset = eq.get("preset") if isinstance(eq.get("preset"), str) else "flat"
    return {"enabled": bool(eq.get("enabled")), "preset": preset[:40], "gains": gains}


def load() -> dict:
    s = store.load()
    mode = s.get("sound.leveling", DEFAULT_MODE)
    return {"leveling": mode if mode in MODES else DEFAULT_MODE, "eq": normalize_eq(s.get("sound.eq"))}


def wanted(cfg: dict) -> bool:
    eq = cfg["eq"]
    return cfg["leveling"] != "off" or (eq["enabled"] and any(g != 0 for g in eq["gains"]))


def values(cfg: dict) -> dict[str, float]:
    return graph.controls(cfg["leveling"], cfg["eq"]["enabled"], cfg["eq"]["gains"])


# ---------------------------------------------------------------- runtime files

def _conf() -> Path:
    return paths.RUNTIME / "sound-filter.conf"


def _state() -> Path:
    return paths.RUNTIME / "sound-filter.json"


def _read_state() -> dict:
    try:
        return json.loads(_state().read_text())
    except (OSError, ValueError):
        return {}


def has_ffmpeg_plugin() -> bool:
    return any(glob.glob(p) for p in FFMPEG_PLUGIN_GLOBS)


def _shape(limiter: str) -> str:
    """Hash of the graph with neutral values: same shape = live update possible."""
    return hashlib.sha256(graph.render(graph.controls("off", False, []), limiter).encode()).hexdigest()[:16]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


# ---------------------------------------------------------------- unit control

def running(run: Runner = _run) -> bool:
    return run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode == 0


def _healthy(run: Runner) -> bool:
    r = run(["systemctl", "--user", "show", "-p", "ActiveState,NRestarts", UNIT])
    props = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    return props.get("ActiveState") == "active" and props.get("NRestarts", "0") == "0"


def stop(run: Runner = _run) -> None:
    run(["systemctl", "--user", "stop", UNIT])
    run(["systemctl", "--user", "reset-failed", UNIT])


def _start(conf: Path, run: Runner) -> bool:
    stop(run)
    r = run(["systemd-run", "--user", f"--unit={UNIT}", "--collect",
             "--description=F4CTi0N sound (volume leveling and equalizer)",
             "-p", "PartOf=faction-tv.target", "-p", "After=pipewire.service wireplumber.service",
             "-p", "Restart=on-failure", "-p", "RestartSec=3",
             "pipewire", "-c", str(conf)])
    if r.returncode != 0:
        log.warning("sound: couldn't start the filter: %s", (r.stderr or "").strip()[:200])
    return r.returncode == 0


def apply(cfg: dict | None = None, run: Runner = _run, sleep: Callable[[float], None] = time.sleep) -> dict:
    """Make the running filter match the settings. Returns status()."""
    cfg = cfg or load()
    if not wanted(cfg):
        if running(run):
            stop(run)
            log.info("sound: leveling off and EQ flat, filter stopped")
        return status(cfg, run)

    st = _read_state()
    limiter = st.get("limiter") or ("ffmpeg" if has_ffmpeg_plugin() else "clamp")
    vals = values(cfg)
    conf = _conf()
    shape = _shape(limiter)
    is_running = running(run)
    _write(conf, graph.render(vals, limiter))

    if is_running and st.get("shape") == shape:
        r = run(["pw-cli", "set-param", graph.IN_NODE, "Props", graph.params_pod(vals)])
        if r.returncode == 0:
            return status(cfg, run)
        log.info("sound: live update failed (%s), restarting the filter", (r.stderr or "").strip()[:120])

    if _start(conf, run):
        sleep(2.0)
        if limiter == "ffmpeg" and not _healthy(run):
            # PipeWire's FFmpeg filter plugin didn't load (missing or mismatched): hard ceiling.
            log.warning("sound: FFmpeg limiter unavailable, using a hard ceiling")
            limiter, shape = "clamp", _shape("clamp")
            _write(conf, graph.render(vals, limiter))
            _start(conf, run)
    _write(_state(), json.dumps({"limiter": limiter, "shape": shape}))
    return status(cfg, run)


def save(changes: dict) -> dict:
    """Store sound.* settings (validated) and apply them."""
    clean = {}
    if "sound.leveling" in changes:
        if changes["sound.leveling"] not in MODES:
            raise ValueError(f"leveling must be one of {', '.join(MODES)}")
        clean["sound.leveling"] = changes["sound.leveling"]
    if "sound.eq" in changes:
        clean["sound.eq"] = normalize_eq(changes["sound.eq"])
    store.save(clean)
    return apply()


def status(cfg: dict | None = None, run: Runner = _run) -> dict:
    cfg = cfg or load()
    return {"leveling": cfg["leveling"], "eq": cfg["eq"], "running": running(run),
            "limiter": _read_state().get("limiter", ""), "bands": list(graph.EQ_FREQS),
            "max_db": graph.EQ_MAX_DB, "modes": list(MODES)}
