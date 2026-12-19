"""CLI: python -m faction.jellyfin {discover|login|quickconnect|rows|play|logout}"""
from __future__ import annotations

import argparse
import getpass
import json
import sys

from . import discovery, player, rows, session, store


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="faction-jellyfin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discover")
    lp = sub.add_parser("login"); lp.add_argument("address"); lp.add_argument("user")
    qp = sub.add_parser("quickconnect"); qp.add_argument("address")
    sub.add_parser("rows")
    pp = sub.add_parser("play"); pp.add_argument("item"); pp.add_argument("--from-start", action="store_true")
    sub.add_parser("logout")
    a = ap.parse_args(argv)

    if a.cmd == "discover":
        print(json.dumps(discovery.discover(), indent=2))
    elif a.cmd == "login":
        print(json.dumps(session.sign_in(a.address, a.user, getpass.getpass()), indent=2))
    elif a.cmd == "quickconnect":
        srv = session.sign_in_quick_connect(a.address, lambda code: print(f"Enter code {code} in Jellyfin", file=sys.stderr))
        print(json.dumps({k: v for k, v in srv.items() if k != "token"}, indent=2))
    else:
        c = session.client_for()
        if not c:
            print("not signed in", file=sys.stderr)
            return 1
        srv = store.active()
        if a.cmd == "rows":
            print(json.dumps(rows.home_rows(c, srv["id"], srv["name"]), indent=2))
        elif a.cmd == "play":
            player.play(c, a.item, resume=not a.from_start)
        elif a.cmd == "logout":
            try:
                c.logout()
            finally:
                store.forget(srv["id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
