"""Install prompt -> package service: risky add-ons (native apps, customizations) show the
service's warnings, and choosing Install is the confirmation the service requires."""
import json

from PySide6.QtCore import QObject, Signal


class FakeBus(QObject):
    factionSignal = Signal(str, str, list)
    availabilityChanged = Signal(str, bool)

    def __init__(self, info):
        super().__init__()
        self.info, self.installs = info, []

    def call_json(self, comp, member, *args, cb=None, default=None):
        assert (comp, member) == ("Packages", "Inspect")
        cb(self.info, "")

    def call(self, comp, member, *args, cb=None, **k):
        if member == "Install":
            self.installs.append(json.loads(args[0]))
            cb(f"job{len(self.installs)}", "")


INFO = {"installable": True, "name": "Equalizer", "description": "10-band EQ", "risk": "medium",
        "official": True, "needs_confirmation": True, "version": "1.0.0",
        "warnings": ["Runs its own program on this device, outside a sandbox."],
        "manifest": {"id": "org.faction.equalizer", "version": "1.0.0"}}


def test_native_addon_prompt_shows_warning_and_install_confirms(qapp):
    from faction_shell.backend import Prompts
    bus = FakeBus(INFO)
    p = Prompts(bus)
    p.offerInstall("store:org.faction.equalizer", "user")
    cur = p.current
    assert cur["risk"] == "caution" and cur["verified"]
    assert cur["warnings"] == ["Runs its own program on this device, outside a sandbox."]
    p.answer("Install")
    assert bus.installs == [{"src": "store:org.faction.equalizer", "name": "Equalizer", "accept_risk": True}]


def test_not_now_installs_nothing(qapp):
    from faction_shell.backend import Prompts
    bus = FakeBus(dict(INFO, risk="high"))
    p = Prompts(bus)
    p.offerInstall("/tmp/x.faction", "usb")
    assert p.current["risk"] == "unsafe"
    p.answer("Not now")
    assert bus.installs == []


def test_refusal_asks_again_instead_of_a_raw_error(qapp):
    from faction_shell.backend import Prompts
    bus = FakeBus(INFO)
    p = Prompts(bus)
    toasts = []
    p.toast.connect(lambda *a: toasts.append(a))
    p.offerInstall("store:org.faction.equalizer", "user")
    p.answer("Install")
    refusal = {"needs_confirmation": {"risk": "high", "warnings": ["Runs in the background all the time."],
                                      "official": True}, "name": "x", "src": "store:org.faction.equalizer"}
    bus.factionSignal.emit("Packages", "JobFinished", ["job1", False, json.dumps(refusal)])
    p._advance()
    assert p.current["risk"] == "unsafe" and p.current["warnings"] == ["Runs in the background all the time."]
    assert not toasts
    p.answer("Install")
    assert bus.installs[-1]["accept_risk"] is True


def test_prompt_risk_mapping():
    from faction_shell.backend import prompt_risk
    assert [prompt_risk(x) for x in ("low", "medium", "high", "unsafe", None)] == \
        ["safe", "caution", "unsafe", "unsafe", "caution"]
