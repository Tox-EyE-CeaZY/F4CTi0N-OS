"""Music player: queue logic, the remote's double press, video key bindings, and real mpv playback."""
import shutil
import subprocess

import pytest

from conftest import spin
from faction_shell import player as pl
from faction_shell.player import Player

SONGS = [{"title": t, "path": f"/m/{t}.flac", "kind": "audio", "duration": 100} for t in "ABCD"]


@pytest.fixture
def p(qapp, monkeypatch):
    monkeypatch.setattr(pl, "DEBOUNCE_S", 0)
    return Player(mock=True)


def titles(p):
    return [i["title"] for i in p.queue]


def test_play_queue_starts_at_the_picked_song(p):
    opened = []
    p.openRequested.connect(lambda: opened.append(1))
    p.playQueue(SONGS, 2)
    assert p.active and p.playing and p.kind == "audio"
    assert p.title == "C" and p.index == 2
    assert opened, "picking a song opens Now Playing"


def test_pause_and_resume(p):
    p.playQueue(SONGS, 0)
    p.toggle()
    assert not p.playing
    p.toggle()
    assert p.playing


def test_next_prev_and_end_of_queue(p):
    p.playQueue(SONGS, 0)
    p.next()
    assert p.title == "B"
    p.prev()                      # near the start: previous song
    assert p.title == "A"
    p.seekTo(50)
    p.prev()                      # mid-song: back to its start
    assert p.title == "A" and p.position == 0
    p.jump(3)
    assert p.title == "D" and not p.hasNext
    p._advance()                  # D finished: stop on it, paused
    assert p.title == "D" and not p.playing and p.active
    p.toggle()                    # play again
    assert p.playing and p.title == "D"


def test_repeat(p):
    p.playQueue(SONGS, 3)
    p.cycleRepeat()
    assert p.repeat == "all" and p.hasNext
    p._advance()
    assert p.title == "A"
    p.cycleRepeat()
    assert p.repeat == "one"
    p._advance()
    assert p.title == "A"
    p.next()                      # Next still moves on in repeat-one
    assert p.title == "B"


def test_shuffle_keeps_current_song_first(p):
    p.playQueue(SONGS, 1)
    p.toggleShuffle()
    assert p.shuffle and p.index == 0 and p.title == "B"
    assert sorted(titles(p)) == ["A", "B", "C", "D"]
    p.toggleShuffle()
    assert titles(p) == ["A", "B", "C", "D"] and p.title == "B"


def test_stop_clears_status(p):
    p.playQueue(SONGS, 0)
    p.stop()
    assert not p.active and not p.playing and p.queue == []


def test_remote_key_and_dbus_action_toggle_once(qapp):
    """The remote's play/pause arrives twice (uinput key in Qt + D-Bus action): one toggle."""
    p = Player(mock=True)
    p.playQueue(SONGS, 0)
    p.remote("play_pause")
    p.toggle()
    assert not p.playing


def test_remote_ignored_when_nothing_plays(p):
    p.remote("play_pause")
    assert not p.active


def test_video_controls_go_to_the_video(p):
    p.playQueue(SONGS, 0)
    p.attachVideo("/nonexistent.sock", {"title": "Film", "path": "/m/film.mkv", "duration": 600})
    assert p.kind == "video" and p.title == "Film" and p.playing
    assert not p.hasNext, "Next/Prev don't skip songs under a video"
    p.toggle()
    assert not p.playing
    p._video_gone()
    assert p.kind == "audio" and p.title == "A"


def test_music_pauses_when_a_video_starts(p):
    p.playQueue(SONGS, 0)
    assert p.playing
    p.attachVideo("/nonexistent.sock", {"title": "Film", "path": "/m/film.mkv"})
    p._video_gone()
    assert p.kind == "audio" and not p.playing


def test_video_input_conf_ignores_media_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    conf = open(pl.video_input_conf()).read()
    for k in ("PLAYPAUSE", "PLAY", "PAUSE", "NEXT", "PREV"):
        assert f"\n{k} ignore" in "\n" + conf
    assert "ESC quit" in conf      # Back leaves the video


def test_find_art(tmp_path):
    (tmp_path / "song.flac").write_bytes(b"")
    assert pl.find_art(str(tmp_path / "song.flac")) == ""
    (tmp_path / "Folder.JPG").write_bytes(b"x")
    assert pl.find_art(str(tmp_path / "song.flac")).endswith("Folder.JPG")


def test_audio_queue_comes_from_the_list_it_was_picked_from(qapp):
    from faction_shell.backend import Media

    class Bus:
        class _S:
            def connect(self, *a):
                pass
        factionSignal = availabilityChanged = _S()
    m = Media(Bus())
    m._items = [{"kind": "video", "path": "/v"}] + SONGS
    q, i = m.audio_queue(SONGS[2])
    assert [s["title"] for s in q] == ["A", "B", "C", "D"] and i == 2
    q, i = m.audio_queue({"path": "/elsewhere.mp3", "kind": "audio"})
    assert len(q) == 1 and i == 0


@pytest.mark.skipif(not (shutil.which("mpv") and shutil.which("ffmpeg")), reason="needs mpv + ffmpeg")
def test_real_mpv_plays_pauses_and_advances(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    files = []
    for n, secs in (("one", 1.5), ("two", 30)):
        f = tmp_path / f"{n}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={secs}",
                        "-metadata", f"title=Song {n}", "-metadata", "artist=Tester", str(f)], check=True)
        files.append({"title": n, "path": str(f), "kind": "audio"})
    p = Player(mock=False)
    p.mpv_extra = ["--ao=null"]
    try:
        p.playQueue(files, 0)
        assert spin(qapp, until=lambda: p.artist == "Tester", timeout=8000), "metadata from mpv"
        assert p.title == "Song one" and p.playing
        # the 1.5 s song ends -> the next one starts by itself
        assert spin(qapp, until=lambda: p.title == "Song two", timeout=8000)
        assert spin(qapp, until=lambda: p.position > 0.3, timeout=5000)
        p.toggle()
        assert spin(qapp, until=lambda: not p.playing, timeout=3000)
        t = p.position
        spin(qapp, ms=600)
        assert abs(p.position - t) < 0.3, "paused means paused"
        p.toggle()
        assert spin(qapp, until=lambda: p.playing and p.position > t + 0.3, timeout=4000)
        p.seekTo(20)
        assert spin(qapp, until=lambda: p.position >= 19.5, timeout=4000)
        p.stop()
        assert not p.active
    finally:
        p.shutdown()


def test_remote_play_pause_over_our_video_reaches_the_player(qapp, tmp_path, monkeypatch):
    """mpv ignores the remote's play/pause key (input.conf), so the D-Bus action must drive it."""
    from test_logic import make_shell
    monkeypatch.setattr(pl, "DEBOUNCE_S", 0)
    sh = make_shell(tmp_path)
    sh.player._mock = True
    sh.player.attachVideo("/nonexistent.sock", {"title": "Film", "path": "/m/film.mkv"})
    assert sh.player.playing
    sh._on_input("Input", "Action", ["play_pause", "dev:remote"])
    assert not sh.player.playing
