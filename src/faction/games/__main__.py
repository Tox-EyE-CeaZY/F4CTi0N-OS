"""CLI: python -m faction.games {list|candidates|launch ID|add TITLE -- CMD...|hide ID|unhide ID|remove ID}"""
from __future__ import annotations

import argparse
import json
import sys

from . import LaunchError, add_custom, candidates, hide, launch, remove_custom, scan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="faction-games")
    sub = ap.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("list"); lp.add_argument("--all", action="store_true", help="include hidden")
    sub.add_parser("candidates")
    p = sub.add_parser("launch"); p.add_argument("id")
    p = sub.add_parser("add"); p.add_argument("title"); p.add_argument("--app", action="store_true")
    p.add_argument("--image"); p.add_argument("command", nargs=argparse.REMAINDER)
    for c in ("hide", "unhide", "remove"):
        sub.add_parser(c).add_argument("id")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        print(json.dumps(scan(include_hidden=a.all), indent=2))
    elif a.cmd == "candidates":
        print(json.dumps(candidates(), indent=2))
    elif a.cmd == "launch":
        try:
            launch(a.id).wait()
        except LaunchError as e:
            print(e, file=sys.stderr)
            return 1
    elif a.cmd == "add":
        cmd = [c for c in a.command if c != "--"]
        print(json.dumps(add_custom(a.title, cmd, image=a.image, kind="app" if a.app else "game"), indent=2))
    elif a.cmd == "hide":
        hide(a.id)
    elif a.cmd == "unhide":
        hide(a.id, False)
    elif a.cmd == "remove":
        remove_custom(a.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
