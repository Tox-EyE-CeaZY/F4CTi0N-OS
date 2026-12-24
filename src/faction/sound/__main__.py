"""faction-sound: volume leveling and equalizer for all sound (see __init__.py).

    faction-sound status                       JSON: settings, whether the filter runs
    faction-sound apply                        start/update/stop the filter to match settings
    faction-sound leveling normal|night|off
    faction-sound eq on|off
    faction-sound eq set G1,G2,...,G10 [--preset NAME]   gains in dB (-12..12), 31 Hz .. 16 kHz
    faction-sound stop                         stop the filter (until the next apply)

Every command prints the resulting status as JSON (the Equalizer add-on reads it).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from . import apply, load, save, status, stop


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="faction-sound", description="Volume leveling and equalizer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("apply")
    sub.add_parser("stop")
    p = sub.add_parser("leveling"); p.add_argument("mode", choices=("normal", "night", "off"))
    p = sub.add_parser("eq"); p.add_argument("action", choices=("on", "off", "set"))
    p.add_argument("gains", nargs="?", default="")
    p.add_argument("--preset", default=None)
    a = ap.parse_args(argv)

    try:
        if a.cmd == "status":
            out = status()
        elif a.cmd == "apply":
            out = apply()
        elif a.cmd == "stop":
            stop()
            out = status()
        elif a.cmd == "leveling":
            out = save({"sound.leveling": a.mode})
        else:
            eq = load()["eq"]
            if a.action in ("on", "off"):
                eq["enabled"] = a.action == "on"
            else:
                try:
                    gains = [float(x) for x in a.gains.split(",") if x.strip()]
                except ValueError:
                    ap.error("gains must be numbers, e.g. 4,3,0,0,0,0,0,0,2,3")
                if len(gains) != 10:
                    ap.error("give 10 gains, one per band")
                eq["gains"] = gains
                eq["enabled"] = True
            if a.preset is not None:
                eq["preset"] = a.preset
            out = save({"sound.eq": eq})
    except ValueError as e:
        print(f"faction-sound: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
