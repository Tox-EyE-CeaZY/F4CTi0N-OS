"""Hardware tier as decided by faction-session (docs/ARCHITECTURE.md §2).

The session owns detection; the shell only reads the result, in this order:
--tier argument, $FACTION_TIER, $XDG_RUNTIME_DIR/faction/tier, /etc/faction/tier,
kernel arg faction.tier=. Default: full.
"""
import os
from pathlib import Path

TIERS = ("full", "lite")


def _clean(v: str | None) -> str | None:
    v = (v or "").strip().lower()
    return v if v in TIERS else None


def detect(arg: str | None = None, env=None, runtime_dir: Path | None = None,
           etc: Path = Path("/etc/faction/tier"), cmdline: Path = Path("/proc/cmdline")) -> str:
    env = os.environ if env is None else env
    if t := _clean(arg):
        return t
    if t := _clean(env.get("FACTION_TIER")):
        return t
    rd = runtime_dir or Path(env.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "faction"
    for f in (rd / "tier", etc):
        try:
            if t := _clean(f.read_text()):
                return t
        except OSError:
            pass
    try:
        for tok in cmdline.read_text().split():
            if tok.startswith("faction.tier=") and (t := _clean(tok.split("=", 1)[1])):
                return t
    except OSError:
        pass
    return "full"
