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


def test_output_preference_puts_external_first(tmp_path):
    import os
    import subprocess
    for name, status in [("card1-eDP-1", "connected"), ("card1-HDMI-A-1", "connected"),
                         ("card1-DP-1", "disconnected"), ("card1-Writeback-1", "unknown")]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "status").write_text(status + "\n")
    out = subprocess.run(["bash", str(FILES / "usr/libexec/faction/output-preference")],
                         env={**os.environ, "FACTION_DRM_SYSFS": str(tmp_path)},
                         capture_output=True, text=True, check=True).stdout.strip()
    assert out == "HDMI-A-1,DP-1,eDP-1"


def test_tv_session_uses_one_screen():
    tv = _session_tv()
    assert "cage -d -s -m last -- /usr/libexec/faction/cage-outputs" in tv
    assert "output-preference" in tv and '--prefer-output "$pref"' in tv
