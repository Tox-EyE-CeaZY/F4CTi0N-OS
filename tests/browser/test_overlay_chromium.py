"""End-to-end: load the extension into a real Chromium and drive it with remote keys.
Skipped unless Playwright and its Chromium are installed (CI / dev machines, not the image)."""
import functools
import http.server
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[2]
EXT = str(ROOT / "browser/extension")
PAGES = Path(__file__).parent / "pages"


@pytest.fixture(scope="module")
def server():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(PAGES))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def pwr():
    with pw.sync_playwright() as p:
        yield p


def launch(p, profile, **kw):
    try:
        return p.chromium.launch_persistent_context(
            str(profile), channel="chromium", headless=True,
            # Like faction-browser: media may start without a click (TV autoplay, the next episode).
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}",
                  "--autoplay-policy=no-user-gesture-required"], **kw)
    except Exception as e:  # browser binary missing
        pytest.skip(f"chromium unavailable: {e}")


@pytest.fixture(scope="module")
def ctx(pwr, tmp_path_factory):
    c = launch(pwr, tmp_path_factory.mktemp("profile"), viewport={"width": 1280, "height": 720})
    yield c
    c.close()


@pytest.fixture
def page(ctx, server):
    pg = ctx.new_page()
    pg.goto(server + "/grid.html")
    pg.wait_for_function("document.querySelector('faction-tv-overlay') !== null || document.readyState === 'complete'")
    pg.wait_for_timeout(300)
    yield pg
    pg.close()


def active(pg):
    return pg.evaluate("document.activeElement && document.activeElement.id")


def press(pg, key, n=1):
    for _ in range(n):
        pg.keyboard.press(key)
        pg.wait_for_timeout(60)


def test_spatial_navigation(page):
    press(page, "ArrowDown")
    assert active(page) == "a1"
    press(page, "ArrowRight")
    assert active(page) == "a2"
    press(page, "ArrowDown")
    assert active(page) == "b2"
    press(page, "ArrowRight")
    assert active(page) == "d1", "role=button div is reachable"
    press(page, "Enter")
    assert page.evaluate("window.clicked") == "d1"


def test_select_on_button_clicks(page):
    press(page, "ArrowDown", 2)
    assert active(page) == "b1"
    press(page, "Enter")
    assert page.evaluate("window.clicked") == "b1"


def test_osk_types_and_submits(page):
    press(page, "ArrowDown", 3)
    assert active(page) == "q"
    press(page, "Enter")                 # opens keyboard on "q" key (row 2, first key)
    press(page, "Enter")                 # types q
    press(page, "ArrowRight")
    press(page, "Enter")                 # types w
    assert page.evaluate("document.getElementById('q').value") == "qw"
    # Bottom row, last key = Done
    press(page, "ArrowDown", 3)
    press(page, "ArrowLeft")             # wraps to the last key
    press(page, "Enter")
    assert page.evaluate("window.submitted") == "qw"


def test_arrows_leave_unedited_field_and_back_blurs(page):
    press(page, "ArrowDown", 3)
    assert active(page) == "q"
    press(page, "ArrowUp")
    assert active(page) in ("b1", "b2", "d1")


def test_scrolls_when_nothing_below(page):
    press(page, "ArrowDown", 4)
    y = page.evaluate("scrollY")
    press(page, "ArrowDown", 3)
    assert page.evaluate("scrollY") > y


def test_long_press_cursor_mode_click(page):
    press(page, "ArrowDown", 2)          # ring on b1
    page.keyboard.down("Enter")
    page.wait_for_timeout(650)          # no key repeats from the remote
    page.keyboard.up("Enter")
    assert page.evaluate("window.clicked") is None, "long press must not click"
    # cursor starts on b1; move right ~ one button
    page.keyboard.down("ArrowRight")
    page.wait_for_timeout(450)
    page.keyboard.up("ArrowRight")
    press(page, "Enter")
    assert page.evaluate("window.clicked") in ("b2", "d1")


def test_menu_opens_and_back_closes(page):
    press(page, "ArrowDown")
    press(page, "ContextMenu")
    page.wait_for_timeout(200)
    assert page.evaluate("document.activeElement.tagName") == "FACTION-TV-OVERLAY"
    press(page, "Escape")
    page.wait_for_timeout(100)
    assert active(page) == "a1"


def test_download_sort_rule_in_worker(ctx):
    sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    assert sw.evaluate("self.LumenCategorize.suggestPath('x.mkv')") == "Videos/x.mkv"


def test_iframe_field_uses_top_keyboard(page, server):
    page.goto(server + "/frame.html")
    page.wait_for_timeout(400)
    press(page, "ArrowDown")
    assert active(page) == "top1"
    press(page, "ArrowDown")                       # ring onto the iframe
    press(page, "Enter")                           # focus moves into the frame
    press(page, "ArrowDown")                       # first element inside: the input
    frame = page.frame_locator("#fr")
    assert frame.locator("#iq").evaluate("e => document.activeElement === e")
    press(page, "Enter")                           # opens the keyboard (drawn by the top frame)
    page.wait_for_timeout(200)
    press(page, "Enter")                           # types "q" through the worker relay
    page.wait_for_timeout(300)
    assert frame.locator("#iq").input_value() == "q"


def test_newtab_page_renders(ctx):
    pg = ctx.new_page()
    ext_id = None
    for sw in ctx.service_workers:
        ext_id = sw.url.split("/")[2]
    pg.goto(f"chrome-extension://{ext_id}/newtab/index.html")
    pg.wait_for_timeout(300)
    assert pg.locator(".tile").count() >= 6
    assert pg.evaluate("document.activeElement.id") == "q"
    press(pg, "ArrowDown")
    assert pg.evaluate("document.activeElement.className") == "tile"
    pg.close()


FAKE_HOST = r'''#!/usr/bin/env python3
import json, struct, sys
log = open(sys.argv[0] + ".log", "a")
def rd():
    h = sys.stdin.buffer.read(4)
    if len(h) < 4: return None
    return json.loads(sys.stdin.buffer.read(struct.unpack("=I", h)[0]))
def wr(o):
    d = json.dumps(o).encode(); sys.stdout.buffer.write(struct.pack("=I", len(d)) + d); sys.stdout.buffer.flush()
while (m := rd()) is not None:
    log.write(json.dumps(m) + "\n"); log.flush()
    if m["t"] == "ping": wr({"ok": True, "faction": True, "tier": "full"})
    elif m["t"] == "install":
        wr({"t": "progress", "percent": 50, "message": "Installing"}); wr({"t": "done", "ok": True, "message": "ok"})
    else: wr({"ok": False})
'''


def test_install_prompt_round_trip(pwr, tmp_path, server):
    """Worker asks the page to show the install prompt; Select accepts; worker talks to the native host."""
    import json as _json
    profile = tmp_path / "profile"
    hostdir = profile / "NativeMessagingHosts"
    hostdir.mkdir(parents=True)
    host = tmp_path / "fake-host"
    host.write_text(FAKE_HOST)
    host.chmod(0o755)
    m = _json.loads((ROOT / "browser/native-host/org.faction.browser.json").read_text())
    m["path"] = str(host)
    (hostdir / "org.faction.browser.json").write_text(_json.dumps(m))
    c = launch(pwr, profile)
    try:
        pg = c.pages[0] if c.pages else c.new_page()
        pg.goto(server + "/grid.html")
        pg.wait_for_timeout(400)
        sw = c.service_workers[0] if c.service_workers else c.wait_for_event("serviceworker")
        sw.evaluate("promptInstall('/home/p1/Downloads/Apps/tube.faction', {name: 'Tube', version: '1.2.0'})")
        pg.wait_for_timeout(300)
        assert pg.evaluate("document.activeElement.tagName") == "FACTION-TV-OVERLAY", "prompt took focus"
        press(pg, "Enter")                       # "Install" is focused by default
        log = Path(str(host) + ".log")
        for _ in range(30):
            if log.exists() and '"install"' in log.read_text():
                break
            pg.wait_for_timeout(100)
        assert '"t": "install"' in log.read_text()
        assert "tube.faction" in log.read_text()
    finally:
        c.close()


def test_started_video_fills_the_screen_and_back_leaves(ctx, server):
    """A video the person starts fills the TV (no site header, no scrolling); a muted autoplay
    preview doesn't. OK pauses, Back leaves the video like the page's Back."""
    pg = ctx.new_page()
    pg.goto(server + "/grid.html")
    pg.goto(server + "/player.html")
    pg.wait_for_timeout(500)
    assert pg.evaluate("document.fullscreenElement === null && !document.documentElement.hasAttribute('data-faction-tv-video')")
    pg.focus("#play")
    press(pg, "Enter")
    pg.wait_for_timeout(800)
    box = pg.evaluate("""(() => { const v = document.getElementById('v').getBoundingClientRect();
        const f = document.fullscreenElement; return {fs: f && f.id, w: v.width, h: v.height}; })()""")
    assert box["fs"] == "player" or (box["w"] >= 1270 and box["h"] >= 710), box
    press(pg, "Enter")
    assert pg.evaluate("document.getElementById('v').paused")
    press(pg, "Escape")
    pg.wait_for_timeout(500)
    assert pg.url.endswith("/grid.html")
    pg.close()


def test_show_after_an_ad_fills_the_screen_even_under_a_transformed_layout(ctx, server):
    """The ad plays first in its own <video>; the show's video starts later with no key press.
    It still fills the whole window from the very top (a transformed site wrapper used to leave it
    offset under a black bar) and the site's header is hidden."""
    pg = ctx.new_page()
    pg.goto(server + "/player-ad.html")
    pg.wait_for_timeout(500)
    pg.focus("#play")
    press(pg, "Enter")
    pg.wait_for_timeout(4500)
    r = pg.evaluate("""(() => { const v = document.getElementById('show');
        if (!v) return null; const b = v.getBoundingClientRect();
        const hit = document.elementFromPoint(innerWidth / 2, 20);
        return {top: b.top, left: b.left, w: b.width, h: b.height, iw: innerWidth, ih: innerHeight,
                onTop: !!hit && (hit === v || v.parentElement.contains(hit)),
                header: getComputedStyle(document.querySelector('header')).visibility}; })()""")
    assert r and r["top"] <= 0 and r["left"] <= 0, r
    assert r["w"] >= r["iw"] - 2 and r["h"] >= r["ih"] - 2, r
    assert r["onTop"] and r["header"] == "hidden", r
    press(pg, "Escape")
    pg.wait_for_timeout(300)
    assert not pg.evaluate("document.documentElement.hasAttribute('data-faction-tv-video')")
    pg.close()


def test_ads_cannot_open_or_take_over_pages_but_sign_in_windows_can(ctx, server):
    """An ad's click-catcher over a playing video: OK toggles the video instead of opening the
    advertiser. New windows from a page with a playing video are closed, and an ad that replaces
    the page is undone. A sign-in window from a page with nothing playing still opens, and Back
    in it closes it."""
    pg = ctx.new_page()
    pg.goto(server + "/ad-popup.html")
    pg.wait_for_timeout(600)
    before = len(ctx.pages)
    pg.focus("#signin")
    press(pg, "Enter")
    pg.wait_for_timeout(1500)
    pop = next((p for p in ctx.pages if "grid.html" in p.url), None)
    assert pop is not None and len(ctx.pages) == before + 1
    pop.bring_to_front()
    pop.wait_for_timeout(600)
    press(pop, "Escape")
    pg.wait_for_timeout(1500)
    assert pop.is_closed() and len(ctx.pages) == before

    pg.bring_to_front()
    pg.evaluate("document.getElementById('start').click()")
    pg.wait_for_timeout(1500)
    pg.focus("#adlink")
    press(pg, "Enter")
    pg.wait_for_timeout(2000)
    assert pg.evaluate("document.getElementById('v').paused")
    assert len(ctx.pages) == before, [p.url for p in ctx.pages]

    pg.evaluate("document.getElementById('v').play()")
    pg.wait_for_timeout(1200)
    pg.evaluate("document.getElementById('takeover').click()")
    pg.wait_for_timeout(3000)
    assert pg.url.endswith("/ad-popup.html")
    pg.close()


def test_ok_presses_the_players_skip_intro_in_full_screen(ctx, server):
    """In TV video mode the ring is hidden; while the player shows its own Skip Intro button, OK
    presses it instead of pausing."""
    pg = ctx.new_page()
    pg.goto(server + "/player.html")
    pg.wait_for_timeout(500)
    pg.focus("#play")
    press(pg, "Enter")
    pg.wait_for_timeout(800)
    pg.evaluate("document.getElementById('skipintro').style.display = 'block'")
    press(pg, "Enter")
    assert pg.evaluate("window.skipped === true && !document.getElementById('v').paused")
    pg.evaluate("document.getElementById('skipintro').style.display = 'none'")
    press(pg, "Enter")
    assert pg.evaluate("document.getElementById('v').paused")
    pg.close()


def test_page_is_given_back_when_the_player_cannot_fill_the_screen(ctx, server):
    """No user gesture left for real full screen, and a layout that keeps the pinned player from
    covering the window: scrolling must not stay locked with the player half off screen. The page
    goes back to normal (no TV video mode for that video)."""
    pg = ctx.new_page()
    pg.goto(server + "/player-stuck.html")
    pg.wait_for_timeout(500)
    press(pg, "ArrowDown")              # counts as input for TV video mode...
    # ...but playback starts from a timer after its user gesture expired (evaluate() itself
    # would carry a gesture), like a player that loads an ad first.
    pg.evaluate("setTimeout(() => document.getElementById('play').click(), 5600)")
    pg.wait_for_timeout(7300)
    r = pg.evaluate("""({ fs: !!document.fullscreenElement,
        tv: document.documentElement.hasAttribute('data-faction-tv-video'),
        overflow: getComputedStyle(document.documentElement).overflow })""")
    assert not r["fs"] and not r["tv"] and r["overflow"] != "hidden", r
    pg.close()


def test_next_episode_keeps_filling_the_screen_without_a_key_press(ctx, server):
    """Episode 1 ends long after the last key press; episode 2 autoplays in a new <video> on a new
    URL, then episode 3 on a freshly loaded page. Each one fills the screen with nobody touching
    the remote (it used to fall back to the page's small player)."""
    pg = ctx.new_page()
    pg.goto(server + "/player-episodes.html")
    pg.wait_for_timeout(500)
    pg.focus("#play")
    press(pg, "Enter")
    fills = """(() => { const v = document.querySelector('video'); if (!v) return null;
        const b = v.getBoundingClientRect();
        return {id: v.id, ok: b.top <= 0 && b.left <= 0 && b.width >= innerWidth - 2 && b.height >= innerHeight - 2}; })()"""
    pg.wait_for_timeout(1000)
    assert pg.evaluate(fills) == {"id": "ep1", "ok": True}
    pg.wait_for_timeout(22000)          # past the overlay's key-press window
    assert pg.evaluate(fills) == {"id": "ep2", "ok": True}
    pg.wait_for_timeout(4500)
    assert pg.evaluate(fills) == {"id": "ep3", "ok": True}
    press(pg, "Escape")                 # Back ends the viewing session
    pg.close()
