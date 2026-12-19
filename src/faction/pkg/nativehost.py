"""Chromium native-messaging host for the browser overlay extension.

Host name: org.faction.pkg  (manifest owned by the browser workstream; its "path"
should point to a wrapper running `faction-pkg native-host`).

Protocol: 4-byte little-endian length + UTF-8 JSON, both directions.
  {"cmd":"ping"}                               -> {"ok":true}
  {"cmd":"is_installable","name":"x.faction"}    -> {"ok":true,"installable":bool}
  {"cmd":"inspect","path":"/home/tv/Downloads/x.zip"} -> {"ok":true,"result":{...}}
  {"cmd":"inspect","path":...}  result has risk, warnings, official, needs_confirmation
  {"cmd":"install","path":"...", "choice":N?, "accept_risk":bool}
        -> {"ok":true,"result":{...}}  or {"ok":false,"needs_choice":[...]}
           or {"ok":false,"needs_confirmation":{risk,warnings}}  or {"ok":false,"error":...}
The extension shows the "Install <App>?" prompt (TV overlay) with the warnings before "install",
and sends accept_risk=true only after the user confirmed a prompt that showed them.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from typing import BinaryIO

from faction.common import paths
from . import detect, installer

MAX_MSG = 1024 * 1024


def read_msg(stream: BinaryIO):
    hdr = stream.read(4)
    if len(hdr) < 4:
        return None
    (n,) = struct.unpack("<I", hdr)
    if n > MAX_MSG:
        raise ValueError("message too large")
    return json.loads(stream.read(n).decode("utf-8"))


def write_msg(stream: BinaryIO, obj) -> None:
    data = json.dumps(obj, default=str).encode("utf-8")
    stream.write(struct.pack("<I", len(data)) + data)
    stream.flush()


def _allowed(path: str) -> bool:
    """Only files under ~/Downloads (browser downloads) may be installed from the browser."""
    try:
        p = Path(path).resolve()
        return paths.DOWNLOADS.resolve() in p.parents
    except OSError:
        return False


def _install(path: str, choice, accept: bool) -> dict:
    from . import storage
    try:
        if storage.shared_writable():
            return {"ok": True, "result": installer.install(path, choice, accept_risk=accept).to_json()}
        from . import client
        ok, msg = client.install(path, choice, accept)
    except installer.NeedsChoice as nc:
        return {"ok": False, "needs_choice": nc.candidates}
    except installer.NeedsConfirmation as nc:
        return {"ok": False, "needs_confirmation": nc.assessment}
    except (installer.InstallError, RuntimeError, OSError) as e:
        return {"ok": False, "error": str(e)}
    try:
        data = json.loads(msg)
    except ValueError:
        data = msg
    if ok:
        return {"ok": True, "result": data}
    if isinstance(data, dict) and ("needs_choice" in data or "needs_confirmation" in data):
        return {"ok": False, **{k: v for k, v in data.items() if k.startswith("needs_")}}
    return {"ok": False, "error": str(data)}


def handle(msg: dict) -> dict:
    cmd = msg.get("cmd")
    if cmd == "ping":
        return {"ok": True}
    if cmd == "is_installable":
        return {"ok": True, "installable": detect.is_installable_name(str(msg.get("name", "")))}
    path = str(msg.get("path", ""))
    if cmd in ("inspect", "install") and not _allowed(path):
        return {"ok": False, "error": "only files in Downloads can be installed from the browser"}
    if cmd == "inspect":
        return {"ok": True, "result": installer.inspect(path)}
    if cmd == "install":
        return _install(path, msg.get("choice"), bool(msg.get("accept_risk", False)))
    return {"ok": False, "error": f"unknown cmd {cmd!r}"}


def main(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> None:
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    while True:
        try:
            msg = read_msg(stdin)
        except (ValueError, UnicodeDecodeError) as e:
            write_msg(stdout, {"ok": False, "error": str(e)})
            return
        if msg is None:
            return
        try:
            write_msg(stdout, handle(msg if isinstance(msg, dict) else {}))
        except Exception as e:  # noqa: BLE001
            write_msg(stdout, {"ok": False, "error": str(e)})
