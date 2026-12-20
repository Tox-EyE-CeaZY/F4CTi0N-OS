"""Avatar picker lists the profile's downloaded pictures; choosing one asks Accounts to copy it."""
import os
import time

from PySide6.QtCore import QObject, Signal


class Bus(QObject):
    factionSignal = Signal(str, str, list)
    availabilityChanged = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.sent = []

    def call_json(self, *a, cb=None, default=None, **k):
        if cb:
            cb(default, "")

    def call(self, comp, member, *args, cb=None):
        self.sent.append((comp, member, args))
        if cb:
            cb("", "")


def test_lists_downloads_and_pictures_newest_first(tmp_path):
    from faction_shell.profiles import picture_files
    (tmp_path / "Downloads/Images").mkdir(parents=True)
    (tmp_path / "Pictures").mkdir()
    old = tmp_path / "Pictures/old.JPG"
    new = tmp_path / "Downloads/Images/new.png"
    for f in (old, new, tmp_path / "Downloads/song.mp3"):
        f.write_bytes(b"x")
    os.utime(old, (time.time() - 100, time.time() - 100))
    assert picture_files(tmp_path) == [new.as_uri(), old.as_uri()]


def test_update_with_a_picture_goes_through_set_avatar_image(qapp):
    from faction_shell import profiles
    bus = Bus()
    p = profiles.Profiles(bus, greeter_mode=False)
    p.update("p1", {"name": "Maven", "avatar": "file:///home/p1/Downloads/cat.png", "accent": "#fff"})
    upd = next(a for c, m, a in bus.sent if m == "UpdateProfile")
    assert "avatar" not in upd[1]
    assert ("Accounts", "SetAvatarImage", ("p1", "file:///home/p1/Downloads/cat.png")) in bus.sent


def test_a_stored_picture_or_builtin_avatar_is_a_plain_update(qapp):
    from faction_shell import profiles
    bus = Bus()
    p = profiles.Profiles(bus, greeter_mode=False)
    p.update("p1", {"avatar": "file:///var/lib/faction/profiles/avatars/p1-ab.png"})
    p.update("p1", {"avatar": "fox"})
    assert not any(m == "SetAvatarImage" for _, m, _ in bus.sent)


def test_picker_has_no_pictures(qapp):
    from faction_shell import profiles
    assert profiles.Profiles(Bus(), greeter_mode=True).pictures() == []
