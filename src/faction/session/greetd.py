"""Minimal greetd IPC client (https://man.sr.ht/~kennylevinsen/greetd/ — greetd-ipc(7)).

Messages are a native-endian u32 length + JSON. Used by the greeter (shell --greeter)
and by faction-greeter-launch for instant auto sign-in.
"""
from __future__ import annotations

import json
import os
import socket
import struct


class GreetdError(Exception):
    pass


class Greetd:
    def __init__(self, path: str | None = None):
        self.path = path or os.environ["GREETD_SOCK"]
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)

    def _rpc(self, msg: dict) -> dict:
        data = json.dumps(msg).encode()
        self.sock.sendall(struct.pack("=I", len(data)) + data)
        hdr = self._recv(4)
        (n,) = struct.unpack("=I", hdr)
        return json.loads(self._recv(n))

    def _recv(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise GreetdError("greetd closed the connection")
            buf += chunk
        return buf

    def login(self, user: str, cmd: list[str], secret: str | None = None,
              env: list[str] | None = None) -> None:
        """Authenticate `user` (answering any prompt with `secret`) and start `cmd`."""
        r = self._rpc({"type": "create_session", "username": user})
        while r.get("type") == "auth_message":
            kind = r.get("auth_message_type")
            if kind in ("secret", "visible"):
                if secret is None:
                    self._rpc({"type": "cancel_session"})
                    raise GreetdError("passkey required")
                r = self._rpc({"type": "post_auth_message_response", "response": secret})
            else:   # info / error messages need an empty response
                r = self._rpc({"type": "post_auth_message_response"})
        if r.get("type") == "error":
            self._rpc({"type": "cancel_session"})
            raise GreetdError(r.get("description", "authentication failed"))
        r = self._rpc({"type": "start_session", "cmd": cmd, "env": env or []})
        if r.get("type") == "error":
            self._rpc({"type": "cancel_session"})   # or the next create_session is refused
            raise GreetdError(r.get("description", "could not start session"))

    def close(self) -> None:
        self.sock.close()
