"""Pairing tokens and paired phone clients.

Flow: the TV shows a QR with a short-lived pairing token. A phone that presents it is
registered and receives a long-lived client key (kept in the phone's localStorage), so it
reconnects later without rescanning. Only a SHA-256 of each key is stored on disk.
"""
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

TOKEN_TTL = 15 * 60  # seconds a displayed QR stays valid


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class PairingStore:
    def __init__(self, path: Path, ttl: float = TOKEN_TTL, clock=time.time):
        self.path = Path(path)
        self.ttl = ttl
        self._clock = clock
        self.token = ""
        self._token_born = 0.0
        self._clients: dict[str, dict] = self._load()  # client_id -> record
        self.rotate()

    # ---- pairing token -------------------------------------------------
    def rotate(self) -> str:
        self.token = secrets.token_urlsafe(12)
        self._token_born = self._clock()
        return self.token

    def check_token(self, token: str | None) -> bool:
        if not token or self._clock() - self._token_born > self.ttl:
            return False
        return hmac.compare_digest(token.encode(), self.token.encode())

    # ---- clients -------------------------------------------------------
    def register(self, name: str) -> tuple[str, str]:
        client_id = secrets.token_hex(4)
        key = secrets.token_urlsafe(24)
        now = int(self._clock())
        self._clients[client_id] = {
            "id": client_id, "name": _clean_name(name), "key_sha256": _hash(key),
            "paired": now, "last_seen": now,
        }
        self._save()
        return client_id, key

    def check_key(self, key: str | None) -> dict | None:
        if not key:
            return None
        h = _hash(key)
        for rec in self._clients.values():
            if hmac.compare_digest(rec["key_sha256"], h):
                rec["last_seen"] = int(self._clock())
                return rec
        return None

    def touch(self) -> None:
        self._save()

    def forget(self, client_id: str) -> bool:
        if self._clients.pop(client_id, None) is None:
            return False
        self._save()
        return True

    def list(self) -> list[dict]:
        return [{k: v for k, v in r.items() if k != "key_sha256"} for r in self._clients.values()]

    # ---- persistence ---------------------------------------------------
    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return {c["id"]: c for c in data.get("clients", []) if "id" in c and "key_sha256" in c}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"clients": list(self._clients.values())}, f, indent=2)
        tmp.replace(self.path)


def _clean_name(name: str) -> str:
    name = "".join(ch for ch in (name or "") if ch.isprintable()).strip()
    return name[:40] or "Phone"
