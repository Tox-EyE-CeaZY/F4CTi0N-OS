"""Single source of truth for filesystem locations (see docs/ARCHITECTURE.md §6)."""
import os
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "faction"
DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share")) / "faction"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "faction"
SYSTEM_CONFIG = Path("/etc/faction")
SYSTEM_SHARE = Path(os.environ.get("FACTION_SHARE", "/usr/share/faction"))
STATE = Path("/var/lib/faction")

SETTINGS = CONFIG / "settings.json"
REMOTES = CONFIG / "remotes"
JELLYFIN = CONFIG / "jellyfin.json"
MEDIA_DB = DATA / "media.db"
APPS_DIR = DATA / "apps"
APPS_DB = DATA / "apps.json"
PINS = DATA / "pins.json"
NEXT_SESSION = STATE / "next-session"

DOWNLOADS = Path(os.environ.get("XDG_DOWNLOAD_DIR", HOME / "Downloads"))
DOWNLOAD_CATEGORIES = ("Videos", "Music", "Images", "Files", "Apps")


def ensure() -> None:
    for d in (CONFIG, REMOTES, DATA, APPS_DIR, RUNTIME):
        d.mkdir(parents=True, exist_ok=True)
