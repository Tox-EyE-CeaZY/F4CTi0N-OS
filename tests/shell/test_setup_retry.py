"""First boot: the greeter must reach first-time setup even if org.faction.Accounts is late."""
from PySide6.QtCore import QObject, Signal

from conftest import spin


class FakeBus(QObject):
    factionSignal = Signal(str, str, list)
    availabilityChanged = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.up = False
        self.calls = 0

    def call_json(self, comp, member, *args, cb=None, default=None):
        if member == "SetupState":
            self.calls += 1
            cb({"done": False, "profiles": 0} if self.up else default, "" if self.up else "down")
        elif cb:
            cb(default, "")

    def call(self, *a, cb=None, **k):
        if cb:
            cb(None, "")


def test_setup_state_retries_until_accounts_is_up(qapp, monkeypatch):
    from faction_shell import profiles
    monkeypatch.setattr(profiles, "SETUP_RETRY_MS", 10)
    bus = FakeBus()
    p = profiles.Profiles(bus, greeter_mode=True)
    p.refreshSetup()
    assert p.setup["known"] is False
    spin(qapp, until=lambda: bus.calls >= 3)
    bus.up = True
    assert spin(qapp, until=lambda: p.setup.get("known"))
    assert p.setup["profiles"] == 0


def test_accounts_coming_up_refreshes_setup(qapp):
    from faction_shell import profiles
    bus = FakeBus()
    p = profiles.Profiles(bus, greeter_mode=True)
    p._setup_retries = profiles.SETUP_RETRIES          # retries exhausted
    p.refreshSetup()
    assert p.setup["known"] is False
    bus.up = True
    bus.availabilityChanged.emit("Accounts", True)
    assert p.setup["known"] is True
