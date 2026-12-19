"""Jellyfin LAN discovery: UDP broadcast 'Who is JellyfinServer?' to port 7359."""
from __future__ import annotations

import json
import socket
import time

PORT = 7359
PROBE = b"Who is JellyfinServer?"


def parse_reply(data: bytes) -> dict | None:
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(obj, dict) or not obj.get("Address") or not obj.get("Id"):
        return None
    return {
        "id": obj["Id"],
        "name": obj.get("Name") or obj["Address"],
        "address": obj["Address"].rstrip("/"),
        "endpoint": obj.get("EndpointAddress"),
    }


def discover(timeout: float = 2.0, targets: tuple[str, ...] = ("255.255.255.255",),
             sock: socket.socket | None = None) -> list[dict]:
    """Return servers that answered within `timeout` seconds, de-duplicated by server id."""
    own = sock is None
    if own:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    found: dict[str, dict] = {}
    try:
        for t in targets:
            try:
                sock.sendto(PROBE, (t, PORT))
            except OSError:
                pass
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            sock.settimeout(left)
            try:
                data, _ = sock.recvfrom(4096)
            except (socket.timeout, OSError):
                break
            srv = parse_reply(data)
            if srv:
                found.setdefault(srv["id"], srv)
    finally:
        if own:
            sock.close()
    return list(found.values())
