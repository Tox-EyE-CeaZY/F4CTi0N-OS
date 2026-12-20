from faction.media.volumes import classify_problem

def test_ntfs_dirty_read_only():
    p = classify_problem("ntfs", "", read_only=True)
    assert p and p["kind"] == "ntfs_dirty" and "Windows" in p["title"]

def test_ntfs_mount_error_dirty():
    assert classify_problem("ntfs3", "volume is dirty and hibernated")["kind"] == "ntfs_dirty"

def test_other_failure_and_ok():
    assert classify_problem("exfat", "boom")["kind"] == "mount_failed"
    assert classify_problem("ext4", "", read_only=True)["kind"] == "read_only"
    assert classify_problem("ntfs", "", read_only=False) is None


def test_mount_options_make_windows_filesystems_readable():
    from faction.media.volumes import mount_options
    for t in ("vfat", "exfat", "ntfs", "ntfs3"):
        assert "dmask=0022" in mount_options(t) and "fmask=0133" in mount_options(t)
    assert mount_options("ext4") == "" and mount_options("") == ""
