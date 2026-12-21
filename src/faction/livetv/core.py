"""Guide cache, Home row and mpv playback for Pluto TV (per profile)."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

from ..common import paths
from .pluto import PlutoClient, PlutoError

log = logging.getLogger("faction.livetv")

HOURS = 6                    # guide window fetched at once
FRESH_S = 30 * 60            # refetch after this
MIN_AHEAD_S = 2 * 3600       # ...or when the cached window ends sooner than this
RECENT_MAX = 12
HOME_ITEMS = 16

_lock = threading.Lock()
_client: PlutoClient | None = None


def _dir() -> Path:
    return paths.DATA / "livetv"


def _read(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _write(path: Path, data, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data))
    os.chmod(tmp, mode)
    tmp.replace(path)


def client() -> PlutoClient:
    """One client per process; its clientID is kept per profile like a browser's would be."""
    global _client
    if _client is None:
        state = _dir() / "device.json"
        cid = _read(state, {}).get("client_id")
        if not cid:
            cid = str(uuid.uuid4())
            try:
                _write(state, {"client_id": cid}, 0o600)
            except OSError:
                pass
        _client = PlutoClient(cid)
    return _client


def _window_start(now: float) -> float:
    return now - now % 1800          # top of the current half hour, like every TV guide


def _trim(data: dict, now: float) -> dict:
    """Drop what already ended; categories in first-seen (channel number) order."""
    chans, cats = [], []
    for ch in data.get("channels", []):
        progs = [p for p in ch.get("programs", []) if p["stop"] > now]
        chans.append(dict(ch, programs=progs))
        if ch.get("category") and ch["category"] not in cats:
            cats.append(ch["category"])
    return dict(data, channels=chans, categories=cats)


def _fresh(data: dict, now: float) -> bool:
    return (now - data.get("fetched", 0) < FRESH_S and data.get("until", 0) - now > MIN_AHEAD_S
            and bool(data.get("channels")))


def fetch(c: PlutoClient, now: float) -> dict:
    chans = c.channels()
    start = _window_start(now)
    progs = c.timelines([ch["id"] for ch in chans], start, HOURS)
    for ch in chans:
        ch["programs"] = progs.get(ch["id"], [])
    return {"fetched": now, "start": start, "until": start + HOURS * 3600, "channels": chans}


def guide(force: bool = False, c: PlutoClient | None = None, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    path = _dir() / "guide.json"
    with _lock:
        cached = _read(path, {})
        if not force and _fresh(cached, now):
            return _trim(cached, now)
        try:
            data = fetch(c or client(), now)
        except PlutoError as e:
            log.warning("pluto guide: %s", e)
            if cached.get("channels"):          # an old guide beats an empty screen
                return dict(_trim(cached, now), error=str(e), stale=True)
            return {"fetched": 0, "channels": [], "categories": [], "error": str(e)}
        try:
            _write(path, data)
        except OSError as e:
            log.warning("guide cache: %s", e)
        return _trim(data, now)


def on_now(ch: dict, now: float) -> dict | None:
    return next((p for p in ch.get("programs", []) if p["start"] <= now < p["stop"]), None)


def remember(channel_id: str) -> None:
    path = _dir() / "recent.json"
    recent = [x for x in _read(path, []) if isinstance(x, str) and x != channel_id]
    try:
        _write(path, ([channel_id] + recent)[:RECENT_MAX])
    except OSError:
        pass


def home_rows(c: PlutoClient | None = None, now: float | None = None) -> list[dict]:
    """'On now' row. Nothing until the person opened the guide once, so a fresh profile
    doesn't talk to Pluto at every boot."""
    if not (_dir() / "guide.json").exists():
        return []
    now = time.time() if now is None else now
    data = guide(c=c, now=now)
    chans = data.get("channels", [])
    if not chans:
        return []
    by_id = {ch["id"]: ch for ch in chans}
    recent = [by_id[i] for i in _read(_dir() / "recent.json", []) if i in by_id]
    picked = recent + [ch for ch in chans if ch not in recent]
    items = []
    for ch in picked:
        p = on_now(ch, now)
        if not p:
            continue
        left = max(1, int((p["stop"] - now) // 60))
        items.append({"id": "pluto:" + ch["id"], "title": p["title"],
                      "subtitle": f"{ch['name']} · {left} min left", "image": p.get("image") or ch.get("logo", ""),
                      "progress": (now - p["start"]) / (p["stop"] - p["start"]), "kind": "live",
                      "source": "pluto", "action": {"type": "livetv", "channel": ch["id"]}})
        if len(items) >= HOME_ITEMS:
            break
    return [{"id": "livetv", "title": "On now · Pluto TV", "style": "wide", "items": items}] if items else []


INPUT_CONF = """\
# F4CTi0N live TV: the remote's channel keys and Up/Down change channel.
# Volume keys belong to the system (shell Volume HUD), never mpv's own volume and OSD bar.
VOLUME_UP ignore
VOLUME_DOWN ignore
MUTE ignore
UP playlist-prev
DOWN playlist-next
PGUP playlist-prev
PGDWN playlist-next
CHANNEL_UP playlist-prev
CHANNEL_DOWN playlist-next
PREV playlist-prev
NEXT playlist-next
ENTER show-text "${media-title}" 3000
KP_ENTER show-text "${media-title}" 3000
ESC quit
BS quit
"""


def player_argv(channel_id: str, channel_ids: list[str] | None = None, c: PlutoClient | None = None,
                names: dict | None = None) -> list[str]:
    """mpv on `channel_id`; `channel_ids` (the guide's current list) become the CH+/CH- playlist.
    Stream URLs carry the session JWT, so the playlist is private to this profile (0600)."""
    c = c or client()
    ids = list(channel_ids or [channel_id])
    if channel_id not in ids:
        ids.insert(0, channel_id)
    if names is None:
        cached = _read(_dir() / "guide.json", {})
        names = {ch["id"]: (f"{ch['number']} · " if ch.get("number") else "") + ch["name"]
                 for ch in cached.get("channels", [])}
    lines = ["#EXTM3U"]
    for cid in ids:
        title = (names.get(cid) or "Pluto TV").replace("\n", " ")
        lines += [f"#EXTINF:-1,{title}", c.stream_url(cid)]
    run = paths.RUNTIME / "livetv"
    run.mkdir(parents=True, exist_ok=True)
    os.chmod(run, 0o700)
    pl, conf = run / "channels.m3u", run / "input.conf"
    _write_text(pl, "\n".join(lines) + "\n", 0o600)
    _write_text(conf, INPUT_CONF, 0o644)
    remember(channel_id)
    return ["mpv", "--fs", "--force-window=yes", "--input-default-bindings=yes", f"--input-conf={conf}",
            "--title=F4CTi0N Live TV", "--keep-open=no", "--osd-playing-msg=${media-title}",
            "--osd-duration=3000", "--osd-bar=no", "--cache=yes", "--demuxer-max-bytes=64MiB",
            "--referrer=https://pluto.tv/", f"--playlist-start={ids.index(channel_id)}", f"--playlist={pl}"]


def _write_text(path: Path, text: str, mode: int) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    tmp.replace(path)
