"""Sign-in plumbing in the image: PAM stack, device service runtime dirs, greeter SELinux label."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ROOT / "image" / "files"


def _auth_lines():
    text = (FILES / "etc/pam.d/greetd").read_text()
    return [l.split() for l in text.splitlines() if l.strip() and not l.startswith("#") and l.split()[0] == "auth"]


def test_auth_stack_has_a_module_that_succeeds_setcred():
    # pam_exec ignores pam_setcred; without pam_permit greetd fails every login with PERM_DENIED.
    auth = _auth_lines()
    assert auth[0][1:] == ["required", "pam_permit.so"]


def test_passkey_check_still_runs():
    mods = [" ".join(l[2:]) for l in _auth_lines()]
    assert any("pin-check --required" in m for m in mods)
    assert any("expose_authtok" in m and "pin-check" in m for m in mods)


def test_device_services_have_own_runtime_dir():
    units = FILES / "usr/lib/systemd/system"
    for unit in units.glob("faction-*.service"):
        text = unit.read_text()
        if "\nUser=" not in text or "User=root" in text:
            continue
        name = unit.stem
        assert f"RuntimeDirectory={name}" in text, name
        assert f"Environment=XDG_RUNTIME_DIR=/run/{name}" in text, name


def test_switch_file_labelled_for_greeter():
    script = (ROOT / "image/scripts/configure.sh").read_text()
    assert "xdm_var_run_t" in script and "/run/faction(/.*)?" in script


def test_session_switches_out_of_greeter_selinux_context():
    # Without pam_selinux the TV session stays xdm_t: Chromium's sandbox and Steam fail.
    lines = [l.split() for l in (FILES / "etc/pam.d/greetd").read_text().splitlines()
             if l.strip() and not l.startswith("#")]
    sess = [" ".join(l[2:]) for l in lines if l[0] == "session"]
    assert sess[:3] == ["pam_selinux.so close", "pam_loginuid.so", "pam_selinux.so open"]
