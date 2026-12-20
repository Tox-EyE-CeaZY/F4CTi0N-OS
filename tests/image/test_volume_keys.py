from pathlib import Path

FILES = Path(__file__).resolve().parents[2] / "image/files"


def test_mpv_leaves_volume_keys_to_the_system():
    """Faction's players load this: the volume buttons change PipeWire (shell Volume + HUD), not mpv."""
    conf = FILES / "usr/share/faction/mpv/input.conf"
    binds = dict(l.split(None, 1) for l in conf.read_text().splitlines() if l.strip() and not l.startswith("#"))
    assert binds == {"VOLUME_UP": "ignore", "VOLUME_DOWN": "ignore", "MUTE": "ignore"}
