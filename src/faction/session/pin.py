"""Xbox-style passkeys (docs/USERS.md §1).

A passkey is 6 tokens from: a b x y lb rb up down left right 0-9.
Stored as scrypt hash in /var/lib/faction/profiles/<user>.pin as JSON
{"salt": hex, "hash": hex, "when": "always"|"switch"}; 5 wrong tries -> 30 s cooldown.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from pathlib import Path

from faction.common import paths

TOKENS = {"a", "b", "x", "y", "lb", "rb", "up", "down", "left", "right", *"0123456789"}
LENGTH = 6
MAX_TRIES, COOLDOWN_S = 5, 30


def normalize(passkey: str) -> list[str]:
    """'A B up 1 2 3' or 'a,b,up,1,2,3' or '123456' -> token list; raises ValueError."""
    raw = passkey.replace(",", " ").split()
    if len(raw) == 1 and raw[0].isdigit():
        raw = list(raw[0])
    toks = [t.lower() for t in raw]
    if len(toks) != LENGTH or any(t not in TOKENS for t in toks):
        raise ValueError("passkey must be 6 inputs from A B X Y LB RB d-pad or digits")
    return toks


def _hash(toks: list[str], salt: bytes) -> bytes:
    return hashlib.scrypt(" ".join(toks).encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


def pin_file(user: str, root: Path | None = None) -> Path:
    return (root or paths.PROFILES) / f"{user}.pin"


def set_pin(user: str, passkey: str, when: str = "always", root: Path | None = None) -> None:
    toks = normalize(passkey)
    salt = os.urandom(16)
    f = pin_file(user, root)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"salt": salt.hex(), "hash": _hash(toks, salt).hex(), "when": when}))
    os.chmod(tmp, 0o640)
    tmp.replace(f)


def clear_pin(user: str, root: Path | None = None) -> None:
    pin_file(user, root).unlink(missing_ok=True)


def has_pin(user: str, root: Path | None = None) -> bool:
    return pin_file(user, root).exists()


def _tries_file(user: str, root: Path | None) -> Path:
    return (root or paths.PROFILES) / f".{user}.tries"


def check(user: str, passkey: str, root: Path | None = None, now: float | None = None) -> bool:
    f = pin_file(user, root)
    if not f.exists():
        return True
    now = now or time.time()
    tf = _tries_file(user, root)
    try:
        tries, last = json.loads(tf.read_text())
    except (OSError, ValueError):
        tries, last = 0, 0.0
    if tries >= MAX_TRIES and now - last < COOLDOWN_S:
        return False
    try:
        rec = json.loads(f.read_text())
        ok = hmac.compare_digest(_hash(normalize(passkey), bytes.fromhex(rec["salt"])).hex(), rec["hash"])
    except (ValueError, KeyError, OSError):
        ok = False
    if ok:
        tf.unlink(missing_ok=True)
    else:
        tries = 1 if tries >= MAX_TRIES else tries + 1
        try:
            tf.write_text(json.dumps([tries, now]))
        except OSError:
            pass
    return ok


def main() -> int:
    """PAM helper: `pam_exec expose_authtok` passes the passkey on stdin, user in $PAM_USER."""
    import sys
    user = os.environ.get("PAM_USER", "")
    if len(sys.argv) > 1 and sys.argv[1] == "--required":
        return 1 if has_pin(user) else 0       # exit 0 => no passkey needed
    secret = sys.stdin.read().rstrip("\0\n")
    return 0 if check(user, secret) else 1


if __name__ == "__main__":
    raise SystemExit(main())
