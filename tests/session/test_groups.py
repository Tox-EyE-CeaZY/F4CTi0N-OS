"""Profile creation on Fedora Atomic: base groups live in /usr/lib/group (nss-altfiles)."""
import pytest

from faction.session import accounts


def test_lib_only_groups_are_copied_to_etc(tmp_path, monkeypatch):
    etc, gshadow, lib = tmp_path / "group", tmp_path / "gshadow", tmp_path / "lib-group"
    etc.write_text("root:x:0:\nfaction:x:960:faction-greeter\ninput:x:104:\nrender:x:105:\n")
    gshadow.write_text("root:::\nfaction:!::faction-greeter\ninput:!::\nrender:!::\n")
    lib.write_text("root:x:0:\naudio:x:63:pipewire\nvideo:x:39:\n")
    monkeypatch.setattr(accounts.grp, "getgrnam", lambda g: (_ for _ in ()).throw(KeyError(g)))
    got = accounts.ensure_etc_groups(["faction", "input", "video", "audio", "render", "nosuch"],
                                     etc, gshadow, lib)
    assert got == ["faction", "input", "video", "audio", "render"]
    text = etc.read_text()
    assert "video:x:39:\n" in text and "audio:x:63:\n" in text      # members not copied
    assert "video:!::\n" in gshadow.read_text() and "audio:!::\n" in gshadow.read_text()
    # idempotent
    accounts.ensure_etc_groups(["video", "audio"], etc, gshadow, lib)
    assert etc.read_text().count("audio:") == 1


def test_run_reports_tool_error(tmp_path):
    s = accounts.Store(root=tmp_path)
    with pytest.raises(RuntimeError, match="useradd-not-here|No such file|not found"):
        try:
            s._run("bash", "-c", "echo 'useradd-not-here: boom' >&2; exit 6")
        except RuntimeError as e:
            assert "bash: useradd-not-here: boom" == str(e)
            raise
