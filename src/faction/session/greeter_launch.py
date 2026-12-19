"""greetd default_session command (runs as faction-greeter).

1. A pending profile switch (/run/faction/switch-to) or exactly one auto-sign-in profile
   -> sign in immediately through greetd IPC, no UI (boot animation just continues).
2. Otherwise exec the shell in greeter mode (picker, or first-time setup if no profiles).
"""
import os
import sys

from .accounts import SWITCH_FILE, Store
from .greetd import Greetd, GreetdError

SESSION_CMD = ["/usr/bin/faction-session"]


def take_pending_switch() -> str | None:
    """Read and clear the switch request. None = no request, "" = show picker."""
    try:
        user = SWITCH_FILE.read_text().strip()
        SWITCH_FILE.write_text("")
    except OSError:
        return None
    return user if user else None


def main() -> None:
    store = Store()
    target = take_pending_switch() or store.auto_signin_user()
    preselect = None
    prof = store.get(target) if target else None
    if prof and prof["has_pin"]:
        preselect, target = target, None   # passkey needed: the picker asks for it
    if target:
        try:
            Greetd().login(target, SESSION_CMD)
            return                          # greetd starts the session when we exit
        except (GreetdError, OSError, KeyError):
            preselect = target
    os.environ["FACTION_GREETER"] = "1"
    if preselect:
        os.environ["FACTION_GREETER_PRESELECT"] = preselect
    os.execv("/usr/bin/faction-session-tv", ["faction-session-tv", "--greeter"])


if __name__ == "__main__":
    sys.exit(main())
