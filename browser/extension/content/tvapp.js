/* TV app skin — content script, top frame. On supported streaming sites it hides the site's
 * desktop layout and draws the same content as a F4CTi0N TV app: a top bar, a big info area and
 * rows of tiles moved through with the d-pad. The real page keeps running underneath: choosing
 * anything clicks the real element, so sign-in, DRM and playback stay the site's own.
 *
 * The skin steps aside (the page shows, with the normal overlay) on the site's player, on
 * sign-in forms, and when the user presses Menu ("Show website"). Depends on lib/keys.js,
 * lib/tvapp-read.js, lib/tvapp-sites.js. Turned off with the setting tvapp.enabled = false. */
(function () {
  "use strict";
  if (window.top !== window || window.__factionTvApp) return;
  const Keys = self.LumenKeys, Read = self.LumenTvRead, Sites = self.LumenTvSites;
  const forced = /[#&?]faction-tvapp\b/.test(location.href) || sessionStorage.getItem("faction-tvapp") === "1";
  if (forced) sessionStorage.setItem("faction-tvapp", "1");
  const adapter = Sites.forLocation(location, forced);
  const api = window.__factionTvApp = { active: false };
  if (!adapter) return;

  const send = (msg) => new Promise((res) => {
    try { chrome.runtime.sendMessage(msg, (r) => { void chrome.runtime.lastError; res(r); }); } catch (_) { res(undefined); }
  });

  // ------------------------------------------------------------------ UI
  const CSS = String.raw`
:host { all: initial; }
* { box-sizing: border-box; }
.app { position: fixed; inset: 0; z-index: 2147483646; background: #07080c; color: #fff; overflow: hidden;
  font-family: "Inter", "Noto Sans", "Cantarell", system-ui, sans-serif; font-size: clamp(14px, 1.45vw, 30px);
  -webkit-font-smoothing: antialiased; display: none; }
.app.on { display: block; }
.backdrop { position: absolute; inset: 0 0 35% 30%; background: center/cover no-repeat; opacity: 0;
  transition: opacity .45s ease; -webkit-mask-image: linear-gradient(to right, transparent, #000 35%), linear-gradient(to top, transparent, #000 40%);
  -webkit-mask-composite: source-in; mask-composite: intersect; }
.backdrop.show { opacity: .85; }
.top { position: absolute; left: 4.5vw; right: 4.5vw; top: 3.2vh; display: flex; align-items: center; gap: .5em; overflow: hidden; }
.site { font-weight: 700; font-size: 1.15em; margin-right: 1em; letter-spacing: .02em; }
.pill { padding: .45em 1.05em; border-radius: 2em; color: rgba(255,255,255,.75); white-space: nowrap;
  transition: background .12s, color .12s, transform .12s; }
.pill.current { color: #fff; background: rgba(255,255,255,.12); }
.info { position: absolute; left: 4.5vw; top: 13vh; width: 52vw; }
.logo { max-height: 4.6em; max-width: 26em; display: block; margin-bottom: .6em; }
.title { font-size: 2.6em; font-weight: 750; line-height: 1.08; margin: 0 0 .35em; text-shadow: 0 .1em .6em rgba(0,0,0,.6); }
.sub { color: rgba(255,255,255,.72); font-size: 1em; margin-bottom: .6em; min-height: 1.3em; }
.desc { color: rgba(255,255,255,.86); line-height: 1.45; max-height: 2.9em; overflow: hidden; }
.actions { display: flex; gap: .7em; margin-top: 1.2em; }
.btn { padding: .7em 1.5em; border-radius: .8em; background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.16);
  backdrop-filter: blur(20px); transition: transform .12s, background .12s, color .12s; white-space: nowrap; }
.focus.pill, .focus.btn, .focus.chip { background: rgba(255,255,255,.94); color: #0b0d14; transform: scale(1.06);
  box-shadow: 0 0 0 3px rgba(90,160,255,.55), 0 .4em 1.4em rgba(90,160,255,.4); }
.rows { position: absolute; left: 0; right: 0; top: 61vh; bottom: 0; overflow: hidden; padding-top: 1vh; }
.rowsin { transition: transform .28s cubic-bezier(.2,.7,.2,1); }
.row { margin-bottom: 2.2em; }
.rhead { display: flex; align-items: center; gap: .6em; padding: 0 4.5vw; margin-bottom: .6em; }
.rtitle { font-weight: 650; font-size: 1.1em; margin-right: .6em; }
.row:not(.cur) .rtitle { color: rgba(255,255,255,.7); }
.chip { padding: .3em .9em; border-radius: 2em; font-size: .85em; background: rgba(255,255,255,.08); color: rgba(255,255,255,.8); transition: transform .12s, background .12s; }
.chip.current { background: rgba(255,255,255,.2); color: #fff; }
.track { display: flex; gap: 1.1em; padding: .5em 4.5vw; transition: transform .25s cubic-bezier(.2,.7,.2,1); }
.tile { flex: none; width: 15em; aspect-ratio: 16/9; border-radius: .9em; background: #1a1c25 center/cover no-repeat;
  position: relative; transition: transform .16s ease, box-shadow .16s ease; box-shadow: 0 .4em 1.2em rgba(0,0,0,.4); }
.tile.tall { width: 9.5em; aspect-ratio: 2/3; }
.tile .cap { position: absolute; left: .6em; right: .6em; bottom: .5em; font-size: .8em; font-weight: 600;
  text-shadow: 0 1px 4px #000; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tile.hasimg .cap { display: none; }
.tile.focus { transform: scale(1.1); z-index: 2;
  box-shadow: 0 0 0 3px rgba(255,255,255,.95), 0 0 0 7px rgba(90,160,255,.5), 0 1em 2.4em rgba(0,0,0,.6); }
.hint { position: absolute; right: 4.5vw; bottom: 2.5vh; font-size: .78em; color: rgba(255,255,255,.45); }
.empty { position: absolute; left: 4.5vw; top: 60vh; color: rgba(255,255,255,.6); }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }`;

  let host, shadow, ui;
  function ensureUI() {
    if (host) return;
    host = document.createElement("faction-tv-app");
    shadow = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = CSS;
    const app = document.createElement("div");
    app.className = "app";
    app.innerHTML = '<div class="backdrop"></div><div class="top"></div><div class="info"></div>' +
      '<div class="rows"><div class="rowsin"></div></div><div class="hint">Menu: show website</div>';
    shadow.append(style, app);
    ui = { app, backdrop: app.querySelector(".backdrop"), top: app.querySelector(".top"), info: app.querySelector(".info"), rows: app.querySelector(".rowsin") };
    document.documentElement.appendChild(host);
    new MutationObserver(() => { if (!host.isConnected) document.documentElement.appendChild(host); })
      .observe(document.documentElement, { childList: true });
  }
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // ------------------------------------------------------------------ state
  // lines[i] = { kind: "tabs"|"actions"|"chips"|"tiles", items: [{ item, node }], col, row? }
  let model = null, lines = [], li = 0, userHidden = false, enabled = true, lastSig = "";
  const colMemory = new Map();   // row title -> column, kept across re-reads

  function setActive(on) {
    api.active = on;
    ensureUI();
    ui.app.classList.toggle("on", on);
    host.setAttribute("data-kind", model ? model.kind : "");
    // While the skin is up the page must not scroll or show under it; restore on hide.
    document.documentElement.style.setProperty("overflow", on ? "hidden" : "", on ? "important" : "");
  }

  function render() {
    ensureUI();
    const keepTitle = lines[li] && lines[li].title, keepKind = lines[li] && lines[li].kind;
    ui.top.replaceChildren(); ui.rows.replaceChildren();
    lines = [];
    const m = model;
    ui.top.append(el("div", "site", adapter.name || m.siteName || location.hostname.replace(/^www\./, "")));
    if (m.tabs.length) lines.push(line("tabs", m.tabs.map((t) => { const n = el("div", "pill" + (t.current ? " current" : ""), t.label); ui.top.append(n); return { item: t, node: n }; })));
    // info area: page hero with its buttons, replaced by the focused tile's details while on a row
    ui.heroActions = el("div", "actions");
    if (m.actions.length) lines.push(line("actions", m.actions.map((a) => { const n = el("div", "btn", a.label); ui.heroActions.append(n); return { item: a, node: n }; })));
    renderInfo(m);
    m.rows.forEach((r, ri) => {
      const row = el("div", "row"), head = el("div", "rhead"), track = el("div", "track");
      head.append(el("div", "rtitle", r.title));
      if (r.chips.length) {
        lines.push(line("chips", r.chips.map((c) => { const n = el("div", "chip" + (c.current ? " current" : ""), c.label); head.append(n); return { item: c, node: n }; }), r.title, row));
      }
      lines.push(line("tiles", r.tiles.map((t) => {
        const n = el("div", "tile" + (t.wide ? "" : " tall") + (t.image ? " hasimg" : ""));
        if (t.image) n.style.backgroundImage = `url("${t.image.replace(/"/g, "%22")}")`;
        n.append(el("div", "cap", t.label));
        track.append(n);
        return { item: t, node: n };
      }), r.title, row, track));
      row.append(head, track);
      ui.rows.append(row);
    });
    if (!m.rows.length) ui.rows.append(el("div", "empty", "Loading…"));
    // keep focus on the same line across re-reads
    const again = lines.findIndex((l) => l.kind === keepKind && l.title === keepTitle);
    li = again >= 0 ? again : Math.max(0, lines.findIndex((l) => l.kind === "actions" || l.kind === "tiles"));
    host.setAttribute("data-rows", JSON.stringify(m.rows.map((r) => [r.title, r.tiles.length])));
    focus();
  }

  function line(kind, items, title = "", rowNode = null, track = null) {
    return { kind, items, col: Math.min(colMemory.get(kind + ":" + title) || 0, Math.max(0, items.length - 1)), title, rowNode, track };
  }

  function renderInfo(m, tile) {
    ui.info.replaceChildren();
    const t = tile ? tile.label : m.title;
    if (!tile && m.logo) { const img = el("img", "logo"); img.src = m.logo; img.alt = t; ui.info.append(img); }
    else ui.info.append(el("div", "title", t));
    ui.info.append(el("div", "sub", tile ? tile.subtitle : ""));
    if (!tile && m.description) ui.info.append(el("div", "desc", m.description));
    if (!tile && ui.heroActions) ui.info.append(ui.heroActions);
    const img = tile ? tile.image : m.image;
    ui.backdrop.classList.toggle("show", !!img);
    if (img) ui.backdrop.style.backgroundImage = `url("${img.replace(/"/g, "%22")}")`;
  }

  function focus() {
    for (const l of lines) for (const x of l.items) x.node.classList.remove("focus");
    shadow.querySelectorAll(".row.cur").forEach((r) => r.classList.remove("cur"));
    const l = lines[li];
    if (!l || !l.items.length) return;
    const x = l.items[l.col];
    x.node.classList.add("focus");
    colMemory.set(l.kind + ":" + l.title, l.col);
    host.setAttribute("data-focus", x.item.label);
    if (l.kind === "tiles" || l.kind === "chips") {
      l.rowNode.classList.add("cur");
      ui.rows.style.transform = `translateY(${-l.rowNode.offsetTop}px)`;
      if (l.kind === "tiles") {
        renderInfo(model, x.item);
        // scroll the row only once the focused tile would leave the right side
        const start = l.track.children[0].offsetLeft, view = l.track.clientWidth;
        const off = Math.max(0, x.node.offsetLeft + x.node.offsetWidth * 1.6 - view);
        l.track.style.transform = `translateX(${-Math.min(off, Math.max(0, x.node.offsetLeft - start))}px)`;
        if (l.items.length - l.col <= 3) nudgeLazyLoad(x.item.el);
        // near the last row: let the site load more rows below
        if (lines.length - li <= 2) nudgeLazyLoad(document.scrollingElement.lastElementChild || document.body, true);
      }
    } else {
      if (l.kind === "tabs") x.node.scrollIntoView({ block: "nearest", inline: "nearest" });
      ui.rows.style.transform = "";
      renderInfo(model);
    }
  }

  // Sites load more rows/tiles as you scroll. The page is covered, so scroll it for them.
  function nudgeLazyLoad(target, toEnd) {
    try {
      if (toEnd) window.scrollTo(0, document.documentElement.scrollHeight);
      else target.scrollIntoView({ block: "nearest", inline: "end" });
    } catch (_) {}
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
    if (n >= 0 && n < lines.length) {
      // land on the item nearest in x when moving between button lines; tiles keep their column
      li = n;
      focus();
    }
  }

  function choose() {
    const l = lines[li];
    if (!l) return;
    const it = l.items[l.col].item;
    const target = it.el;
    if (!target || !target.isConnected) { reread(true); return; }
    const before = location.href;
    target.click();
    // A link the site didn't handle in script: follow it ourselves.
    const href = target.closest && target.closest("a[href]") && target.closest("a[href]").href;
    if (href && !href.startsWith("javascript:")) setTimeout(() => { if (location.href === before && !document.fullscreenElement && !document.querySelector("[data-faction-tv-box]")) location.assign(href); }, 600);
    setTimeout(() => reread(true), 450);
  }

  function back() {
    const l = lines[li];
    const firstContent = Math.max(0, lines.findIndex((x) => x.kind === "actions" || x.kind === "tiles"));
    if (l && (l.kind === "tiles" || l.kind === "chips") && li > firstContent + 1) { li = firstContent; focus(); return; }
    if (history.length > 1) history.back();
    else send({ t: "browser:back-out" });
  }

  // ------------------------------------------------------------------ reading the page
  let readTimer = 0, primed = false;
  function reread(now) {
    clearTimeout(readTimer);
    readTimer = setTimeout(doRead, now ? 0 : 350);
  }
  function doRead() {
    if (!enabled) return;
    let m;
    try { m = Read.read(document, window, adapter); } catch (e) { console.warn("faction tvapp:", e); return; }
    const show = m.kind === "browse" && !userHidden;
    const sig = JSON.stringify([m.kind, m.title, m.actions && m.actions.map((a) => a.label), m.tabs.map((t) => t.label),
      m.rows.map((r) => [r.title, r.chips.map((c) => c.label + c.current), r.tiles.map((t) => t.label + t.image)])]);
    model = m;
    if (show && sig !== lastSig) render();
    lastSig = sig;
    setActive(show);
    if (show && !primed) { primed = true; primeLazy(); }
  }
  // First visit: scroll through the hidden page once so lazily loaded rows appear.
  async function primeLazy() {
    const H = () => document.documentElement.scrollHeight;
    for (let y = 0, i = 0; y < H() && i < 12; y += innerHeight, i++) {
      window.scrollTo(0, y);
      await new Promise((r) => setTimeout(r, 250));
    }
    window.scrollTo(0, 0);
    reread();
  }

  new MutationObserver((recs) => {
    if (recs.every((r) => host && host.contains(r.target))) return;
    reread();
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["src", "class", "aria-selected", "data-selected", "hidden"] });
  let lastHref = location.href;
  setInterval(() => {
    if (location.href !== lastHref) { lastHref = location.href; userHidden = false; primed = false; colMemory.clear(); reread(true); }
  }, 400);
  document.addEventListener("fullscreenchange", () => reread(true));
  document.addEventListener("play", () => reread(true), true);
  document.addEventListener("pause", () => reread(true), true);

  // ------------------------------------------------------------------ keys (before the overlay)
  window.addEventListener("keydown", (e) => {
    if (!e.isTrusted) return;
    const act = Keys.action(e);
    if (act === "menu" && model && model.kind === "browse") {   // toggle website / TV view
      userHidden = !userHidden; setActive(!userHidden); if (!userHidden) render();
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
    if (s && s.tvapp === false) { enabled = false; setActive(false); }
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => reread(true), { once: true });
  else reread(true);
})();
