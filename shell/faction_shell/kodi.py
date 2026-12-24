"""Is Kodi playing? Pause/play it. Through Kodi's own JSON-RPC on localhost TCP 9090.

Kodi under gamescope runs on X11 and keeps the screen awake with XResetScreenSaver, which nothing
here sees, and it publishes no MPRIS. So the shell's idle timer would black out a Kodi movie.
Kodi's JSON-RPC TCP server is on by default ("Allow remote control from applications on this
system", services.esenabled) and listens on localhost only; the Flathub build shares the network
namespace, so 127.0.0.1:9090 reaches it. No Kodi running = connection refused, which is instant.

Blocking calls: run them off the UI thread (Providers.run).
"""
from __future__ import annotations

import json
import os
import socket

HOST = "127.0.0.1"
PORT = int(os.environ.get("FACTION_KODI_PORT", "9090"))
TIMEOUT_S = 1.0


def rpc(method: str, params: dict | None = None, port: int | None = None):
    """One JSON-RPC call. Returns its result, or None if Kodi isn't there or answered an error."""
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params:
        req["params"] = params
    try:
        with socket.create_connection((HOST, port or PORT), timeout=TIMEOUT_S) as s:
            s.sendall(json.dumps(req).encode())
            buf, dec = b"", json.JSONDecoder()
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    return None
                buf += chunk
                text = buf.decode("utf-8", "replace").lstrip()
                while text:
                    try:
                        msg, end = dec.raw_decode(text)
                    except ValueError:
                        break                   # not a whole object yet
                    if msg.get("id") == 1:      # skip notifications Kodi pushes on the same socket
                        return msg.get("result")
                    text = text[end:].lstrip()
                buf = text.encode()
    except (OSError, ValueError):
        return None


def playing(port: int | None = None) -> list[int]:
    """Ids of Kodi players that are playing right now (speed != 0). [] if none or no Kodi."""
    out = []
    for p in rpc("Player.GetActivePlayers", port=port) or []:
        pid = p.get("playerid")
        if pid is None:
            continue
        props = rpc("Player.GetProperties", {"playerid": pid, "properties": ["speed"]}, port=port) or {}
        if props.get("speed"):
            out.append(pid)
    return out


def set_paused(ids: list[int], paused: bool, port: int | None = None):
    for pid in ids or []:
        rpc("Player.PlayPause", {"playerid": pid, "play": not paused}, port=port)
