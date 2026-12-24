"""End-to-end: the TV app skin (content/tvapp.js) reads a streaming-style page and redraws it
as TV rows driven by remote keys. Skipped unless Playwright and its Chromium are installed."""
import json

import pytest

from test_overlay_chromium import ctx, launch, pwr, server  # noqa: F401  (shared fixtures)

pytest.importorskip("playwright.sync_api")


def skin(pg):
    return pg.evaluate("""() => { const h = document.querySelector('faction-tv-app');
        return h ? { kind: h.dataset.kind, focus: h.dataset.focus, rows: JSON.parse(h.dataset.rows || '[]') } : null; }""")


def press(pg, key, n=1):
    for _ in range(n):
        pg.keyboard.press(key)
        pg.wait_for_timeout(120)


@pytest.fixture
def stream(ctx, server):  # noqa: F811
    pg = ctx.new_page()
    pg.goto(server + "/stream.html#faction-tvapp")
    pg.wait_for_function("document.querySelector('faction-tv-app') && document.querySelector('faction-tv-app').dataset.rows")
    pg.wait_for_timeout(3500)  # first-visit scroll through the page for lazy rows
    yield pg
    pg.close()


def test_reads_rows_like_a_screen_reader(stream):
    s = skin(stream)
    assert s["kind"] == "browse"
    titles = [r[0] for r in s["rows"]]
    assert titles[:3] == ["Continue Watching", "Episodes", "You May Also Like"], titles
    assert "Trending" in titles, "a row that loads only on scroll is picked up"
    assert not any("Site Navigation" in t for t in titles), "footer rows are left out"
    assert dict(s["rows"])["Episodes"] == 8
    assert s["focus"] == "Watch now", "starts on the page's main button"


def test_titles_never_show_markup(stream):
    """Sites put a <noscript><img ...> fallback in each tile; that text must never become a title."""
    press(stream, "ArrowDown")
    for _ in range(4):
        title = skin(stream)["focus"]
        assert "<" not in title and "http" not in title and title.startswith("CW"), title
        press(stream, "ArrowRight")


def test_dpad_moves_and_ok_clicks_the_real_element(stream):
    press(stream, "ArrowDown")                 # hero buttons -> Continue Watching
    assert skin(stream)["focus"] == "CW 1"
    press(stream, "ArrowRight", 2)
    assert skin(stream)["focus"] == "CW 3"
    press(stream, "Enter")
    stream.wait_for_timeout(200)
    assert stream.evaluate("window.clicked") == "cw3"
    press(stream, "ArrowDown")                 # season chips of Episodes
    assert skin(stream)["focus"] == "Season 1"
    press(stream, "ArrowRight")
    press(stream, "Enter")
    stream.wait_for_timeout(200)
    assert stream.evaluate("window.clicked") == "s2"
    press(stream, "ArrowDown")
    assert skin(stream)["focus"] == "EP 1"


def test_up_reaches_tabs_and_menu_shows_the_website(stream):
    press(stream, "ArrowUp")
    assert skin(stream)["focus"] == "Home", "the site's own logo link is not a tab"
    press(stream, "F2")                        # Menu: show the real website
    assert stream.evaluate("getComputedStyle(document.documentElement).overflow") != "hidden"
    press(stream, "F2")
    assert stream.evaluate("getComputedStyle(document.documentElement).overflow") == "hidden"


def test_back_from_a_lower_row_returns_to_the_top(stream):
    press(stream, "ArrowDown", 3)
    assert skin(stream)["focus"].startswith("EP")
    press(stream, "Escape")
    assert skin(stream)["focus"] == "Watch now"


def test_steps_aside_on_sign_in_forms(ctx, server):  # noqa: F811
    pg = ctx.new_page()
    pg.goto(server + "/signin.html#faction-tvapp")
    pg.wait_for_timeout(1200)
    s = skin(pg)
    assert s is None or s["kind"] == "form", "passwords go into the real page, never the skin"
    pg.close()


def test_off_on_unlisted_sites(ctx, server):  # noqa: F811
    pg = ctx.new_page()
    pg.goto(server + "/grid.html")
    pg.wait_for_timeout(800)
    assert skin(pg) is None
    pg.close()


def test_watch_hands_over_to_the_full_screen_player(stream):
    """OK on Watch starts the site's player; the overlay's TV video mode fills the screen
    (it only does so right after a key press, which the skin took), and the skin steps aside."""
    press(stream, "Enter")
    stream.wait_for_timeout(1200)
    assert stream.evaluate("window.clicked") == "watch"
    assert stream.evaluate("!!document.fullscreenElement || document.documentElement.hasAttribute('data-faction-tv-video')")
    assert skin(stream)["kind"] == "player"
    press(stream, "Enter")                     # now the player's: OK pauses
    assert stream.evaluate("document.getElementById('v').paused")


def test_cover_is_up_before_the_page_finishes(ctx, server):  # noqa: F811
    """The TV view covers the page from document start, so the website never flashes."""
    pg = ctx.new_page()
    pg.goto(server + "/stream.html#faction-tvapp", wait_until="domcontentloaded")
    assert pg.evaluate("!!document.querySelector('faction-tv-app') && document.documentElement.hasAttribute('data-faction-tvapp')")
    pg.close()


def test_banner_carousel_becomes_the_hero(ctx, server):  # noqa: F811
    pg = ctx.new_page()
    pg.goto(server + "/home.html#faction-tvapp")
    pg.wait_for_function("document.querySelector('faction-tv-app') && document.querySelector('faction-tv-app').dataset.banner === '3'")
    pg.wait_for_timeout(600)
    s = skin(pg)
    assert s["focus"] == "Big Show One"
    assert [r[0] for r in s["rows"]] == ["Popular"], "the banner isn't also a row"
    press(pg, "ArrowRight")
    assert skin(pg)["focus"] == "Big Show Two"
    press(pg, "Enter")
    pg.wait_for_timeout(200)
    assert pg.evaluate("window.clicked") == "b2"
    press(pg, "ArrowUp")
    assert skin(pg)["focus"] == "Home", "the site's menu button is not a tab"
    pg.close()


@pytest.fixture
def endless(ctx, server):  # noqa: F811
    pg = ctx.new_page()
    pg.goto(server + "/endless.html#faction-tvapp")
    pg.wait_for_function("document.querySelector('faction-tv-app') && document.querySelector('faction-tv-app').dataset.rows", timeout=5000)
    pg.wait_for_timeout(1500)
    yield pg
    pg.close()


def test_reads_a_page_that_never_stops_changing(endless):
    """A page that changes every 40 ms used to put reading off forever (the 'hang')."""
    titles = [r[0] for r in skin(endless)["rows"]]
    assert titles[:3] == ["Row 1", "Row 2", "Row 3"], titles


def test_moving_down_goes_row_by_row_and_keeps_dropped_rows(endless):
    """Rows load a screen ahead of the highlight, never by jumping to the bottom, and rows the site
    removes far from view stay in the TV list."""
    press(endless, "ArrowDown")
    seen = []
    for _ in range(14):
        seen.append(skin(endless)["focus"])
        press(endless, "ArrowDown")
        endless.wait_for_timeout(350)
    rows = [f.split(" ")[0] for f in seen]
    assert rows == [f"R{i}" for i in range(1, 15)], rows
    titles = [r[0] for r in skin(endless)["rows"]]
    assert titles[:15] == [f"Row {i}" for i in range(1, 16)], titles
    # the hidden page was scrolled a row at a time, not slammed to the end while loading
    assert endless.evaluate("document.getElementById('s1').childElementCount") == 0, "row 1 was dropped by the site"
    # a row the site dropped can still be opened
    press(endless, "ArrowUp", 14)          # from Row 15 back to Row 1
    assert skin(endless)["focus"] == "R1 T0"
    press(endless, "ArrowRight")
    press(endless, "Enter")
    endless.wait_for_function("window.clicked === 'r1-1'", timeout=4000)
