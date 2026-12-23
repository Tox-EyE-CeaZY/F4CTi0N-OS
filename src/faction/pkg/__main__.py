import sys


def _run_fast(argv: list[str]) -> int | None:
    """`faction-pkg run <id> [--wait]` is on the path of every app launch. Importing the full CLI
    (store catalog, installer, GitHub sources, urllib/email) costs ~4x more than the launcher
    alone, so `run` skips it. Anything else (or odd arguments) goes to the full CLI."""
    if not argv or argv[0] != "run":
        return None
    rest = argv[1:]
    wait = "--wait" in rest
    ids = [a for a in rest if a != "--wait"]
    if len(ids) != 1 or ids[0].startswith("-"):
        return None
    from . import launch
    try:
        rc = launch.launch(ids[0], wait=wait)
    except (launch.LaunchError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return rc if wait else 0


rc = _run_fast(sys.argv[1:])
if rc is None:
    from .cli import main
    rc = main()
sys.exit(rc)
