"""The notification history behind the bell: grouping, unread, clearing, per-profile storage."""
import json

from conftest import spin  # noqa: F401  (conftest sets up Qt)


def make(tmp_path):
    from faction_shell.notiflog import NotificationLog
    return NotificationLog(tmp_path / "faction" / "notifications.json")


def test_add_unread_and_mark_read(qapp, tmp_path):
    log = make(tmp_path)
    log.add("Phone connected", "iPhone", "phone")
    log.add("Network", "Wi-Fi back", "wifi")
    assert [i["title"] for i in log.items] == ["Network", "Phone connected"]   # newest first
    assert log.unread == 2
    log.markAllRead()
    assert log.unread == 0


def test_repeats_group_and_become_unread_again(qapp, tmp_path):
    log = make(tmp_path)
    log.add("Phone connected", "iPhone", "phone")
    log.markAllRead()
    log.add("Phone connected", "iPhone", "phone")
    assert len(log.items) == 1 and log.items[0]["count"] == 2 and log.unread == 1


def test_update_notices_group_by_title(qapp, tmp_path):
    log = make(tmp_path)
    for app in ("Steam", "Jellyfin", "Kodi"):
        log.add("Update available", app + " · Hold OK on it to update", "download")
    assert len(log.items) == 1 and log.items[0]["count"] == 3


def test_progress_toasts_are_not_kept(qapp, tmp_path):
    log = make(tmp_path)
    log.add("Checking for updates…", "", "refresh")
    log.add("", "", "info")
    assert log.items == []


def test_dismiss_clear_and_persist(qapp, tmp_path):
    log = make(tmp_path)
    log.add("A", "", "info")
    log.add("B", "", "info")
    log.dismiss(log.items[0]["id"])
    assert [i["title"] for i in log.items] == ["A"]
    again = make(tmp_path)                       # survives a restart
    assert [i["title"] for i in again.items] == ["A"]
    again.add("C", "", "info")
    assert again.items[0]["id"] != again.items[1]["id"]
    again.clearAll()
    assert make(tmp_path).items == []


def test_capped_and_bad_file(qapp, tmp_path):
    log = make(tmp_path)
    for i in range(130):
        log.add(f"n{i}", "", "info")
    assert len(log.items) == 100
    (tmp_path / "faction" / "notifications.json").write_text("not json")
    assert make(tmp_path).items == []


def test_ago():
    from faction_shell.notiflog import ago
    assert ago(1000, 1010) == "Just now"
    assert ago(1000, 1000 + 300) == "5 min ago"
    assert ago(1000, 1000 + 7200) == "2 hours ago"
    assert ago(1000, 1000 + 90000) == "Yesterday"
