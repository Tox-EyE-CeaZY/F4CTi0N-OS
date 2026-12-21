from faction.session import clock


class R:
    def __init__(self, out="", rc=0):
        self.stdout, self.returncode = out, rc


def test_info_parses_timedatectl(monkeypatch):
    monkeypatch.setattr(clock, "_timedatectl", lambda *a: R("Timezone=America/Chicago\nNTP=yes\nNTPSynchronized=no\n"))
    i = clock.info()
    assert i["timezone"] == "America/Chicago" and i["ntp"] is True and i["synced"] is False
    assert "America/Chicago" in i["zones"]


def test_set_timezone_passes_zone_and_reports_failure(monkeypatch):
    calls = []
    monkeypatch.setattr(clock, "_timedatectl", lambda *a: calls.append(a) or R(rc=1 if a[1] == "Nope/Zone" else 0))
    assert clock.set_timezone("America/Chicago") is True
    assert clock.set_timezone("Nope/Zone") is False
    assert calls[0] == ("set-timezone", "America/Chicago")


def test_set_ntp(monkeypatch):
    calls = []
    monkeypatch.setattr(clock, "_timedatectl", lambda *a: calls.append(a) or R())
    clock.set_ntp(False)
    assert calls == [("set-ntp", "false")]


def test_zones_are_valid_names():
    import zoneinfo
    for z in clock.ZONES:
        zoneinfo.ZoneInfo(z)
