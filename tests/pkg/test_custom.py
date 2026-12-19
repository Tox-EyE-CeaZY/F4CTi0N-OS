import json

from faction.common import paths
from faction.pkg import custom, installer

from pkghelpers import make_pkg

HOOK = """#!/usr/bin/env python3
import json, os, sys
msg = json.load(sys.stdin)
open(os.path.join(os.environ["FACTION_APP_DATA"], "got.json"), "w").write(json.dumps(msg))
"""
PROVIDER = """#!/usr/bin/env python3
import json, sys
title = "search:" + sys.argv[2] if sys.argv[1] == "search" else "rows"
print(json.dumps({"rows": [{"title": title, "items": [{"title": "Ep 1"}]}]}))
"""
M = {"id": "io.github.alice.anime", "name": "Anime", "version": "1.0",
     "customizations": [
         {"type": "theme", "path": "theme"},
         {"type": "hook", "path": "hook.py", "events": ["media.finished"]},
         {"type": "provider", "path": "prov.py"},
         {"type": "shell-plugin", "path": "Row.qml", "slot": "home.row"}]}


def setup(env):
    pkg = make_pkg(env / "a.faction", M, {"theme/theme.json": json.dumps({"accent": "#f0f"}),
                                       "hook.py": HOOK, "prov.py": PROVIDER, "Row.qml": "Item {}"})
    installer.install(str(pkg), accept_risk=True)


def test_active_theme_plugins_and_toggle(env, runner):
    setup(env)
    assert custom.theme()["accent"] == "#f0f"
    assert [p["slot"] for p in custom.shell_plugins("home.row")] == ["home.row"]
    custom.set_enabled(M["id"], False)
    assert custom.active() == [] and custom.theme() is None
    assert all(not c["enabled"] for c in custom.installed())
    custom.set_enabled(M["id"], True)
    assert len(custom.active()) == 4


def test_safe_mode_flag_and_crash_loop(env, runner):
    setup(env)
    custom.enter_safe_mode()
    assert custom.safe_mode() and custom.active() == []
    custom.leave_safe_mode()
    assert not custom.safe_mode()
    for _ in range(3):
        custom.shell_started()
    assert custom.safe_mode()
    custom.shell_healthy()
    assert not custom.safe_mode()


def test_hook_receives_event(env, runner):
    setup(env)
    custom.fire("media.finished", {"title": "Frieren - 05"}, wait=True)
    got = json.loads((paths.APP_DATA / M["id"] / "got.json").read_text())
    assert got["event"] == "media.finished" and got["data"]["title"] == "Frieren - 05"


def test_provider_rows(env, runner):
    setup(env)
    rows = custom.provider_rows()
    assert rows == [{"title": "rows", "items": [{"title": "Ep 1"}], "addon": M["id"]}]
    assert custom.provider_rows("fri")[0]["title"] == "search:fri"
