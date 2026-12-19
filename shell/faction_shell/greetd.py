"""Minimal greetd IPC client (https://man.sr.ht/~kennylevinsen/greetd/).

Wire format: 4-byte native-endian length + UTF-8 JSON. Runs in a worker thread
(blocking socket), results are delivered on the Qt thread through signals.
Without $GREETD_SOCK (dev / --mock) a fake backend accepts every profile, and
for profiles with a passkey accepts mock.MOCK_PASSKEY.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import threading

from PySide6.QtCore import QObject, Signal, Slot

from . import mock


class GreetdError(Exception):
    pass


class GreetdSocket:
    def __init__(self, path: str):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(30)
        self.s.connect(path)

    def request(self, obj: dict) -> dict:
        data = json.dumps(obj).encode()
        self.s.sendall(struct.pack("=I", len(data)) + data)
        n = struct.unpack("=I", self._read(4))[0]
        return json.loads(self._read(n))

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise GreetdError("greetd closed the connection")
            buf += chunk
        return buf

    def close(self):
        self.s.close()


class Greeter(QObject):
    """login(user) -> maybe secretRequested(prompt) -> answer(secret) -> started() | failed(msg)."""
    secretRequested = Signal(str, bool)   # prompt, secret(hidden)
    info = Signal(str)
    failed = Signal(str)
    started = Signal(str)
    _evt = Signal(str, str, bool)

    def __init__(self, cmd: list[str] | None = None, sock_path: str | None = None, parent=None):
        super().__init__(parent)
        self.cmd = cmd or ["faction-session"]
        self.sock_path = sock_path if sock_path is not None else os.environ.get("GREETD_SOCK", "")
        self._sock: GreetdSocket | None = None
        self._user = ""
        self._fake_needs: dict[str, bool] = {}
        self._evt.connect(self._on_evt)

    @Slot(result=bool)
    def isFake(self):
        return not self.sock_path

    def _bg(self, fn, *a):
        threading.Thread(target=fn, args=a, daemon=True).start()

    @Slot(str, bool)
    def login(self, user, has_pin=False):
        """Start sign-in. If the profile has a passkey, secretRequested fires first."""
        self._user = user
        if self.sock_path and has_pin:
            # ask for the passkey up front (greetd's PAM prompt text is not TV friendly)
            self._pending_user = user
            self._evt.emit("secret", "Passkey", True)
            return
        if self.sock_path and self._session_lib():
            self._bg(self._lib_login, user, None)
            return
        if not self.sock_path:
            self._fake_needs[user] = has_pin
            if has_pin:
                self._evt.emit("secret", "Passkey", True)
            else:
                self._evt.emit("started", user, False)
            return
        self._bg(self._login, user)

    def _login(self, user):
        try:
            if self._sock:
                try:
                    self._sock.request({"type": "cancel_session"})
                except Exception:
                    pass
                self._sock.close()
            self._sock = GreetdSocket(self.sock_path)
            self._handle(self._sock.request({"type": "create_session", "username": user}))
        except Exception as e:
            self._evt.emit("failed", str(e), False)

    def _session_lib(self):
        try:
            from faction.session import greetd as g
            return g if hasattr(g, "Greetd") else None
        except Exception:
            return None

    def _lib_login(self, user, secret):
        """Preferred path: faction.session.greetd.Greetd().login(user, cmd, secret=...)."""
        g = self._session_lib()
        try:
            res = g.Greetd().login(user, self.cmd, secret=secret)
            ok = res is not False and not (isinstance(res, dict) and not res.get("ok", True))
            msg = res.get("message", "") if isinstance(res, dict) else ""
            self._evt.emit("started" if ok else "failed", user if ok else (msg or "Wrong passkey"), False)
        except Exception as e:
            self._evt.emit("failed", str(e) or "Sign-in failed", False)

    @Slot(str)
    def answer(self, secret):
        pending = getattr(self, "_pending_user", None)
        if self.sock_path and pending:
            self._pending_user = None
            if self._session_lib():
                self._bg(self._lib_login, pending, secret)
            else:
                self._pending_secret = secret
                self._bg(self._login, pending)
            return
        if not self.sock_path:
            ok = secret.strip() == mock.MOCK_PASSKEY
            self._evt.emit("started" if ok else "failed", self._user if ok else "Wrong passkey", False)
            return
        self._bg(self._answer, secret)

    def _answer(self, secret):
        try:
            self._handle(self._sock.request({"type": "post_auth_message_response", "response": secret}))
        except Exception as e:
            self._evt.emit("failed", str(e), False)

    @Slot()
    def cancel(self):
        if self._sock:
            sock, self._sock = self._sock, None

            def go():
                try:
                    sock.request({"type": "cancel_session"})
                except Exception:
                    pass
                sock.close()
            self._bg(go)

    def _handle(self, resp: dict):
        t = resp.get("type")
        if t == "auth_message":
            kind, text = resp.get("auth_message_type"), resp.get("auth_message", "")
            if kind in ("secret", "visible"):
                sec = getattr(self, "_pending_secret", None)
                if sec is not None:
                    self._pending_secret = None
                    self._handle(self._sock.request({"type": "post_auth_message_response", "response": sec}))
                else:
                    self._evt.emit("secret", text, kind == "secret")
            else:  # info / error: acknowledge and continue
                self._evt.emit("info", text, False)
                self._handle(self._sock.request({"type": "post_auth_message_response", "response": None}))
        elif t == "success":
            if getattr(self, "_starting", False):
                self._starting = False
                self._evt.emit("started", self._user, False)
                return
            self._starting = True
            self._handle(self._sock.request({"type": "start_session", "cmd": self.cmd, "env": []}))
        else:
            self._starting = False
            desc = resp.get("description") or resp.get("error_type") or "Sign-in failed"
            try:
                self._sock.request({"type": "cancel_session"})
            except Exception:
                pass
            self._evt.emit("failed", "Wrong passkey" if resp.get("error_type") == "auth_error" else desc, False)

    @Slot(str, str, bool)
    def _on_evt(self, kind, text, flag):
        if kind == "secret":
            self.secretRequested.emit(text, flag)
        elif kind == "info":
            self.info.emit(text)
        elif kind == "failed":
            self.failed.emit(text)
        elif kind == "started":
            self.started.emit(text)
