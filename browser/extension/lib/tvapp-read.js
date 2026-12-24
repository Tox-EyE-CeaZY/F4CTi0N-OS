/* TV app reader: turns a streaming site's page into a plain model that the TV skin draws
 * (content/tvapp.js). It reads what a screen reader reads (headings, labels, link text, image
 * alt text) plus the page's share metadata, so most sites work with no site-specific code.
 * A site adapter (lib/tvapp-sites.js) can override any step.
 *
 * Model: { kind: "browse" | "player" | "form", title, subtitle, description, image, logo,
 *          tabs: [Item], actions: [Item], rows: [{ title, chips: [Item], tiles: [Tile] }] }
 * Item: { label, el, current? }    Tile: Item + { image, subtitle, wide }
 * `el` is the real page element; choosing an item clicks it, so the site does the work. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LumenTvRead = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const CLICKABLE = 'a[href], button, [role="link"], [role="button"], [role="tab"], [role="menuitem"], [role="option"]';
  const HEADING = 'h1, h2, h3, h4, [role="heading"]';
  const CHROME_RX = /^(footer|site navigation|privacy|terms|information|follow us|legal|cookie)/i;
  const PRIMARY_RX = /\b(watch|play|resume|continue|start|get started|sign up|subscribe|try|trailer|episodes?|my list|add)\b/i;

  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const first = (...vals) => { for (const v of vals) { const c = clean(v); if (c) return c; } return ""; };
  const meta = (doc, name) => {
    const m = doc.querySelector(`meta[property="${name}"], meta[name="${name}"]`);
    return m ? clean(m.getAttribute("content")) : "";
  };

  function rectOf(el) {
    try { return el.getBoundingClientRect(); } catch (_) { return { width: 0, height: 0, top: 0, left: 0 }; }
  }
  function hidden(el, win) {
    if (!el.isConnected) return true;
    if (el.closest('[aria-hidden="true"], [hidden], faction-tv-overlay, faction-tv-app')) return true;
    const cs = win.getComputedStyle(el);
    return cs.display === "none" || cs.visibility === "hidden";
  }

  function imageOf(el, win) {
    const img = el.matches && el.matches("img") ? el : el.querySelector("img, picture img");
    if (img) {
      const src = img.currentSrc || img.getAttribute("data-src") || img.getAttribute("src") ||
        (img.getAttribute("srcset") || img.getAttribute("data-srcset") || "").split(/\s+/)[0];
      if (src && !src.startsWith("data:")) return { src: new URL(src, el.ownerDocument.baseURI).href, alt: clean(img.alt), w: img.naturalWidth, h: img.naturalHeight };
    }
    // CSS background on the element or a close child
    const cands = [el, ...el.querySelectorAll("div, span, figure")].slice(0, 12);
    for (const c of cands) {
      const bg = win.getComputedStyle(c).backgroundImage || "";
      const m = bg.match(/url\(["']?([^"')]+)["']?\)/);
      if (m && !m[1].startsWith("data:")) return { src: new URL(m[1], el.ownerDocument.baseURI).href, alt: "" };
    }
    return null;
  }

  /** Text lines of an element, as a screen reader would read them (labels first). */
  function linesOf(el) {
    const label = clean(el.getAttribute("aria-label") || el.getAttribute("title"));
    const text = String(el.innerText || el.textContent || "").split(/\n+/).map(clean).filter(Boolean)
      .filter((l) => !/^(subscribe|new|locked|play|free)$/i.test(l));
    return label ? [label, ...text.filter((t) => t !== label)] : text;
  }

  function headingText(h) {
    const img = h.querySelector("img[alt]");
    return first(h.getAttribute("aria-label"), h.innerText || h.textContent, img && img.alt);
  }

  /** Every clickable that shows a picture: the site's tiles. */
  function findTiles(doc, win, sel) {
    const out = [];
    const seen = new Set();
    for (const el of doc.querySelectorAll(sel || CLICKABLE)) {
      if (hidden(el, win)) continue;
      const img = imageOf(el, win);
      if (!img) continue;
      const r = rectOf(el);
      if (r.width < 60 || r.height < 40) continue;
      // keep the outermost clickable around one picture
      let p = el.parentElement, nested = false;
      while (p) { if (seen.has(p)) { nested = true; break; } p = p.parentElement; }
      if (nested) continue;
      seen.add(el);
      const lines = linesOf(el);
      const title = first(lines[0], img.alt);
      if (!title && !img.src) continue;
      out.push({ el, image: img.src, label: title || "Untitled", subtitle: lines.slice(1, 3).join(" · ").slice(0, 160), wide: r.width >= r.height });
    }
    return out;
  }

  /** Group tiles into rows by their nearest shared container, then name each row. */
  function groupRows(tiles, doc, win) {
    const count = new Map();
    for (const t of tiles) for (let p = t.el.parentElement; p; p = p.parentElement) count.set(p, (count.get(p) || 0) + 1);
    const rows = new Map();
    for (const t of tiles) {
      let p = t.el.parentElement;
      while (p && (count.get(p) || 0) < 2) p = p.parentElement;
      const key = p || doc.body;
      if (!rows.has(key)) rows.set(key, []);
      rows.get(key).push(t);
    }
    const tileEls = new Set(tiles.map((t) => t.el));
    const inTile = (el) => { for (let p = el; p; p = p.parentElement) if (tileEls.has(p)) return true; return false; };
    const out = [];
    for (const [box, list] of rows) {
      const { title, scope } = rowTitle(box, list[0].el, inTile);
      if (CHROME_RX.test(title)) continue;
      out.push({ title: title || "More", chips: rowChips(scope || box, list[0].el, inTile, win), tiles: list, box });
    }
    // page order
    out.sort((a, b) => (a.box.compareDocumentPosition(b.box) & 4 ? -1 : 1));
    return out;
  }

  // The row's name: aria-label on the container, else the closest heading before its first tile.
  function rowTitle(box, firstTile, inTile) {
    let label = null;
    for (let p = box, depth = 0; p && depth < 6; p = p.parentElement, depth++) {
      const hs = [...p.querySelectorAll(HEADING)].filter((h) => !inTile(h) &&
        (h.compareDocumentPosition(firstTile) & 4));
      if (hs.length) return { title: headingText(hs[hs.length - 1]), scope: p };
      const lab = clean(p.getAttribute && (p.getAttribute("aria-label") || p.getAttribute("data-title") || p.getAttribute("aa-region")));
      if (lab && !label && !/^\d+\s*\/\s*\d+$/.test(lab)) label = { title: lab.replace(/^./, (c) => c.toUpperCase()), scope: p };
      if (p.tagName === "SECTION" || p.getAttribute("role") === "region") break;
    }
    return label || { title: "", scope: null };
  }

  // Controls in the row's header (season pickers, filters): clickable, not a tile, before the tiles.
  function rowChips(scope, firstTile, inTile, win) {
    const chips = [];
    for (const el of scope.querySelectorAll('a[aria-label], [role="option"], [role="listitem"][aria-label], [role="tab"]')) {
      if (inTile(el) || !(el.compareDocumentPosition(firstTile) & 4)) continue;
      const label = first(el.getAttribute("aria-label"), el.textContent);
      if (!label || label.length > 30 || chips.some((c) => c.label === label)) continue;
      chips.push({ label, el, current: el.getAttribute("data-selected") === "true" || el.getAttribute("aria-selected") === "true" });
    }
    return chips.slice(0, 20);
  }

  function findTabs(doc, win) {
    const tabs = [];
    const squash = (x) => String(x || "").toLowerCase().replace(/[^a-z0-9]/g, "").replace(/plus$/, "");
    const site = squash(meta(doc, "og:site_name") || doc.title.split(/[:|–-]/)[0]);
    for (const nav of doc.querySelectorAll('nav, [role="navigation"], [role="tablist"], header')) {
      if (nav.closest("footer")) continue;
      for (const el of nav.querySelectorAll(CLICKABLE)) {
        if (hidden(el, win) || imageOf(el, win)) continue;
        const label = first(el.getAttribute("aria-label"), el.innerText);
        if (!label || label.length > 24 || tabs.some((t) => t.label === label)) continue;
        if (site && squash(label) && (squash(label).startsWith(site) || site.startsWith(squash(label)))) continue; // the logo link
        tabs.push({ label, el, current: el.getAttribute("aria-current") != null || /\b(active|selected|current)\b/.test(el.className || "") });
      }
      if (tabs.length >= 3) break;
    }
    return tabs.slice(0, 10);
  }

  function findHero(doc, win, tileEls) {
    const h1 = [...doc.querySelectorAll("h1")].find((h) => !hidden(h, win));
    const siteName = meta(doc, "og:site_name");
    let title = h1 ? headingText(h1) : "";
    const ogTitle = meta(doc, "og:title").replace(/^watch\s+/i, "").replace(/\s+(on|\||-|–)\s+.*$/i, "");
    if (!title) title = ogTitle || clean(doc.title).replace(/\s+(on|\||-|–)\s+.*$/i, "");
    const logoImg = h1 && h1.querySelector("img");
    const description = first(meta(doc, "og:description"), meta(doc, "description"));
    const inTile = (el) => { for (let p = el; p; p = p.parentElement) if (tileEls.has(p)) return true; return false; };
    // Climb from the title until a container holds the page's buttons and its big picture.
    const actions = [];
    let image = "";
    const big = 0.35 * win.innerWidth;
    for (let p = h1 ? h1.parentElement : null, depth = 0; p && depth < 7 && !(actions.length && image); p = p.parentElement, depth++) {
      if (!actions.length) {
        for (const el of p.querySelectorAll(CLICKABLE)) {
          if (hidden(el, win) || inTile(el)) continue;
          const label = first(el.getAttribute("aria-label"), el.innerText);
          if (!label || label.length > 28 || actions.some((a) => a.label === label)) continue;
          const r = rectOf(el);
          if (r.width < 30 || r.height < 20) continue;
          actions.push({ label, el, primary: PRIMARY_RX.test(label) });
        }
      }
      if (!image) {
        for (const c of [p, ...p.querySelectorAll("img, div")].slice(0, 120)) {
          if (inTile(c) || (logoImg && c === logoImg)) continue;
          const r = rectOf(c);
          if (r.width < big || r.height < 0.25 * win.innerHeight) continue;   // the page's big picture, not a badge
          let src = "";
          if (c.tagName === "IMG") src = c.currentSrc || c.src;
          else { const m = (win.getComputedStyle(c).backgroundImage || "").match(/url\(["']?([^"')]+)["']?\)/); src = m ? m[1] : ""; }
          if (src && !src.startsWith("data:") && !/logo/i.test(src)) { image = new URL(src, doc.baseURI).href; break; }
        }
      }
    }
    const og = meta(doc, "og:image");
    if (!image && og && !/logo/i.test(og)) image = og;
    actions.sort((a, b) => (b.primary ? 1 : 0) - (a.primary ? 1 : 0));
    return { title, siteName, description, image, logo: logoImg ? logoImg.currentSrc || logoImg.src : "", actions: actions.slice(0, 5) };
  }

  /** What kind of screen this is: the site's own player, a sign-in form, or something to browse. */
  function kindOf(doc, win, adapter) {
    const loc = win.location;
    if (doc.fullscreenElement) return "player";
    if (adapter && adapter.player && adapter.player.test(loc.pathname)) return "player";
    for (const v of doc.querySelectorAll("video")) {
      const r = rectOf(v);
      const big = r.width * r.height > 0.5 * win.innerWidth * win.innerHeight;
      if (big && !v.paused && !v.muted) return "player";
    }
    if (adapter && adapter.form && adapter.form.test(loc.pathname)) return "form";
    const field = [...doc.querySelectorAll('input[type="password"], input[type="email"], input[autocomplete="username"]')].find((i) => !hidden(i, win) && rectOf(i).width > 0);
    if (field) return "form";
    return "browse";
  }

  function read(doc, win, adapter) {
    adapter = adapter || {};
    const kind = kindOf(doc, win, adapter);
    if (kind !== "browse") return { kind, rows: [], tabs: [], actions: [] };
    const tiles = (adapter.tiles || findTiles)(doc, win, adapter.tileSelector);
    const tileEls = new Set(tiles.map((t) => t.el));
    const hero = (adapter.hero || findHero)(doc, win, tileEls);
    let rows = (adapter.rows || groupRows)(tiles, doc, win);
    if (adapter.skipRow) rows = rows.filter((r) => !adapter.skipRow.test(r.title));
    const tabs = (adapter.tabs || findTabs)(doc, win);
    rows = rows.filter((r) => r.tiles.length);
    if (!hero.image && rows.length) hero.image = rows[0].tiles[0].image || "";   // e.g. the site's hero is a muted trailer
    return { kind, tabs, ...hero, rows };
  }

  return { read, kindOf, findTiles, groupRows, findTabs, findHero, linesOf };
});
