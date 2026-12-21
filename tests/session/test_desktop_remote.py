"""Desktop mode: the remote's Input button and hold-Home still open a menu (faction-desktop-remote)."""
from pathlib import Path

from faction.session import desktop_remote as dr

FILES = Path(__file__).resolve().parents[2] / "image/files"


def test_parses_gdbus_monitor_signal_lines():
    line = "/org/faction/Input: org.faction.Input.Action ('mode_switch', 'bt:aa-bb')"
    assert dr.parse_action(line) == "mode_switch"
    assert dr.parse_action("/org/faction/Input: org.faction.Input.Button ('a', 'x')") is None
    assert dr.parse_action("The name org.faction.Input is owned by :1.5") is None


def test_input_button_opens_and_select_goes_back_to_tv():
    m = dr.MenuState(steam=True)
    assert m.feed("down") is None and not m.open          # ignored while closed
    assert m.feed("mode_switch") is None and m.open and m.title == "Switch mode"
    assert m.feed("select") == "tv" and not m.open
    assert dr.command_for("tv") == ["faction-switch", "tv"]


def test_hold_home_opens_quick_menu_and_moves_with_the_remote():
    m = dr.MenuState(steam=True)
    m.feed("quick_menu")
    assert m.open and m.title == "Quick menu"
    m.feed("down"); m.feed("down"); m.feed("down")        # clamps at the last row
    assert m.items[m.index]["id"] == "stay"
    m.feed("up")
    assert m.feed("select") == "steam"
    assert dr.command_for("steam")[0] == "steam"


def test_back_or_input_again_closes_without_doing_anything():
    m = dr.MenuState(steam=False)
    assert [i["id"] for i in m.items] == ["tv", "stay"]
    m.feed("mode_switch")
    assert m.feed("back") == "" and not m.open
    m.feed("mode_switch")
    assert m.feed("mode_switch") == "" and not m.open
    assert dr.command_for("stay") is None


def test_only_runs_in_desktop_mode(monkeypatch):
    monkeypatch.delenv("FACTION_DESKTOP", raising=False)
    assert dr.main() == 0                                 # returns before touching Qt


def test_autostarts_in_the_desktop():
    entry = (FILES / "etc/xdg/autostart/faction-desktop-remote.desktop").read_text()
    assert "Exec=/usr/bin/faction-desktop-remote" in entry
    wrapper = FILES / "usr/bin/faction-desktop-remote"
    assert "faction.session.desktop_remote" in wrapper.read_text() and wrapper.stat().st_mode & 0o111
    assert "export FACTION_DESKTOP=1" in (FILES / "usr/bin/faction-session-desktop").read_text()
