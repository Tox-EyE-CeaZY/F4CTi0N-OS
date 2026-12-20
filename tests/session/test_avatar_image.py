"""A profile can use a downloaded picture as its avatar (Accounts.SetAvatarImage)."""
import json
import os

import pytest
from PIL import Image

from faction.session.accounts import Store


def _store(tmp_path):
    root = tmp_path / "profiles"
    root.mkdir()
    (root / "p1.json").write_text(json.dumps({"name": "Maven", "avatar": "fox"}))
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    return Store(root=root, dry_run=True), home


def test_picture_is_square_cropped_copied_and_used(tmp_path):
    st, home = _store(tmp_path)
    src = home / "Downloads/cat.jpg"
    Image.new("RGB", (900, 400), (200, 40, 90)).save(src)
    url = st.set_avatar_image("p1", src.as_uri(), home=home)
    out = st.avatar_dir() / url.rsplit("/", 1)[1]
    assert url.startswith("file://") and out.exists()
    with Image.open(out) as im:
        assert im.size == (512, 512) and im.format == "PNG"
    assert oct(out.stat().st_mode & 0o777) == "0o644"
    assert json.loads((st.root / "p1.json").read_text())["avatar"] == url


def test_new_picture_replaces_the_old_file(tmp_path):
    st, home = _store(tmp_path)
    for i, colour in enumerate(((1, 2, 3), (9, 8, 7))):
        Image.new("RGB", (64, 64), colour).save(home / f"Downloads/{i}.png")
    first = st.set_avatar_image("p1", str(home / "Downloads/0.png"), home=home)
    second = st.set_avatar_image("p1", str(home / "Downloads/1.png"), home=home)
    assert first != second
    assert [p.name for p in st.avatar_dir().iterdir()] == [second.rsplit("/", 1)[1]]


def test_only_pictures_from_the_profiles_own_files(tmp_path):
    st, home = _store(tmp_path)
    outside = tmp_path / "secret.png"
    Image.new("RGB", (8, 8)).save(outside)
    with pytest.raises(ValueError):
        st.set_avatar_image("p1", str(outside), home=home)
    link = home / "Downloads/link.png"
    os.symlink(outside, link)                       # a link out of home doesn't count
    with pytest.raises(ValueError):
        st.set_avatar_image("p1", str(link), home=home)


def test_not_an_image_is_refused(tmp_path):
    st, home = _store(tmp_path)
    f = home / "Downloads/notes.png"
    f.write_text("not a picture")
    with pytest.raises(Exception):
        st.set_avatar_image("p1", str(f), home=home)
    assert json.loads((st.root / "p1.json").read_text())["avatar"] == "fox"
