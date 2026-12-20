"""Static checks for the boot-splash -> compositor handoff.

plymouthd only accepts commands from root. The greeter and profile sessions are not root, so a
`plymouth deactivate` from them is silently ignored, plymouth keeps DRM master, and gamescope
dies with "Could not take device: Device or resource busy" / "Failed to create backend".
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ROOT / "image/files"
UNITS = FILES / "usr/lib/systemd/system"


def test_greetd_deactivates_plymouth_as_root():
    dropin = (UNITS / "greetd.service.d/10-faction-plymouth.conf").read_text()
    assert "ExecStartPre=-/usr/bin/plymouth deactivate" in dropin
    assert "User=" not in dropin


def test_session_does_not_talk_to_plymouth_directly():
    tv = (FILES / "usr/bin/faction-session-tv").read_text()
    code = [l for l in tv.splitlines() if not l.lstrip().startswith("#")]
    assert not any("plymouth" in l for l in code)


def test_handoff_goes_through_root_path_unit():
    helper = (FILES / "usr/bin/faction-plymouth-handoff").read_text()
    path = (UNITS / "faction-plymouth-handoff.path").read_text()
    svc = (UNITS / "faction-plymouth-handoff.service").read_text()
    assert "/run/faction/splash-handoff" in helper
    assert "PathExists=/run/faction/splash-handoff" in path
    assert "plymouth quit --retain-splash" in svc
    assert "User=" not in svc
    configure = (ROOT / "image/scripts/configure.sh").read_text()
    assert "faction-plymouth-handoff.path" in configure


def test_trigger_dir_writable_by_faction_group():
    tmpfiles = (FILES / "usr/lib/tmpfiles.d/faction.conf").read_text().splitlines()
    run = [l.split() for l in tmpfiles if l.startswith("d /run/faction ")][0]
    assert run[2] == "2775" and run[4] == "faction"
    sysusers = (FILES / "usr/lib/sysusers.d/faction.conf").read_text()
    assert "m faction-greeter faction" in sysusers


def test_greeter_home_exists():
    tmpfiles = (FILES / "usr/lib/tmpfiles.d/faction.conf").read_text()
    assert "d /var/lib/faction-greeter 0750 faction-greeter faction-greeter" in tmpfiles


def _session_tv():
    return (FILES / "usr/bin/faction-session-tv").read_text()


def test_full_tier_shell_uses_x11_under_gamescope():
    # gamescope only exposes Xwayland ($DISPLAY) to its clients; a Wayland-only Qt aborts
    # ("Could not load the Qt platform plugin") and greetd restarts it forever.
    tv = _session_tv()
    full = tv[tv.index('if [ "$tier" = full ]'):tv.index("gamescope -e")]
    assert "QT_QPA_PLATFORM=xcb" in full
    lite = tv[tv.index("run_lite() {"):tv.index("cage -d")]
    assert "QT_QPA_PLATFORM=wayland" in lite
    head = tv[:tv.index("run_lite() {")]
    assert "QT_QPA_PLATFORM" not in head


def test_gamescope_failure_falls_back_to_cage():
    tv = _session_tv()
    after = tv[tv.index("gamescope -e"):]
    assert '[ ! -e "$FACTION_SHELL_UP" ]' in after and "run_lite" in after
    backend = (ROOT / "shell/faction_shell/backend.py").read_text()
    handoff = backend[backend.index("def plymouthHandoff"):]
    assert 'os.environ.get("FACTION_SHELL_UP")' in handoff[:600]
