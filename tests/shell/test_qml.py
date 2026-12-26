"""Every screen's QML loads without errors (mock data, software renderer)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SHELL = Path(__file__).resolve().parents[2] / "shell"


@pytest.mark.parametrize("args", [
    ["--page", "home"], ["--page", "search"], ["--page", "settings:remotes"], ["--page", "settings:jellyfin"], ["--page", "media"], ["--page", "pairing"],
    ["--page", "osk"], ["--page", "unsafe"], ["--greeter"], ["--setup"], ["--tier", "lite", "--page", "apps"], ["--page", "switcher"], ["--page", "overapp"], ["--page", "remap"], ["--page", "sweep"], ["--page", "screenoff"], ["--page", "welcome"], ["--page", "stillwatching"], ["--page", "settings:power"], ["--page", "settings:display"], ["--page", "settings:browser"], ["--page", "profileLook"], ["--page", "recents"], ["--page", "quick"],
    ["--page", "volume"], ["--page", "volumeoverapp"], ["--page", "quickoverapp"],
    ["--page", "nowplaying"], ["--page", "playing"], ["--page", "quickplaying"],
    ["--page", "livetv"], ["--tier", "lite", "--page", "livetv"], ["--page", "store"], ["--page", "installing"],
], ids=lambda a: "-".join(x.strip("-") for x in a))
def test_screen_loads_clean(tmp_path, args):
    pytest.importorskip("PySide6.QtQuick")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_STATE_HOME=str(tmp_path / "st"),
               XDG_CONFIG_HOME=str(tmp_path / "cfg"), XDG_DATA_HOME=str(tmp_path / "data"),
               DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent", DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent")
    out = tmp_path / "s.png"
    p = subprocess.run([sys.executable, "-m", "faction_shell", "--mock", "--windowed", "--size", "960x540",
                        "--screenshot", str(out), "--screenshot-delay", "2500"] + args,
                       cwd=SHELL, env=env, capture_output=True, text=True, timeout=60)
    log = p.stdout + p.stderr
    bad = [l for l in log.splitlines()
           if ("qml" in l.lower() or "QML" in l) and ("Error" in l or "error" in l or "is not defined" in l
                                                     or "Cannot assign" in l or "Unable to assign" in l)
           and "Cannot read property" not in l]   # teardown noise after quit
    assert p.returncode == 0, log[-3000:]
    assert not bad, "\n".join(bad[:20])
    assert out.exists()
