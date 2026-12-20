"""Single source of truth for filesystem locations (see docs/ARCHITECTURE.md §6)."""
import os
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "faction"
DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share")) / "faction"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "faction"
SYSTEM_CONFIG = Path("/etc/faction")
SYSTEM_SHARE = Path(os.environ.get("FACTION_SHARE", "/usr/share/faction"))
MPV_INPUT_CONF = SYSTEM_SHARE / "mpv" / "input.conf"   # volume keys go to the system, not mpv
STATE = Path("/var/lib/faction")

SETTINGS = CONFIG / "settings.json"
REMOTES = CONFIG / "remotes"
JELLYFIN = CONFIG / "jellyfin.json"
MEDIA_DB = DATA / "media.db"
# Shared (device-wide) installs vs per-profile data: docs/USERS.md §2
APPS_DIR = STATE / "apps"            # installed app files, shared by all profiles
APPS_DB = STATE / "apps.json"        # installed app registry (shared)
APP_DATA = DATA / "appdata"          # per-profile app data: APP_DATA / <id>
PROFILES = STATE / "profiles"        # public profile cards for the picker
STEAM_LIBRARY = STATE / "steam-library"
LEARNED_REMOTES = STATE / "remotes"     # device-wide learned buttons (inputd)
PINS = DATA / "pins.json"
NEXT_SESSION = STATE / "next-session"

DOWNLOADS = Path(os.environ.get("XDG_DOWNLOAD_DIR", HOME / "Downloads"))
DOWNLOAD_CATEGORIES = ("Videos", "Music", "Images", "Files", "Apps")


def ensure() -> None:
    for d in (CONFIG, REMOTES, DATA, APP_DATA, RUNTIME):
        d.mkdir(parents=True, exist_ok=True)
