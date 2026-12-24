/* TV app skin — content script, top frame, runs at document_start. On supported streaming sites
 * it covers the site's desktop layout from the first moment and draws the same content as a
 * F4CTi0N TV app: a big hero (the site's banner art), and rows of tiles moved through with the
 * d-pad. The real page keeps running underneath: choosing anything clicks the real element, so
 * sign-in, DRM and playback stay the site's own.
 *
 * No website flashes: until the page has been read, the cover shows the last TV screen seen for
 * this address (kept in sessionStorage) or a loading screen, then fades to the new one.
 * The skin steps aside (the page shows, with the normal overlay) on the site's player, on
 * sign-in forms, if a page can't be read, and when the user presses Menu ("Show website").
 * Depends on lib/keys.js, lib/tvapp-read.js, lib/tvapp-sites.js. Setting tvapp = false turns it off. */
(function () {
  "use strict";
  if (window.top !== window || window.__factionTvApp) return;
  const Keys = self.LumenKeys, Read = self.LumenTvRead, Sites = self.LumenTvSites;
  const forced = /[#&?]faction-tvapp\b/.test(location.href) || sessionStorage.getItem("faction-tvapp") === "1";
  if (forced) sessionStorage.setItem("faction-tvapp", "1");
  const adapter = Sites.forLocation(location, forced);
  const api = window.__factionTvApp = { active: false, lastInput: 0 };
  if (!adapter) return;

  const send = (msg) => new Promise((res) => {
    try { chrome.runtime.sendMessage(msg, (r) => { void chrome.runtime.lastError; res(r); }); } catch (_) { res(undefined); }
  });
  const GIVE_UP_MS = 9000;          // nothing readable by then: show the website instead
  const CACHE = "faction-tvapp:";

  // ------------------------------------------------------------------ UI
  const CSS = String.raw`
:host { all: initial; }
* { box-sizing: border-box; }
.app { position: fixed; inset: 0; z-index: 2147483646; background: #07080c; color: #fff; overflow: hidden;
  font-family: "Inter", "Noto Sans", "Cantarell", system-ui, sans-serif; font-size: 2.35vh;
  -webkit-font-smoothing: antialiased; opacity: 0; visibility: hidden; transition: opacity .22s ease, visibility 0s .22s; }
.app.on { opacity: 1; visibility: visible; transition: opacity .22s ease; }
.stage { position: absolute; inset: 0; transition: opacity .2s ease; }
.stage.swap { opacity: 0; }
.backdrop { position: absolute; inset: 0 0 0 22%; background: center 20%/cover no-repeat; opacity: 0; transition: opacity .35s ease;
  -webkit-mask-image: linear-gradient(to right, transparent, #000 30%), linear-gradient(to top, transparent 8%, #000 55%);
  -webkit-mask-composite: source-in; mask-composite: intersect; }
.backdrop.show { opacity: 1; }
.rowsmode .backdrop.show { opacity: .55; }
.top { position: absolute; left: 4.5vw; right: 4.5vw; top: 3.5vh; height: 3.4em; display: flex; align-items: center; gap: .4em; overflow: hidden; }
.site { font-weight: 750; font-size: 1.15em; margin-right: .9em; letter-spacing: .02em; flex: none; }
.pill { padding: .42em 1em; border-radius: 2em; color: rgba(255,255,255,.72); white-space: nowrap; flex: none;
  transition: background .12s, color .12s, transform .12s; }
.pill.current { color: #fff; background: rgba(255,255,255,.12); }
.tabs { display: flex; gap: .4em; overflow: hidden; flex: 1; min-width: 0; padding: .4em 0; }
.hint { margin-left: auto; flex: none; font-size: .72em; color: rgba(255,255,255,.4); white-space: nowrap; padding-left: 1em; }
.info { position: absolute; left: 4.5vw; top: 14vh; width: 50vw; transition: top .25s ease; }
.rowsmode .info { top: 13vh; }
.logo { max-height: 14vh; max-width: 30vw; display: block; margin-bottom: 1.6vh; object-fit: contain; object-position: left bottom; }
.rowsmode .logo { max-height: 9vh; }
.title { font-size: 2.7em; font-weight: 750; line-height: 1.08; margin: 0 0 .3em; text-shadow: 0 .1em .6em rgba(0,0,0,.6);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.rowsmode .title { font-size: 2em; }
.sub { color: rgba(255,255,255,.74); margin-bottom: .5em; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.desc { color: rgba(255,255,255,.88); line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.rowsmode .desc, .rowsmode .actions, .rowsmode .dots { display: none; }
[hidden] { display: none !important; }
.actions { display: flex; gap: .7em; margin-top: 2.4vh; }
.btn { padding: .75em 1.6em; border-radius: .8em; background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.16);
  backdrop-filter: blur(20px); transition: transform .12s, background .12s, color .12s; white-space: nowrap; font-weight: 600; }
.dots { display: flex; gap: .45em; margin-top: 2.2vh; }
.dot { width: .55em; height: .55em; border-radius: 50%; background: rgba(255,255,255,.3); transition: background .2s, width .2s; }
.dot.on { background: #fff; width: 1.6em; border-radius: .3em; }
.focus.pill, .focus.btn, .focus.chip { background: rgba(255,255,255,.95); color: #0b0d14; transform: scale(1.06);
  box-shadow: 0 0 0 3px rgba(90,160,255,.55), 0 .4em 1.4em rgba(90,160,255,.4); }
.rows { position: absolute; left: 0; right: 0; top: 40vh; bottom: 0; overflow: hidden; }
.rowsin { transition: transform .3s cubic-bezier(.2,.7,.2,1); transform: translateY(36vh); }
.row { padding-top: 1.2vh; height: 31vh; }
.row.tall { height: 40vh; }
.rhead { display: flex; align-items: center; gap: .55em; padding: 0 4.5vw; height: 4.2vh; }
.rtitle { font-weight: 700; font-size: 1.12em; margin-right: .5em; white-space: nowrap; }
.row:not(.cur) .rtitle { color: rgba(255,255,255,.65); }
.chip { padding: .28em .9em; border-radius: 2em; font-size: .85em; background: rgba(255,255,255,.08); color: rgba(255,255,255,.8);
  transition: transform .12s, background .12s; white-space: nowrap; }
.chip.current { background: rgba(255,255,255,.2); color: #fff; }
.track { display: flex; gap: 1.6vw; padding: 1.4vh 4.5vw; transition: transform .25s cubic-bezier(.2,.7,.2,1); }
.tile { flex: none; height: 21vh; aspect-ratio: 16/9; border-radius: 1.1vh; background: #1a1c25 center/cover no-repeat;
  position: relative; transition: transform .16s ease, box-shadow .16s ease; box-shadow: 0 .5vh 1.4vh rgba(0,0,0,.45); }
.row.tall .tile { height: 30vh; aspect-ratio: 2/3; }
.tile .cap { position: absolute; left: .6em; right: .6em; bottom: .5em; font-size: .8em; font-weight: 600;
  text-shadow: 0 1px 4px #000; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tile.hasimg .cap { display: none; }
.tile.focus { transform: scale(1.08); z-index: 2;
  box-shadow: 0 0 0 .35vh rgba(255,255,255,.95), 0 0 0 .8vh rgba(90,160,255,.5), 0 1.2vh 2.8vh rgba(0,0,0,.6); }
.loading .info, .loading .rows, .loading .top { opacity: .35; transition: opacity .2s; }
.spin { position: absolute; left: 50%; top: 50%; width: 5vh; height: 5vh; margin: -2.5vh; border-radius: 50%;
  border: .45vh solid rgba(255,255,255,.18); border-top-color: #fff; animation: spin .9s linear infinite; display: none; }
.loading .spin { display: block; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }`;
  const ROW_VH = { wide: 31, tall: 40 };   // must match .row heights above

  // Hide the page's own focus outlines and scrolling while the skin is up.
  const PAGE_CSS = `html[data-faction-tvapp] *:focus, html[data-faction-tvapp] *:focus-visible { outline: none !important; }
    html[data-faction-tvapp], html[data-faction-tvapp] body { overflow: hidden !important; }`;

  let host, shadow, ui, pageStyle;
  function ensureUI() {
    if (host) return;
    host = document.createElement("faction-tv-app");
    shadow = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = CSS;
    const app = document.createElement("div");
    app.className = "app";
    app.innerHTML = '<div class="stage"><div class="backdrop"></div><div class="backdrop"></div>' +
      '<div class="top"><div class="site"></div><div class="tabs"></div><div class="hint">Menu: show website</div></div>' +
      '<div class="info"><img class="logo" hidden><div class="title"></div><div class="sub"></div><div class="desc"></div>' +
      '<div class="actions"></div><div class="dots"></div></div>' +
      '<div class="rows"><div class="rowsin"></div></div></div><div class="spin"></div>';
    shadow.append(style, app);
    const q = (sel) => app.querySelector(sel);
    ui = { app, stage: q(".stage"), bd: [...app.querySelectorAll(".backdrop")], top: q(".top"), site: q(".site"), tabs: q(".tabs"),
      info: q(".info"), logo: q(".logo"), title: q(".title"), sub: q(".sub"), desc: q(".desc"), heroActions: q(".actions"),
      dots: q(".dots"), rows: q(".rowsin") };
    pageStyle = document.createElement("style");
    pageStyle.textContent = PAGE_CSS;
    const attach = () => {
      if (!host.isConnected) document.documentElement.appendChild(host);
      if (!pageStyle.isConnected) (document.head || document.documentElement).appendChild(pageStyle);
    };
    attach();
    new MutationObserver(attach).observe(document.documentElement, { childList: true });
  }
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const cssUrl = (u) => `url("${String(u).replace(/["\\\n]/g, encodeURIComponent)}")`;

  // ------------------------------------------------------------------ state
  // lines[i] = { kind: "tabs"|"hero"|"chips"|"tiles", items: [{ item, node }], col, title, rowNode?, track? }
  let model = null, lines = [], li = 0, userHidden = false, enabled = true, lastSig = "", live = false;
  let banner = null, bannerIdx = 0, pendingChoose = null, loadStart = Date.now();
  let seenRows = [], freshPage = true;   // every row read on this page so far (sites drop rows far from view)
  const colMemory = new Map();
  const tileNodes = new Map();      // image|label -> node, reused across re-reads so pictures don't reload

  function setActive(on) {
    ensureUI();
    api.active = on;
    ui.app.classList.toggle("on", on);
    host.setAttribute("data-kind", model ? model.kind : "loading");
    if (on) document.documentElement.setAttribute("data-faction-tvapp", "");
    else document.documentElement.removeAttribute("data-faction-tvapp");
    const a = document.activeElement;
    if (on && a && a !== document.body && a !== document.documentElement) try { a.blur(); } catch (_) {}
  }
  function setLoading(on) { if (ui) ui.app.classList.toggle("loading", on); }

  // ------------------------------------------------------------------ drawing
  // Everything is built once and updated in place: re-reads (the site lazy-loads all the time)
  // move existing nodes instead of rebuilding them, so nothing blinks or reloads its picture.
  const rowCache = new Map();       // row title -> { row, head, title, track, chipSig }
  let tabSig = "", actionSig = "";
  const sameKids = (parent, kids) => parent.children.length === kids.length && kids.every((k, i) => parent.children[i] === k);
  function setKids(parent, kids) { if (!sameKids(parent, kids)) parent.replaceChildren(...kids); }

  function render() {
    ensureUI();
    const m = model;
    const keep = lines[li] ? { kind: lines[li].kind, title: lines[li].title } : null;
    lines = [];
    // top bar: rebuilt only when the site's tabs change
    const tSig = JSON.stringify(m.tabs.map((t) => [t.label, !!t.current]));
    if (tSig !== tabSig) {
      tabSig = tSig;
      ui.tabs.replaceChildren(...m.tabs.map((t) => el("div", "pill" + (t.current ? " current" : ""), t.label)));
    }
    ui.site.textContent = adapter.name || m.siteName || location.hostname.replace(/^www\./, "");
    if (m.tabs.length) lines.push(line("tabs", m.tabs.map((t, i) => ({ item: t, node: ui.tabs.children[i] }))));
    // Hero: the site's banner carousel if it has one, else the page's own title and buttons.
    banner = m.rows.find((r) => r.banner) || null;
    bannerIdx = banner ? Math.min(bannerIdx, banner.tiles.length - 1) : 0;
    const aSig = banner ? "banner" : JSON.stringify(m.actions.map((x) => x.label));
    if (aSig !== actionSig) {
      actionSig = aSig;
      ui.heroActions.replaceChildren(...(banner ? [el("div", "btn", "Open")] : m.actions.map((x) => el("div", "btn", x.label))));
    }
    const heroItems = banner ? banner.tiles : m.actions;
    if (heroItems.length) {
      lines.push(line("hero", heroItems.map((x, i) => ({ item: x, node: ui.heroActions.children[banner ? 0 : i] })), "hero"));
      if (banner) lines[lines.length - 1].col = bannerIdx;
    }
    let y = 0;
    const rowEls = [], seen = new Set();
    for (const r of m.rows) {
      if (r === banner) continue;
      seen.add(r.title);
      const tall = r.tiles.filter((t) => !t.wide).length > r.tiles.length / 2;
      let c = rowCache.get(r.title);
      if (!c) {
        const row = el("div", "row"), head = el("div", "rhead"), track = el("div", "track");
        const title = el("div", "rtitle", r.title);
        head.append(title); row.append(head, track);
        c = { row, head, title, track, chipSig: "", chips: [] };
        rowCache.set(r.title, c);
      }
      c.row.className = "row " + (tall ? "tall" : "wide") + (c.row.classList.contains("cur") ? " cur" : "");
      const cSig = JSON.stringify(r.chips.map((x) => [x.label, !!x.current]));
      if (cSig !== c.chipSig) {
        c.chipSig = cSig;
        c.chips = r.chips.map((x) => el("div", "chip" + (x.current ? " current" : ""), x.label));
        setKids(c.head, [c.title, ...c.chips]);
      }
      if (r.chips.length) lines.push(line("chips", r.chips.map((x, i) => ({ item: x, node: c.chips[i] })), r.title, c.row));
      const nodes = r.tiles.map((t) => tileNode(t));
      setKids(c.track, nodes);
      lines.push(line("tiles", r.tiles.map((t, i) => ({ item: t, node: nodes[i] })), r.title, c.row, c.track));
      lines[lines.length - 1].row = r;
      rowEls.push(c.row);
      c.row._y = y; y += tall ? ROW_VH.tall : ROW_VH.wide;
    }
    for (const k of [...rowCache.keys()]) if (!seen.has(k)) rowCache.delete(k);
    setKids(ui.rows, rowEls);
    // Keep focus on the same line across re-reads.
    // A line that vanished keeps its place in the list instead of jumping to the top or bottom.
    const again = keep && !freshPage ? lines.findIndex((l) => l.kind === keep.kind && l.title === keep.title) : -1;
    const start = Math.max(0, lines.findIndex((l) => l.kind === "hero" || l.kind === "tiles"));
    li = again >= 0 ? again : (keep && !freshPage ? Math.min(li, lines.length - 1) : start);
    if (live) freshPage = false;
    host.setAttribute("data-rows", JSON.stringify(m.rows.filter((r) => r !== banner).map((r) => [r.title, r.tiles.length])));
    host.setAttribute("data-banner", banner ? String(banner.tiles.length) : "0");
    host.setAttribute("data-renders", String(+(host.getAttribute("data-renders") || 0) + 1));
    focus();
  }

  function tileNode(t) {
    const key = (t.image || "") + "|" + t.label;
    let n = tileNodes.get(key);
    if (!n) {
      n = el("div", "tile" + (t.image ? " hasimg" : ""));
      if (t.image) n.style.backgroundImage = cssUrl(t.image);
      n.append(el("div", "cap", t.label));
      tileNodes.set(key, n);
    }
    return n;
  }

  function line(kind, items, title = "", rowNode = null, track = null) {
    return { kind, items, col: Math.min(colMemory.get(kind + ":" + title) || 0, Math.max(0, items.length - 1)), title, rowNode, track };
  }

  const setText = (node, text) => { node.textContent !== text && (node.textContent = text); node.hidden = !text; };
  function renderInfo(item) {
    const m = model;
    const b = !item && banner ? banner.tiles[bannerIdx] : null;
    const t = item || b;
    const useLogo = !t && !!m.logo;
    if (useLogo && ui.logo.getAttribute("src") !== m.logo) { ui.logo.src = m.logo; ui.logo.alt = m.title; }
    ui.logo.hidden = !useLogo;
    setText(ui.title, useLogo ? "" : (t ? t.label : m.title) || "");
    setText(ui.sub, t ? t.subtitle || "" : "");
    setText(ui.desc, t ? "" : m.description || "");
    ui.heroActions.hidden = !!item;
    const dotSig = !item && banner ? banner.tiles.length + ":" + bannerIdx : "";
    if (ui.dots._sig !== dotSig) {
      ui.dots._sig = dotSig;
      ui.dots.replaceChildren(...(dotSig ? banner.tiles.map((_, i) => el("div", "dot" + (i === bannerIdx ? " on" : ""))) : []));
    }
    setBackdrop(t ? t.image : m.image);
  }

  // Two backdrop layers: the next picture loads off screen, then crossfades in. Fast d-pad
  // movement only loads the picture it settles on.
  let bdWant = "", bdTimer = 0, bdFront = 0;
  function setBackdrop(url) {
    url = url || "";
    if (url === bdWant) return;
    bdWant = url;
    clearTimeout(bdTimer);
    bdTimer = setTimeout(() => {
      const show = () => {
        if (bdWant !== url) return;
        const [cur, next] = bdFront ? [ui.bd[1], ui.bd[0]] : [ui.bd[0], ui.bd[1]];
        if (url) next.style.backgroundImage = cssUrl(url);
        next.classList.toggle("show", !!url);
        cur.classList.remove("show");
        bdFront ^= 1;
      };
      if (!url) return show();
      const im = new Image();
      im.onload = im.onerror = () => (im.decode ? im.decode().catch(() => {}) : Promise.resolve()).then(show);
      im.src = url;
    }, 90);
  }

  function focus() {
    shadow.querySelectorAll(".focus, .row.cur").forEach((n) => n.classList.remove("focus", "cur"));
    const l = lines[li];
    if (!l || !l.items.length) { ui.app.classList.remove("rowsmode"); ui.rows.style.transform = ""; renderInfo(); return; }
    const x = l.items[l.col];
    colMemory.set(l.kind + ":" + l.title, l.col);
    host.setAttribute("data-focus", x.item.label);
    const inRows = l.kind === "tiles" || l.kind === "chips";
    ui.app.classList.toggle("rowsmode", inRows);
    if (inRows) {
      x.node.classList.add("focus");
      l.rowNode.classList.add("cur");
      ui.rows.style.transform = `translateY(${-l.rowNode._y}vh)`;
      if (l.kind === "tiles") {
        renderInfo(x.item);
        // scroll the row only once the focused tile would leave the right side
        const start = l.track.children[0].offsetLeft, view = l.track.clientWidth;
        const off = Math.max(0, x.node.offsetLeft + x.node.offsetWidth * 1.5 - view);
        l.track.style.transform = `translateX(${-Math.min(off, Math.max(0, x.node.offsetLeft - start))}px)`;
        followRow(l.row, l.items.length - l.col <= 3 ? x.item.el : null);
      } else {
        const nx = lines[li + 1];
        renderInfo(nx && nx.kind === "tiles" ? nx.items[nx.col].item : null);
      }
    } else {
      ui.rows.style.transform = "";
      if (l.kind === "hero" && banner) bannerIdx = l.col;
      renderInfo();
      x.node.classList.add("focus");
      if (l.kind === "tabs") x.node.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  // Sites load more rows as you scroll, and often drop rows far from view. The page is covered,
  // so scroll it the way a person would: the highlighted row near the top of the screen. The site
  // then loads the next rows a screen ahead, never a jump to the very bottom.
  let followTimer = 0;
  function rowY(r) {
    if (!r) return null;
    if (r.box && r.box.isConnected) {
      const b = r.box.getBoundingClientRect();
      if (b.height > 0) return (r.y = b.top + window.scrollY);
    }
    return r.y == null ? null : r.y;
  }
  function followRow(r, tileEl) {
    clearTimeout(followTimer);
    followTimer = setTimeout(() => {
      try {
        const y = rowY(r);
        if (y != null) {
          const top = Math.max(0, y - innerHeight * 0.15);
          if (Math.abs(window.scrollY - top) > 8) window.scrollTo(0, top);
        }
        // near the end of a row: bring its last tiles into view so the site adds more
        if (tileEl && tileEl.isConnected) tileEl.scrollIntoView({ block: "nearest", inline: "end" });
      } catch (_) {}
    }, 120);
  }

  // Merge a new read with the rows seen before on this page. A row the site removed from the page
  // (far from view) stays in the TV list; a row the site replaced in the same spot does not.
  function mergeRows(prev, next) {
    for (const r of next) rowY(r);
    if (!prev.length) return next;
    const byTitle = new Map(next.map((r) => [r.title, r]));
    const out = [];
    for (const r of prev) {
      const n = byTitle.get(r.title);
      if (n) { if (n.y == null) n.y = r.y; out.push(n); continue; }
      const gone = !r.tiles.some((t) => t.el && t.el.isConnected);
      const replaced = r.y != null && next.some((x) => x.y != null && Math.abs(x.y - r.y) < 40);
      if (gone && !replaced) out.push(r);
    }
    // new rows go after the row that comes before them in the new read
    let at = 0;
    for (const r of next) {
      const i = out.indexOf(r);
      if (i >= 0) { at = i + 1; continue; }
      out.splice(at++, 0, r);
    }
    return out;
  }

  // ------------------------------------------------------------------ actions
  function move(dir) {
    const l = lines[li];
    if (!l) return;
    if (dir === "left" || dir === "right") {
      const c = l.col + (dir === "right" ? 1 : -1);
      if (c >= 0 && c < l.items.length) { l.col = c; focus(); }
      return;
    }
    const n = li + (dir === "down" ? 1 : -1);
    if (n >= 0 && n < lines.length) { li = n; focus(); }
  }

  // The newest read of this item: the site may have rebuilt it since the screen was drawn.
  function freshItem(l, it) {
    if (it.el && it.el.isConnected) return it;
    const same = (x) => x.label === it.label;
    let found = null;
    if (l.kind === "tiles" || l.kind === "chips") {
      const r = model.rows && model.rows.find((x) => x.title === l.title);
      found = r && (l.kind === "tiles" ? r.tiles : r.chips).find(same);
    } else if (l.kind === "hero") found = (banner ? banner.tiles : model.actions || []).find(same);
    else if (l.kind === "tabs") found = (model.tabs || []).find(same);
    return found && found.el && found.el.isConnected ? found : it;
  }

  function choose() {
    const l = lines[li];
    if (!l || !l.items.length) return;
    const it = freshItem(l, l.items[l.col].item);
    if (!live || !it.el || !it.el.isConnected) {     // drawn from the cache, or a row the site dropped: wait for the real one
      const tries = pendingChoose && pendingChoose.title === l.title && pendingChoose.label === it.label ? pendingChoose.tries + 1 : 0;
      if (tries > 6) { pendingChoose = null; setLoading(false); return; }
      pendingChoose = { kind: l.kind, title: l.title, label: it.label, tries };
      const y = rowY(l.row);
      if (y != null) window.scrollTo(0, Math.max(0, y - innerHeight * 0.15));
      setLoading(true);
      setTimeout(() => reread(true), tries ? 400 : 150);
      return;
    }
    pendingChoose = null;
    const target = it.el;
    const before = location.href;
    setLoading(true);
    setTimeout(() => setLoading(false), 4000);
    target.click();
    // A link the site didn't handle in script: follow it ourselves.
    const a = target.closest && target.closest("a[href]");
    const href = a && a.href;
    if (href && !href.startsWith("javascript:")) setTimeout(() => {
      if (location.href === before && !document.fullscreenElement && !document.querySelector("[data-faction-tv-box]")) location.assign(href);
    }, 600);
    setTimeout(() => reread(true), 450);
  }

  function back() {
    const l = lines[li];
    const home = Math.max(0, lines.findIndex((x) => x.kind === "hero" || x.kind === "tiles"));
    if (l && li !== home) { li = home; focus(); return; }
    setLoading(true);
    if (history.length > 1) history.back();
    else send({ t: "browser:back-out" });
  }

  // ------------------------------------------------------------------ cache (no flash on revisits)
  function saveCache(m) {
    try {
      const lite = { kind: "browse", title: m.title, siteName: m.siteName, description: m.description, image: m.image, logo: m.logo,
        tabs: m.tabs.map((t) => ({ label: t.label, current: t.current })), actions: m.actions.map((a) => ({ label: a.label })),
        rows: m.rows.slice(0, 12).map((r) => ({ title: r.title, banner: r.banner, chips: r.chips.map((c) => ({ label: c.label, current: c.current })),
          tiles: r.tiles.slice(0, 30).map((t) => ({ label: t.label, image: t.image, subtitle: t.subtitle, wide: t.wide })) })) };
      sessionStorage.setItem(CACHE + location.pathname, JSON.stringify(lite));
    } catch (_) {}
  }
  function loadCache() {
    try { return JSON.parse(sessionStorage.getItem(CACHE + location.pathname) || "null"); } catch (_) { return null; }
  }
  // Cover the page with the last screen for this address, or a loading screen.
  function cover() {
    const cached = loadCache();
    model = cached || { kind: "browse", title: "", tabs: [], actions: [], rows: [] };
    lastSig = "";
    render();
    setLoading(true);
    setActive(true);
  }

  // ------------------------------------------------------------------ reading the page
  // Throttled, not debounced: a page that never stops changing (autoplaying banners, timers)
  // used to put reading off for as long as it kept changing. Slow pages are read less often.
  let readTimer = 0, primed = false, sideCount = 0, lastReadAt = 0, readCost = 0;
  function reread(now) {
    if (now) { clearTimeout(readTimer); readTimer = 0; }
    if (readTimer) return;
    const wait = now ? 0 : Math.max(250, readCost * 4) - (Date.now() - lastReadAt);
    readTimer = setTimeout(() => { readTimer = 0; doRead(); }, Math.max(0, wait));
  }
  function doRead() {
    if (!enabled) return;
    if (!document.body) return reread();
    let m;
    const t0 = performance.now();
    try { m = Read.read(document, window, adapter); } catch (e) { console.warn("faction tvapp:", e); return; }
    readCost = performance.now() - t0; lastReadAt = Date.now();
    host && host.setAttribute("data-read-ms", String(Math.round(readCost)));
    const urlSide = (adapter.player && adapter.player.test(location.pathname)) || (adapter.form && adapter.form.test(location.pathname));
    // Step aside for the player or a form only once it's certain (two reads in a row, or the address says so).
    if (m.kind !== "browse") {
      sideCount++;
      if (urlSide || sideCount >= 2 || document.fullscreenElement) { model = m; live = false; setLoading(false); setActive(false); }
      else reread();
      return;
    }
    sideCount = 0;
    if (!m.rows.length && !m.actions.length) {
      // Still loading: keep the cover up; show the website if the page never becomes readable.
      if (!live && Date.now() - loadStart > GIVE_UP_MS) { setLoading(false); setActive(false); host.setAttribute("data-kind", "unreadable"); return; }
      return reread();
    }
    m.rows = seenRows = mergeRows(seenRows, m.rows);
    const sig = JSON.stringify([m.title, m.actions.map((a) => a.label), m.tabs.map((t) => t.label),
      m.rows.map((r) => [r.title, r.chips.map((c) => c.label + c.current), r.tiles.map((t) => t.label + t.image)])]);
    const wasLive = live;
    model = m;
    live = true;
    setLoading(false);
    if (sig !== lastSig) {
      lastSig = sig;
      if (!wasLive) {         // fade from the cover to the real screen
        ui.stage.classList.add("swap");
        setTimeout(() => { render(); ui.stage.classList.remove("swap"); runPending(); }, 140);
      } else render();
      saveCache(m);
    } else runPending();
    setActive(!userHidden);
    if (!primed) { primed = true; primeLazy(); }
  }
  function runPending() {
    if (!pendingChoose) return;
    const p = pendingChoose;
    const i = lines.findIndex((l) => l.kind === p.kind && l.title === p.title);
    const c = i >= 0 ? lines[i].items.findIndex((x) => x.item.label === p.label) : -1;
    if (c >= 0) { li = i; lines[i].col = c; focus(); choose(); }
    else pendingChoose = null;
  }
  // First visit: scroll through the hidden page once so lazily loaded rows appear.
  async function primeLazy() {
    const H = () => document.documentElement.scrollHeight;
    for (let y = 0, i = 0; y < H() && i < 4; y += innerHeight, i++) {
      window.scrollTo(0, y);
      await new Promise((r) => setTimeout(r, 140));
    }
    window.scrollTo(0, 0);
    reread();
    if (lines[li] && lines[li].row) followRow(lines[li].row);
  }

  // A new page is a new path or query; a hash change (in-page tabs, seasons) is the same page.
  const pageOf = () => location.origin + location.pathname + location.search;
  let lastHref = pageOf();
  setInterval(() => {
    if (pageOf() === lastHref) return;
    lastHref = pageOf();
    // Same document, new page (the site routes in script): keep a cover up until the new page is read.
    userHidden = false; primed = false; live = false; sideCount = 0; bannerIdx = 0; loadStart = Date.now();
    seenRows = []; freshPage = true; pendingChoose = null;
    colMemory.clear();
    const side = (adapter.player && adapter.player.test(location.pathname)) || (adapter.form && adapter.form.test(location.pathname));
    if (side) { setLoading(false); setActive(false); } else cover();
    reread(true);
  }, 300);
  document.addEventListener("fullscreenchange", () => reread(true));
  document.addEventListener("play", () => reread(true), true);
  document.addEventListener("pause", () => reread(true), true);

  // ------------------------------------------------------------------ keys (before the overlay)
  window.addEventListener("keydown", (e) => {
    if (!e.isTrusted) return;
    const act = Keys.action(e);
    if (act === "menu" && model && model.kind === "browse" && live) {   // toggle website / TV view
      userHidden = !userHidden; setActive(!userHidden);
      e.preventDefault(); e.stopImmediatePropagation(); return;
    }
    if (!api.active || !act) return;
    api.lastInput = Date.now();   // the overlay's full-screen player only follows a recent key press
    e.preventDefault(); e.stopImmediatePropagation();
    if (["up", "down", "left", "right"].includes(act)) move(act);
    else if (act === "select" && !e.repeat) choose();
    else if (act === "back" && !e.repeat) back();
  }, true);
  window.addEventListener("keyup", (e) => { if (api.active && Keys.action(e)) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);

  send({ t: "settings:get" }).then((s) => {
    if (s && s.tvapp === false) { enabled = false; setLoading(false); setActive(false); }
  });

  // Start: cover now (document_start, before the site paints), unless this is the player or a form.
  const sideAtStart = (adapter.player && adapter.player.test(location.pathname)) || (adapter.form && adapter.form.test(location.pathname));
  if (!sideAtStart) {
    ensureUI();
    ui.app.style.transition = "none";      // no fade-in on a fresh page: the site must never show first
    cover();
    requestAnimationFrame(() => requestAnimationFrame(() => { ui.app.style.transition = ""; }));
  }
  new MutationObserver((recs) => {
    if (recs.every((r) => host && (r.target === host || host.contains(r.target)))) return;
    reread();
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["src", "class", "aria-selected", "data-selected", "hidden"] });
  reread();
})();
