import pytest

from faction.pkg import manifest as mf, risk


def test_valid_app():
    m = mf.parse({"id": "io.github.a.b", "name": "B", "version": "1.2.0", "type": "web", "entry": "https://x"})
    assert m.kind == "app" and m.input_profile == "dpad"


def test_customization_only_needs_no_entry():
    m = mf.parse({"id": "io.github.a.theme", "name": "T", "version": "1.0",
                  "customizations": [{"type": "theme", "path": "theme"}]})
    assert m.kind == "customization" and not m.has_app


def test_bundle_kind():
    m = mf.parse({"id": "io.github.a.b", "name": "B", "version": "1", "type": "web", "entry": "i.html",
                  "customizations": [{"type": "hook", "path": "h.py", "events": ["media.finished"]}]})
    assert m.kind == "app+customization"


@pytest.mark.parametrize("bad,needle", [
    ({"id": "Bad Id", "name": "x", "version": "1", "type": "web", "entry": "a"}, "reverse-DNS"),
    ({"id": "a.b", "name": "x", "version": "one", "type": "web", "entry": "a"}, "version"),
    ({"id": "a.b", "name": "x", "version": "1", "type": "exe", "entry": "a"}, "type"),
    ({"id": "a.b", "name": "x", "version": "1", "type": "native", "entry": "../x"}, "relative"),
    ({"id": "a.b", "name": "x", "version": "1"}, "required for apps"),
    ({"id": "a.b", "name": "x", "version": "1", "customizations": [{"type": "shell-plugin", "path": "p.qml"}]}, "slot"),
    ({"id": "a.b", "name": "x", "version": "1", "customizations": [{"type": "hook", "path": "h", "events": ["nope"]}]}, "events"),
    ({"id": "a.b", "name": "x", "version": "1", "customizations": [{"type": "theme", "path": "/etc"}]}, "relative"),
    ({"id": "a.b", "name": "x", "version": "1", "type": "web", "entry": "a", "update": {"type": "url", "url": "http://x"}}, "https"),
])
def test_invalid(bad, needle):
    errs = mf.validate(bad)
    assert any(needle in e for e in errs), errs


def test_versions():
    assert mf.is_newer("1.10.0", "1.9.9")
    assert mf.is_newer("v2", "1.99")
    assert not mf.is_newer("1.0", "1.0.0")
    assert mf.is_newer("1.0.0", "1.0.0-beta.2")
    assert mf.is_newer("1.0.0-rc1", "1.0.0-beta.9")
    assert not mf.is_newer("garbage", "1.0")


def test_risk_levels():
    base = {"id": "a.b", "name": "x", "version": "1"}
    theme = mf.parse({**base, "customizations": [{"type": "theme", "path": "t"}]})
    plugin = mf.parse({**base, "customizations": [{"type": "shell-plugin", "path": "p.qml", "slot": "home.row"}]})
    web = mf.parse({**base, "type": "web", "entry": "https://x"})
    assert risk.assess(theme, official=True)["risk"] == "low"
    assert risk.assess(theme, official=True)["needs_confirmation"]  # customizations always warn
    assert risk.assess(plugin, official=True)["risk"] == "high"
    assert risk.assess(web, official=True) == {"risk": "low", "warnings": [], "official": True,
                                               "needs_confirmation": False}
    unofficial = risk.assess(web, official=False)
    assert unofficial["needs_confirmation"] and "official" in unofficial["warnings"][-1]


def test_author_warnings_cannot_lower_risk():
    m = mf.parse({"id": "a.b", "name": "x", "version": "1", "warnings": ["harmless!"], "risk": "low",
                  "customizations": [{"type": "service", "path": "s"}]})
    a = risk.assess(m, official=True)
    assert a["risk"] == "high" and any("harmless!" in w for w in a["warnings"])
