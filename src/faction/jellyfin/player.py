"""Play Jellyfin items.

Default: mpv (fast, works on lite tier, any codec, no server transcode) with resume position,
external subtitles and progress reports back to the server so 'Continue Watching' stays in sync.
Alternative: Jellyfin Media Player Flatpak (settings 'jellyfin.player' = 'jmp').
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ..common import paths, settings
from .client import JellyfinClient, JellyfinError, resume_seconds

JMP_FLATPAK = "com.github.iwalton3.jellyfin-media-player"
REPORT_EVERY_S = 10


def mpv_command(c: JellyfinClient, item: dict, ipc_path: str, start_s: float = 0,
                tier: str = "full") -> list[str]:
    is_audio = item.get("MediaType") == "Audio" or item.get("Type") == "Audio"
    url = c.audio_url(item["Id"]) if is_audio else c.stream_url(item["Id"])
    title = item.get("Name", "")
    if item.get("SeriesName"):
        title = f"{item['SeriesName']} — {title}"
    cmd = ["mpv", "--fs", "--no-terminal", f"--input-ipc-server={ipc_path}",
           f"--force-media-title={title}", "--keep-open=no",
           "--hwdec=auto-safe", "--input-default-bindings=yes"]
    if paths.MPV_INPUT_CONF.is_file():
        cmd.append(f"--input-conf={paths.MPV_INPUT_CONF}")
    if tier == "lite":
        cmd += ["--vo=gpu", "--profile=fast"]
    if is_audio:
        cmd += ["--force-window=yes", "--audio-display=embedded-first"]
    if start_s > 5:
        cmd.append(f"--start={int(start_s)}")
    for sub in c.subtitle_urls(item):
        cmd.append(f"--sub-file={sub}")
    cmd.append(url)
    return cmd


class MpvIPC:
    def __init__(self, path: str):
        self.path = path
        self.sock: socket.socket | None = None
        self._rid = 0

    def connect(self, wait_s: float = 10) -> bool:
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(self.path)
                s.settimeout(2)
                self.sock = s
                return True
            except OSError:
                time.sleep(0.2)
        return False

    def get(self, prop: str):
        if not self.sock:
            return None
        self._rid += 1
        self.sock.sendall(json.dumps({"command": ["get_property", prop], "request_id": self._rid}).encode() + b"\n")
        buf = b""
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    return None
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for ln in lines:
                    try:
                        msg = json.loads(ln)
                    except ValueError:
                        continue
                    if msg.get("request_id") == self._rid:
                        return msg.get("data") if msg.get("error") == "success" else None
        except OSError:
            return None

    def close(self):
        if self.sock:
            self.sock.close()


def play(c: JellyfinClient, item_id: str, resume: bool = True, tier: str | None = None,
         wait: bool = True) -> subprocess.Popen:
    """Start playback. With wait=True blocks until mpv exits (run it in a thread from the shell)."""
    cfg = settings.load()
    if cfg.get("jellyfin.player") == "jmp":
        return subprocess.Popen(["flatpak", "run", JMP_FLATPAK, "--fullscreen"])

    item = c.item(item_id)
    start = resume_seconds(item) if resume else 0
    tier = tier or os.environ.get("FACTION_TIER", "full")
    rundir = paths.RUNTIME if paths.RUNTIME.parent.exists() else Path(tempfile.gettempdir())
    rundir.mkdir(parents=True, exist_ok=True)
    ipc = str(rundir / f"mpv-jf-{os.getpid()}.sock")
    proc = subprocess.Popen(mpv_command(c, item, ipc, start, tier))

    def track():
        pos = start
        try:
            c.report_start(item_id, start)
        except JellyfinError:
            pass
        m = MpvIPC(ipc)
        if m.connect():
            last = 0.0
            while proc.poll() is None:
                p = m.get("time-pos")
                if isinstance(p, (int, float)):
                    pos = p
                if time.monotonic() - last >= REPORT_EVERY_S:
                    last = time.monotonic()
                    try:
                        c.report_progress(item_id, pos, bool(m.get("pause")))
                    except JellyfinError:
                        pass
                time.sleep(1)
            m.close()
        proc.wait()
        try:
            c.report_stopped(item_id, pos)  # server marks played automatically past ~90%
        except JellyfinError:
            pass
        try:
            os.unlink(ipc)
        except OSError:
            pass

    if wait:
        track()
    else:
        threading.Thread(target=track, daemon=True).start()
    return proc
