"""faction-pkg: command-line front end.

Device-wide (forwarded to the system service when this user can't write /var/lib/faction/apps):
  inspect <src>                      what would be installed: manifest, kind, risk, warnings (JSON)
  install <src> [--choice N] [-y] [--accept-risk]
  remove <id> [--keep-data]
  list | check [--if-due] | update [--all|<id>...] [--if-due]
  catalog [--refresh]                add-on store (official index + community indexes)
  store-install <flatpak-id> [--name N]  install a Flathub app for every profile (as the Store does)
  scan <dir> [--depth N]             installable files in a folder / USB root
  serve                              system D-Bus service org.faction.Packages
Per profile (run in the TV session):
  run <id> [--wait]                  launch an app
  custom list | enable <id> | disable <id>
  safe-mode on|off|status            customizations off/on
  hook <event> [json]                fire customization hooks (any component may call this)
  rows [--search Q]                  content rows from provider customizations
  clean-data                         delete this profile's data of removed add-ons
  native-host                        Chromium native-messaging host
<src>: file path, https URL, GitHub repo URL, owner/repo, store:<id>, faction://install?src=…
"""
from __future__ import annotations

import argparse
import json
import sys

from . import catalog, custom, detect, installer, launch, registry, sources, storage, updates


def _out(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _progress(p: int, msg: str) -> None:
    print(f"[{p:3d}%] {msg}", file=sys.stderr)


def _confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")


def _show_warnings(info: dict) -> None:
    print(f"Risk: {info.get('risk', '?')}{'' if info.get('official') else '  (not from the official list)'}",
          file=sys.stderr)
    for w in info.get("warnings", []):
        print(f"  ! {w}", file=sys.stderr)


def _install(a) -> int:
    remote_service = not storage.shared_writable()
    info = installer.inspect(a.source)
    if not info.get("installable"):
        print(f"error: {info.get('reason', 'not installable')}", file=sys.stderr)
        return 2
    label = (info.get("manifest") or {}).get("name") or info.get("repo") or a.source
    _show_warnings(info)
    accept = a.accept_risk
    if not a.yes and not _confirm(f"Install {label}?"):
        return 1
    if info.get("needs_confirmation") and not accept:
        accept = _confirm("This add-on has the warnings above. Install anyway?")
        if not accept:
            print("not installed (use --accept-risk after reading the warnings)", file=sys.stderr)
            return 4
    if remote_service:
        from . import client
        ok, msg = client.install(a.source, a.choice, accept, _progress)
        print(msg)
        return 0 if ok else 1
    try:
        r = installer.install(a.source, a.choice, _progress, accept_risk=accept)
    except installer.NeedsChoice as nc:
        _out({"needs_choice": nc.candidates})
        print("several add-ons found; re-run with --choice N", file=sys.stderr)
        return 3
    _out(r.to_json())
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="faction-pkg", description="Add-on manager",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inspect"); p.add_argument("source")
    p = sub.add_parser("install"); p.add_argument("source")
    p.add_argument("--choice", type=int); p.add_argument("--yes", "-y", action="store_true")
    p.add_argument("--accept-risk", action="store_true")
    p = sub.add_parser("remove"); p.add_argument("id"); p.add_argument("--keep-data", action="store_true")
    sub.add_parser("list")
    p = sub.add_parser("check"); p.add_argument("--if-due", action="store_true")
    p = sub.add_parser("update"); p.add_argument("ids", nargs="*"); p.add_argument("--all", action="store_true")
    p.add_argument("--if-due", action="store_true")
    p = sub.add_parser("catalog"); p.add_argument("--refresh", action="store_true")
    p = sub.add_parser("store-install"); p.add_argument("id"); p.add_argument("--name", default="")
    p = sub.add_parser("scan"); p.add_argument("dir"); p.add_argument("--depth", type=int, default=0)
    p = sub.add_parser("run"); p.add_argument("id"); p.add_argument("--wait", action="store_true")
    p = sub.add_parser("custom"); p.add_argument("action", choices=["list", "enable", "disable"])
    p.add_argument("id", nargs="?")
    p = sub.add_parser("safe-mode"); p.add_argument("state", choices=["on", "off", "status"])
    p = sub.add_parser("hook"); p.add_argument("event"); p.add_argument("data", nargs="?", default="{}")
    p = sub.add_parser("rows"); p.add_argument("--search")
    sub.add_parser("clean-data")
    sub.add_parser("serve")
    sub.add_parser("native-host")
    a = ap.parse_args(argv)
    remote_service = not storage.shared_writable()

    try:
        if a.cmd == "inspect":
            _out(installer.inspect(a.source))
        elif a.cmd == "install":
            return _install(a)
        elif a.cmd == "remove":
            if remote_service:
                from . import client
                client.call("remove", a.id)
                if not a.keep_data:
                    installer.clean_data()
            elif not installer.remove(a.id, a.keep_data):
                print(f"{a.id} is not installed", file=sys.stderr)
                return 1
        elif a.cmd == "list":
            _out(registry.listing())
        elif a.cmd == "check":
            if remote_service:
                from . import client
                _out(json.loads(client.call("check_updates")))
            else:
                _out(updates.check(if_due=a.if_due))
        elif a.cmd == "update":
            if remote_service:
                from . import client
                ok, msg = client.run_job("update_all", None, _progress)
                print(msg)
                return 0 if ok else 1
            avail = updates.check(if_due=a.if_due)
            if not a.all:
                avail = [x for x in avail if x["id"] in set(a.ids)]
            _out(updates.apply(avail, _progress))
        elif a.cmd == "store-install":
            if remote_service:
                from . import client
                ok, msg = client.store_install(a.id, a.name, _progress)
                if not ok:
                    print(f"error: {msg}", file=sys.stderr)
                    return 1
                print(msg)
            else:
                from . import store
                _out(store.install(a.id, _progress, a.name))
        elif a.cmd == "catalog":
            if a.refresh:
                catalog.refresh()
            _out(catalog.entries())
        elif a.cmd == "scan":
            _out([str(p) for p in detect.find_installables(a.dir, a.depth)])
        elif a.cmd == "run":
            rc = launch.launch(a.id, wait=a.wait)
            return rc if a.wait else 0
        elif a.cmd == "custom":
            if a.action == "list":
                _out({"safe_mode": custom.safe_mode(), "customizations": custom.installed()})
            else:
                if not a.id:
                    ap.error("custom enable/disable needs an add-on id")
                custom.set_enabled(a.id, a.action == "enable")
        elif a.cmd == "safe-mode":
            if a.state == "on":
                custom.enter_safe_mode()
            elif a.state == "off":
                custom.leave_safe_mode()
            print("on" if custom.safe_mode() else "off")
        elif a.cmd == "hook":
            custom.fire(a.event, json.loads(a.data), wait=True)
        elif a.cmd == "rows":
            _out(custom.provider_rows(a.search))
        elif a.cmd == "clean-data":
            _out(installer.clean_data())
        elif a.cmd == "serve":
            from . import service
            service.main()
        elif a.cmd == "native-host":
            from . import nativehost
            nativehost.main()
    except installer.NeedsConfirmation as nc:
        _show_warnings(nc.assessment)
        print("error: needs --accept-risk", file=sys.stderr)
        return 4
    except (installer.InstallError, sources.SourceError, launch.LaunchError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "ServiceError":
            print(f"error: {e}", file=sys.stderr)
            return 1
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
