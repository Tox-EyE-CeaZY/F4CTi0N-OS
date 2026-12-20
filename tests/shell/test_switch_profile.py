"""Switch profile must end the TV session once Accounts accepts, or say why it can't."""
from PySide6.QtCore import QObject, Signal


class Bus(QObject):
    factionSignal = Signal(str, str, list)
    availabilityChanged = Signal(str, bool)

    def __init__(self, err=""):
        super().__init__()
        self.err, self.sent = err, []

    def call_json(self, *a, cb=None, default=None, **k):
        if cb:
            cb(default, "")

    def call(self, comp, member, *args, cb=None):
        self.sent.append((comp, member, args))
        if cb:
            cb(None, self.err)


def test_switch_exits_when_accounts_accepts(qapp):
    from faction_shell import profiles
    bus = Bus()
    p = profiles.Profiles(bus, greeter_mode=False)
    got = []
    p.switchRequested.connect(got.append)
    p.switchTo("")
    assert ("Accounts", "RequestSwitch", ("",)) in bus.sent and got == [""]


def test_switch_failure_is_shown(qapp):
    from faction_shell import profiles
    p = profiles.Profiles(Bus("org.freedesktop.DBus.Error.AccessDenied: no"), greeter_mode=False)
    got, toasts = [], []
    p.switchRequested.connect(got.append)
    p.toast.connect(lambda *a: toasts.append(a))
    p.switchTo("p1")
    assert got == [] and toasts and toasts[0][0] == "Couldn't switch profile"
