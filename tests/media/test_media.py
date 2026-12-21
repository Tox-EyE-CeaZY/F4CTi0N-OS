import asyncio
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from faction.media import kinds, packages, volumes
from faction.media.core import MediaCore
from faction.media.downloads import DownloadSorter, category_for
from faction.media.index import MediaIndex


def touch(p: Path, data: bytes = b"x" * 10, age: float = 0) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if age:
        t = time.time() - age
        os.utime(p, (t, t))
    return p


def make_zip(p: Path, members: dict) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        for n, d in members.items():
            z.writestr(n, d)
    return p


# ---- kinds -----------------------------------------------------------------
@pytest.mark.parametrize("name,kind", [
    ("a.MKV", "video"), ("b.flac", "audio"), ("c.HEIC", "image"), ("d.faction", "package"),
    ("e.zip", "package"), ("f.crdownload", "partial"), ("g.pdf", "other"), ("noext", "other"),
])
def test_classify(name, kind):
    assert kinds.classify(name) == kind


# ---- index -----------------------------------------------------------------
@pytest.fixture
def drive(tmp_path):
    root = tmp_path / "usb"
    touch(root / "Movies" / "Big_Buck.Bunny.mkv")
    touch(root / "Music" / "Artist" / "Album" / "01 Song.mp3")
    touch(root / "DCIM" / "IMG_0001.JPG")
    touch(root / ".hidden" / "secret.mp4")
    touch(root / "System Volume Information" / "x.mp4")
    touch(root / "empty.mp4", b"")
    touch(root / "notes.txt")
    (root / "loop").symlink_to(root)
    return root


def test_scan_and_query(tmp_path, drive):
    idx = MediaIndex(tmp_path / "m.db", prober=None)
    idx.upsert_volume({"id": "v1", "label": "USB", "mount": str(drive)})
    r = idx.scan("v1", drive)
    assert r.counts == {"video": 1, "audio": 1, "image": 1}
    vids = idx.query("video", "v1")
    assert vids[0]["title"] == "Big Buck Bunny"
    assert idx.query(search="bUcK") == vids
    assert idx.query(search="%") == []
    assert idx.query(search="Bunny", mounts={}) == []
    assert vids[0]["path"] == str(drive / "Movies" / "Big_Buck.Bunny.mkv")
    assert len(idx.query("all")) == 3
    # unmounted volumes are hidden; remounted elsewhere -> new path
    assert idx.query("all", mounts={}) == []
    moved = idx.query("image", mounts={"v1": "/run/media/tv/NEW"})
    assert moved[0]["path"] == "/run/media/tv/NEW/DCIM/IMG_0001.JPG"


def test_incremental_rescan(tmp_path, drive):
    calls = []
    idx = MediaIndex(tmp_path / "m.db", prober=lambda p: calls.append(p) or {"duration": 1.5})
    idx.upsert_volume({"id": "v1", "mount": str(drive)})
    idx.scan("v1", drive)
    assert len(calls) == 2           # video + audio probed, image not
    r = idx.scan("v1", drive)
    assert r.added == 0 and len(calls) == 2
    (drive / "DCIM" / "IMG_0001.JPG").unlink()
    touch(drive / "new.webm")
    r = idx.scan("v1", drive)
    assert (r.added, r.removed) == (1, 1)
    assert idx.query("video", "v1")[0]["duration"] == 1.5


def test_cancelled_scan_does_not_prune(tmp_path, drive):
    idx = MediaIndex(tmp_path / "m.db", prober=None)
    idx.upsert_volume({"id": "v1", "mount": str(drive)})
    idx.scan("v1", drive)
    r = idx.scan("v1", drive, should_stop=lambda: True)
    assert r.removed == 0 and sum(r.counts.values()) == 3


# ---- packages --------------------------------------------------------------
def test_package_discovery(tmp_path):
    root = tmp_path / "usb"
    touch(root / "app.faction")
    touch(root / "game.apk")
    make_zip(root / "bundle.zip", {"MyApp/faction.json": "{}"})
    make_zip(root / "nested.zip", {"dist/out/app.flatpak": "x"})
    make_zip(root / "toodeep.zip", {"a/b/c/d/faction.json": "{}"})
    make_zip(root / "photos.zip", {"a.jpg": "x"})
    touch(root / "broken.zip", b"not a zip")
    touch(root / "sub" / "inner.faction")     # not at root -> ignored on USB
    found = {Path(p["path"]).name: p["kind"] for p in packages.scan_dir(root, "usb")}
    assert found == {"app.faction": "faction", "game.apk": "apk", "bundle.zip": "zip", "nested.zip": "zip"}


def test_zip_prefers_manifest(tmp_path):
    z = make_zip(tmp_path / "b.zip", {"x/other.faction": "x", "app/faction.json": "{}"})
    assert packages.zip_contains_app(z) == "app/faction.json"


# ---- downloads -------------------------------------------------------------
def test_categories(tmp_path):
    assert category_for(tmp_path / "a.mp4") == "Videos"
    assert category_for(tmp_path / "a.opus") == "Music"
    assert category_for(tmp_path / "a.png") == "Images"
    assert category_for(tmp_path / "a.pdf") == "Files"
    assert category_for(tmp_path / "a.faction") == "Apps"
    assert category_for(tmp_path / "a.mp4.crdownload") is None
    pz = make_zip(tmp_path / "pics.zip", {"a.jpg": "x"})
    az = make_zip(tmp_path / "app.zip", {"faction.json": "{}"})
    assert category_for(pz) == "Files" and category_for(az) == "Apps"


def test_sorter(tmp_path):
    dl = tmp_path / "Downloads"
    s = DownloadSorter(dl, settle=2)
    s.ensure_dirs()
    touch(dl / "song.mp3", age=10)
    touch(dl / "Music" / "song.mp3")         # name clash
    touch(dl / "fresh.mp4")                  # still being written
    touch(dl / "movie.mkv.crdownload", age=10)
    moved = {src.name: (dest.relative_to(dl).as_posix(), cat) for src, dest, cat in s.sort_all()}
    assert moved == {"song.mp3": ("Music/song (1).mp3", "Music")}
    assert (dl / "fresh.mp4").exists() and (dl / "movie.mkv.crdownload").exists()


# ---- udisks2 property parsing ---------------------------------------------
class V:  # stand-in for dbus_fast.Variant
    def __init__(self, value):
        self.value = value


def test_udisks_candidate_and_info():
    block = {"IdUsage": V("filesystem"), "IdUUID": V("1234-ABCD"), "IdLabel": V(""),
             "IdType": V("exfat"), "Size": V(64_000_000_000), "HintIgnore": V(False),
             "HintSystem": V(False), "Drive": V("/org/freedesktop/UDisks2/drives/X")}
    fs = {"MountPoints": V([b"/run/media/tv/USB\0"])}
    drive = {"Removable": V(True), "ConnectionBus": V("usb"), "Vendor": V("SanDisk"), "Model": V("Ultra")}
    assert volumes.is_candidate(block, fs, drive)
    info = volumes.volume_info("/org/freedesktop/UDisks2/block_devices/sdb1", block, fs, drive)
    assert info["id"] == "1234-ABCD" and info["label"] == "SanDisk Ultra"
    assert info["mount"] == "/run/media/tv/USB"
    internal = {"Removable": V(False), "ConnectionBus": V("")}
    assert not volumes.is_candidate(block, fs, internal)
    assert not volumes.is_candidate({**block, "HintSystem": V(True)}, fs, drive)
    assert not volumes.is_candidate({**block, "IdUsage": V("crypto")}, None, drive)


# ---- core (end to end, no D-Bus) ------------------------------------------
def test_core_end_to_end(tmp_path):
    usb = tmp_path / "STICK"
    touch(usb / "clip.mp4")
    touch(usb / "tool.faction")
    dl = tmp_path / "Downloads"
    events = []

    async def go():
        core = MediaCore(tmp_path / "media.db", dl,
                         [volumes.StaticBackend([usb], removable=True)],
                         emit=lambda n, a: events.append((n, a)),
                         settle=0.2, prober=None, make_thumbs=False)
        await core.start()
        for _ in range(50):
            if any(n == "ScanFinished" and a[0] == "dir-stick" for n, a in events):
                break
            await asyncio.sleep(0.05)
        # a browser download finishing: .crdownload renamed to final name
        part = touch(dl / "track.flac.crdownload")
        await asyncio.sleep(0.1)
        part.rename(dl / "track.flac")
        touch(dl / "app.zip.crdownload")
        make_zip(dl / "app.zip", {"pkg/faction.json": "{}"})
        (dl / "app.zip.crdownload").unlink()
        for _ in range(60):
            if sum(n == "DownloadSorted" for n, _ in events) >= 2:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)   # let Downloads rescan finish
        res = (core.list_volumes(), core.query("all", "", 0, 50), core.list_packages())
        await core.stop()
        return res

    vols, items, pkgs = asyncio.run(go())
    names = [n for n, _ in events]
    assert "VolumeAdded" in names
    assert ("PackageFound", (str(usb / "tool.faction"), "usb")) in events
    assert ("PackageFound", (str(dl / "Apps" / "app.zip"), "downloads")) in events
    sorted_ = {a[2]: a[1] for n, a in events if n == "DownloadSorted"}
    assert sorted_ == {"Music": str(dl / "Music" / "track.flac"), "Apps": str(dl / "Apps" / "app.zip")}
    assert [v["id"] for v in vols] == ["dir-stick", "downloads"]
    titles = {i["title"] for i in items}
    assert {"clip", "track"} <= titles
    assert {p["kind"] for p in pkgs} == {"faction", "zip"}
