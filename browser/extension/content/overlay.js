/* F4CTi0N OS overlay — content script (all frames) and new-tab page.
 * Spatial navigation, focus ring, virtual cursor, on-screen keyboard, TV menu,
 * toasts and install prompts. Depends on lib/{keys,spatial,osk}.js and content/style.js. */
(function () {
  "use strict";
  if (window.__factionOverlay) return;
  window.__factionOverlay = true;

  const Keys = self.LumenKeys, Spatial = self.LumenSpatial, OSK = self.LumenOSK;
  const TOP = window.top === window;
  const IS_EXT_PAGE = location.protocol === "chrome-extension:";
  const LONG_PRESS_MS = 500;
  // content/tvapp.js owns the keys and the screen while its TV view is up
  const tvApp = () => TOP && window.__factionTvApp && window.__factionTvApp.active;

  const localStart = location.protocol === "file:" && !globalThis.chrome?.runtime?.id;
  const send = (msg) => new Promise((res) => {
    if (localStart) {
      if (msg.t === "nav:open") location.href = msg.url;
      if (msg.t === "nav:search") location.href = "https://www.google.com/search?q=" + encodeURIComponent(msg.text);
      if (msg.t === "browser:exit" || msg.t === "browser:back-out") window.close();
      if (msg.t === "settings:get") return res({ ...settings, gamepadActive: true });
      return res(undefined);
    }
    try { chrome.runtime.sendMessage(msg, (r) => { void chrome.runtime.lastError; res(r); }); }
    catch (_) { res(undefined); }
  });

  let settings = { passthrough: [], cursorSpeed: 1, gamepadActive: false };
  send({ t: "settings:get" }).then((s) => { if (s && !s.error) { settings = s; applyHostClasses(); startGamepad(); } });

  // ------------------------------------------------------------------ UI root
  let host = null, shadow = null, ui = {};
  function ensureUI() {
    if (shadow) return;
    host = document.createElement("faction-tv-overlay");
    shadow = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = self.LumenStyle;
    const layer = document.createElement("div");
    layer.className = "layer";
    layer.innerHTML = '<div class="ring"></div><div class="cursor"></div><div class="toasts"></div>';
    shadow.append(style, layer);
    ui = { layer, ring: layer.querySelector(".ring"), cursor: layer.querySelector(".cursor"), toasts: layer.querySelector(".toasts") };
    (document.body || document.documentElement).appendChild(host);
    applyHostClasses();
    // Restore a removed host. Reordering siblings can loop with another observer.
    new MutationObserver(() => {
      if (!host.isConnected) (document.body || document.documentElement).appendChild(host);
    }).observe(document.body || document.documentElement, { childList: true });
  }
  function applyHostClasses() {
    if (!host) return;
    host.classList.toggle("lite", settings.tier === "lite");
    host.classList.toggle("reduce-motion", !!settings.reduceMotion);
  }
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // ------------------------------------------------------------------ state
  const state = {
    mode: "nav",          // nav | cursor
    current: null,        // element the ring is on
    editing: false,       // a text field is being edited directly
    pointerActive: false, // a real mouse is in use: hide the ring
    selectTimer: null,
  };
  const layers = [];      // modal UI stack: {root, onBack, focusables(), onKey?}

  function passthrough() {
    const here = location.href.replace(/^https?:\/\//, "");
    return (settings.passthrough || []).some((p) => p && here.startsWith(p));
  }
  function fullscreenMedia() {
    const f = document.fullscreenElement;
    return !!tvVideo || (!!f && (f.tagName === "VIDEO" || !!f.querySelector?.("video")));
  }

  // ------------------------------------------------------------------ TV video mode
  // A video the person started (not a muted autoplay preview) fills the TV with nothing but the
  // player: element full screen when Chrome allows it (the OK press that started playback is a user
  // gesture for a few seconds), otherwise the player is pinned over the whole window with page
  // styling. While it's on: OK = play/pause, left/right = seek 10 s, up/down wake the player's own
  // controls, Back leaves the video (the page's Back, e.g. to the show page).
  let tvVideo = null;        // { video, box, mode: "fullscreen" | "fit" }
  // A viewing session: once the person has started a video, the next one that starts on the site
  // within a short while is part of it, with no key press needed. Players play an ad first and
  // then swap in another <video> for the show, and autoplay the next episode (a new URL, sometimes
  // a whole new page), long after the last key press. Kept in the site's sessionStorage so it
  // survives a page load; Back ends it, and it lapses SESSION_GAP_MS after the last video stopped.
  const SESSION_KEY = "faction-tv-session", SESSION_GAP_MS = 30000;
  function sessionAlive() {
    try { return Date.now() - Number(sessionStorage.getItem(SESSION_KEY) || 0) < SESSION_GAP_MS; } catch (_) { return false; }
  }
  function touchSession() { try { sessionStorage.setItem(SESSION_KEY, String(Date.now())); } catch (_) {} }
  function endSession() { try { sessionStorage.removeItem(SESSION_KEY); } catch (_) {} }
  let lastInputAt = 0;
  const TV_INPUT_WINDOW_MS = 20000;
  addEventListener("keydown", (e) => { if (e.isTrusted) lastInputAt = Date.now(); }, true);
  addEventListener("pointerdown", (e) => { if (e.isTrusted) lastInputAt = Date.now(); }, true);
  function playerBox(v) {
    // The player's own frame: the outermost ancestor that is still about the video's size, so the
    // site's controls (siblings of the video) come along.
    const r = v.getBoundingClientRect();
    let box = v;
    for (let p = v.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      const q = p.getBoundingClientRect();
      if (q.width > r.width * 1.25 + 8 || q.height > r.height * 1.25 + 8) break;
      box = p;
    }
    return box;
  }
  function wantsTV(v) {
    if (!(v instanceof HTMLVideoElement) || tvVideo?.video === v || declined.has(v) || passthrough()) return false;
    if (v.muted || v.volume === 0) return false;              // autoplay previews and hero trailers
    const skinInput = (window.__factionTvApp && window.__factionTvApp.lastInput) || 0;  // keys content/tvapp.js took
    const inSession = sessionAlive();
    if (!inSession && Date.now() - Math.max(lastInputAt, skinInput) > TV_INPUT_WINDOW_MS) return false;
    const r = v.getBoundingClientRect();
    return r.width >= innerWidth * 0.4 && r.height >= innerHeight * 0.3;
  }
  let tvStyle = null;
  // Pinning the player over the window. Everything outside it is hidden (the site's header and
  // show bars sat on top of the video before), and the player's ancestors lose the transforms,
  // filters and containment that would make position: fixed relative to them instead of the window
  // (that left the player offset under a black bar). Only the ancestors and the rest of the page
  // are touched: the player's own controls keep their own show/hide rules.
  function fitBox(box) {
    if (!tvStyle) {
      tvStyle = document.createElement("style");
      tvStyle.textContent = `
        html[data-faction-tv-video], html[data-faction-tv-video] body { overflow: hidden !important; background: #000 !important; }
        html[data-faction-tv-video] body *:not([data-faction-tv-box]):not([data-faction-tv-box] *):not([data-faction-tv-anc]):not(faction-tv-overlay) {
          visibility: hidden !important; }
        [data-faction-tv-anc] { transform: none !important; filter: none !important; backdrop-filter: none !important;
          perspective: none !important; contain: none !important; will-change: auto !important; clip-path: none !important;
          mask: none !important; container-type: normal !important; }
        [data-faction-tv-box] { position: fixed !important; inset: 0 !important; width: 100vw !important;
          height: 100vh !important; max-width: none !important; max-height: none !important; margin: 0 !important;
          transform: none !important; z-index: 2147483646 !important; background: #000 !important; visibility: visible !important; }
        [data-faction-tv-box] video, video[data-faction-tv-box] { width: 100% !important; height: 100% !important; object-fit: contain !important; }
        iframe[data-faction-tv-box] { border: 0 !important; }`;
    }
    (document.head || document.documentElement).appendChild(tvStyle);
    document.documentElement.setAttribute("data-faction-tv-video", "");
    for (let p = box.parentElement; p && p !== document.documentElement; p = p.parentElement) p.setAttribute("data-faction-tv-anc", "");
    box.setAttribute("data-faction-tv-box", "");
  }
  function unfitBox(box) {
    box.removeAttribute("data-faction-tv-box");
    document.querySelectorAll("[data-faction-tv-anc]").forEach((e) => e.removeAttribute("data-faction-tv-anc"));
    document.documentElement.removeAttribute("data-faction-tv-video");
  }
  // A player inside an iframe can only pin itself over its frame, so each page above it pins the
  // iframe element over its own window in turn.
  const parentFits = new Map();   // iframe element -> true while it is pinned for a player inside
  function tellParent(on) {
    if (!TOP) try { parent.postMessage({ factionTvFit: on }, "*"); } catch (_) {}
  }
  addEventListener("message", (e) => {
    if (!e.data || typeof e.data.factionTvFit !== "boolean") return;
    const frame = [...document.querySelectorAll("iframe,frame")].find((f) => f.contentWindow === e.source);
    if (!frame) return;
    if (e.data.factionTvFit) {
      if (tvVideo) return;   // a player in this page already has the screen
      parentFits.set(frame, true);
      fitBox(frame);
      tellParent(true);
    } else if (parentFits.delete(frame)) {
      unfitBox(frame);
      tellParent(false);
    }
  });
  function wantFullscreen() {
    // Element full screen needs a user gesture. If an ad used up the one from the Watch press, the
    // next remote key (a trusted key press) provides one; the player is pinned until then anyway.
    if (!tvVideo || tvVideo.mode === "fullscreen" || document.fullscreenElement || !TOP) return;
    const box = tvVideo.box;
    const gesture = navigator.userActivation ? navigator.userActivation.isActive : true;
    if (gesture && box.requestFullscreen) {
      box.requestFullscreen({ navigationUI: "hide" })
        .then(() => { if (tvVideo?.box === box) tvVideo.mode = "fullscreen"; })
        .catch(() => {});
    }
  }
  function enterTV(v) {
    const box = playerBox(v);
    tvVideo = { video: v, box, mode: "fit" };
    touchSession();
    fitBox(box);   // pinned over the window right away; also makes the video fill the box in full screen
    showRing();   // its tick sees tvVideo and hides the ring
    tellParent(true);
    wantFullscreen();
    requestAnimationFrame(() => requestAnimationFrame(checkPinned));
  }
  // Scrolling is locked only while the player really covers the window. If the site's layout still
  // keeps it from filling the screen (part of it, and its controls, off screen with no way to
  // scroll there), give the page back: no TV video mode for that video, normal navigation and
  // scrolling, the player scrolled into view.
  const declined = new WeakSet();
  function pinnedOk() {
    if (!tvVideo || tvVideo.mode === "fullscreen" || document.fullscreenElement) return true;
    const r = tvVideo.box.getBoundingClientRect();
    return r.top <= 1 && r.left <= 1 && r.right >= innerWidth - 1 && r.bottom >= innerHeight - 1;
  }
  function checkPinned() {
    if (pinnedOk()) return;
    const { video, box } = tvVideo;
    declined.add(video);
    leaveTV(false);
    box.scrollIntoView({ block: "center" });
  }
  function swapTV(v) {
    // The ad ended and the show's own video started (or the other way round): move over to it.
    const old = tvVideo, box = playerBox(v), fs = document.fullscreenElement;
    if (old.box === box || old.box.contains(box) || (fs && fs.contains(box))) { tvVideo.video = v; return; }
    unfitBox(old.box);
    tvVideo = { video: v, box, mode: "fit" };
    fitBox(box);
    // The old full-screen element no longer holds the video: leave it (the new box is pinned over
    // the window meanwhile) and go back to full screen on the next key press.
    if (fs) document.exitFullscreen().catch(() => {});
    wantFullscreen();
    requestAnimationFrame(() => requestAnimationFrame(checkPinned));
  }
  function leaveTV(end = true) {
    if (!tvVideo) return;
    const { box, mode } = tvVideo;
    tvVideo = null;
    if (end) endSession(); else touchSession();
    unfitBox(box);
    tellParent(false);
    if (mode === "fullscreen" && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }
  function tvKey(act) {
    const v = tvVideo.video;
    wantFullscreen();   // a key press is a fresh gesture
    if (act === "select") {
      const skip = playerSkipButton();
      if (skip) { activate(skip); return true; }
      v.paused ? v.play() : v.pause();
      return true;
    }
    if (act === "left" || act === "right") {
      if (Number.isFinite(v.duration)) v.currentTime = Math.max(0, Math.min(v.duration - 1, v.currentTime + (act === "left" ? -10 : 10)));
      wakeControls();
      return true;
    }
    if (act === "up" || act === "down") { wakeControls(); return true; }
    if (act === "back") { leaveTV(); goBack(); return true; }
    return false;
  }
  // The player's own "Skip Intro" / "Skip Recap" / "Next Episode" buttons: in full screen the ring
  // is hidden, so OK presses one while it is on screen. Ads have no such button on these sites
  // and nothing here skips them: an ad's own "skip" is left to the site.
  const SKIP_RE = /^\s*(skip (intro|recap|credits|opening|preview)|next episode|play next|watch next)\b/i;
  function playerSkipButton() {
    const box = tvVideo.box;
    for (const b of box.querySelectorAll("button, [role=button], a")) {
      const label = (b.innerText || b.getAttribute("aria-label") || "").trim();
      if (!SKIP_RE.test(label) || /\bad\b|advert/i.test(label)) continue;
      const r = b.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      if (b.checkVisibility && !b.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
      return b;
    }
    return null;
  }
  function wakeControls() {
    const r = tvVideo.box.getBoundingClientRect();
    const o = { bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + r.height * 0.6 };
    tvVideo.box.dispatchEvent(new MouseEvent("mousemove", o));
    tvVideo.video.dispatchEvent(new MouseEvent("mousemove", o));
  }
  document.addEventListener("playing", (e) => {
    if (!wantsTV(e.target)) return;
    tvVideo ? swapTV(e.target) : enterTV(e.target);
  }, true);
  document.addEventListener("fullscreenchange", () => {
    if (document.fullscreenElement || tvVideo?.mode !== "fullscreen") return;
    // The site tore the player down (next episode): unpin but keep the session, so the next video
    // fills the screen again. Otherwise Esc or the player's own button: the person left it.
    const gone = !tvVideo.video.isConnected || !tvVideo.box.isConnected;
    leaveTV(!gone);
  });
  addEventListener("popstate", () => leaveTV());
  function adoptPlaying() {
    for (const v of document.querySelectorAll("video")) {
      if (!v.paused && !v.ended && wantsTV(v)) { enterTV(v); return; }
    }
  }
  setTimeout(adoptPlaying, 0);   // after the rest of the overlay is set up
  // The video was removed (the ad's player torn down before the show's starts): unpin but keep the
  // session, so the next video on this page goes straight back to full screen. A different page
  // (the site's own navigation) ends the session.
  setInterval(() => {
    if (tvVideo) touchSession();
    else if (sessionAlive()) adoptPlaying();   // e.g. the next episode on a new page started before we loaded
    if (tvVideo && !tvVideo.video.isConnected) { leaveTV(false); return; }
    if (tvVideo) checkPinned();   // the site re-laid out the page under the pinned player
  }, 1000);

  // ------------------------------------------------------------------ candidates
  const SEL = [
    "a[href]", "button", "input:not([type=hidden])", "select", "textarea", "summary", "iframe",
    "[tabindex]:not([tabindex='-1'])", "[contenteditable='']", "[contenteditable='true']",
    "[role=button]", "[role=link]", "[role=tab]", "[role=menuitem]", "[role=option]", "[role=checkbox]",
    "[role=switch]", "[role=radio]", "[role=textbox]", "[role=searchbox]", "[role=slider]", "[role=combobox]",
    "[onclick]", "video[controls]",
  ].join(",");

  function deepActive(root = document) {
    let a = root.activeElement;
    while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
    return a;
  }

  function collect(root, out, depth = 0) {
    root.querySelectorAll(SEL).forEach((e) => out.push(e));
    if (depth > 4) return;
    // Open shadow roots (web components).
    root.querySelectorAll("*").forEach((e) => { if (e.shadowRoot && e !== host) collect(e.shadowRoot, out, depth + 1); });
  }

  function usable(e, rect, vh, vw) {
    if (e === host || e.disabled || e.closest?.("[inert],[aria-hidden=true]")) return false;
    if (rect.width < 4 || rect.height < 4) return false;
    if (rect.bottom < -vh || rect.top > vh * 2 || rect.right < -vw || rect.left > vw * 2) return false;
    if (e.checkVisibility && !e.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    // In view: must not be covered by something else (e.g. behind a modal).
    if (rect.top >= 0 && rect.bottom <= vh && rect.left >= 0 && rect.right <= vw) {
      const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
      const hit = e.getRootNode().elementFromPoint ? e.getRootNode().elementFromPoint(x, y) : document.elementFromPoint(x, y);
      if (hit && hit !== e && !e.contains(hit) && !hit.contains(e) && hit !== host) return false;
    }
    return true;
  }

  function candidates() {
    const raw = [];
    collect(document, raw);
    const vh = innerHeight, vw = innerWidth, out = [], set = new Set(raw);
    for (const e of raw) {
      const rect = e.getBoundingClientRect();
      if (!usable(e, rect, vh, vw)) continue;
      // Skip an element nested in another candidate of about the same size (e.g. <a><div role=button>).
      let p = e.parentElement, dup = false;
      for (let i = 0; p && i < 4; i++, p = p.parentElement) {
        if (set.has(p)) {
          const pr = p.getBoundingClientRect();
          if (pr.width * pr.height <= rect.width * rect.height * 1.6) { dup = true; break; }
        }
      }
      if (!dup) out.push({ el: e, rect });
    }
    return out;
  }

  // ------------------------------------------------------------------ focus ring
  let ringRAF = 0;
  function showRing() {
    ensureUI();
    const tick = () => {
      const c = state.current;
      const on = c && c.isConnected && state.mode === "nav" && !state.pointerActive && !layers.length && !passthrough() && !tvVideo && !tvApp();
      ui.ring.classList.toggle("on", !!on);
      if (on) {
        const r = c.getBoundingClientRect(), pad = 4;
        Object.assign(ui.ring.style, { left: r.left - pad + "px", top: r.top - pad + "px", width: r.width + pad * 2 + "px", height: r.height + pad * 2 + "px" });
        ringRAF = requestAnimationFrame(tick);
      } else ringRAF = 0;
    };
    if (!ringRAF) ringRAF = requestAnimationFrame(tick);
  }

  function focusEl(e) {
    state.current = e;
    state.editing = false;
    if (e.tagName !== "IFRAME") {
      if (e.tabIndex < 0 && !e.hasAttribute("tabindex")) e.setAttribute("tabindex", "-1");
      try { e.focus({ preventScroll: true, focusVisible: true }); } catch (_) {}
    } else {
      // Keep the ring on the frame without moving keyboard focus into it yet.
      if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur?.();
    }
    const r = e.getBoundingClientRect();
    const margin = Math.min(160, innerHeight * 0.15);
    if (r.top < margin || r.bottom > innerHeight - margin || r.left < 0 || r.right > innerWidth) {
      e.scrollIntoView({ block: r.height > innerHeight * 0.6 ? "start" : "center", inline: "nearest", behavior: "smooth" });
    }
    showRing();
  }

  function inViewport(r) {
    return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
  }

  function scrollContainer(from) {
    for (let p = from; p && p !== document.documentElement; p = p.parentElement || p.getRootNode()?.host) {
      if (!(p instanceof Element)) break;
      const s = getComputedStyle(p);
      if (/(auto|scroll)/.test(s.overflowY + s.overflowX) && (p.scrollHeight > p.clientHeight + 4 || p.scrollWidth > p.clientWidth + 4)) return p;
    }
    return document.scrollingElement || document.documentElement;
  }

  // A thin line just outside the viewport on the side we come from, used when nothing on screen has focus.
  function edgeRect(dir) {
    const w = innerWidth, h = innerHeight;
    return { down: { left: 0, top: -2, width: w, height: 1 }, up: { left: 0, top: h + 1, width: w, height: 1 },
             right: { left: -2, top: 0, width: 1, height: h }, left: { left: w + 1, top: 0, width: 1, height: h } }[dir];
  }

  // How far past the viewport edge the target starts (0 = on screen).
  function beyond(r, dir) {
    if (dir === "down") return Math.max(0, r.top - innerHeight);
    if (dir === "up") return Math.max(0, -r.bottom);
    if (dir === "right") return Math.max(0, r.left - innerWidth);
    return Math.max(0, -r.right);
  }

  function navigate(dir) {
    const items = candidates();
    let from = state.current && state.current.isConnected ? state.current.getBoundingClientRect() : null;
    if (!from || !inViewport(from)) from = edgeRect(dir);
    const i = Spatial.pick(from, items, dir);
    const far = dir === "up" || dir === "down" ? innerHeight * 0.8 : innerWidth * 0.8;
    // Jump to the next element unless it is far off-screen (e.g. a long article): then scroll and read.
    if (i >= 0 && beyond(items[i].rect, dir) < far) return focusEl(items[i].el);
    const sc = scrollContainer(state.current);
    const before = [sc.scrollLeft, sc.scrollTop];
    const dy = dir === "up" ? -1 : dir === "down" ? 1 : 0, dx = dir === "left" ? -1 : dir === "right" ? 1 : 0;
    sc.scrollBy({ left: dx * innerWidth * 0.5, top: dy * innerHeight * 0.5, behavior: "instant" });
    // Can't scroll further and nothing to go to: hand focus back to the parent frame.
    if (sc.scrollLeft === before[0] && sc.scrollTop === before[1] && !TOP && i < 0) send({ t: "frame:exit", dir });
  }

  // ------------------------------------------------------------------ activation
  function pointerSeq(target, x, y) {
    const o = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, button: 0, view: window };
    target.dispatchEvent(new PointerEvent("pointerdown", { ...o, pointerType: "mouse", isPrimary: true }));
    target.dispatchEvent(new MouseEvent("mousedown", o));
    target.dispatchEvent(new PointerEvent("pointerup", { ...o, pointerType: "mouse", isPrimary: true }));
    target.dispatchEvent(new MouseEvent("mouseup", o));
    target.dispatchEvent(new MouseEvent("click", o));
  }

  // A video that is playing (or paused part-way) with sound, big enough to be the main picture.
  function mainVideo() {
    const vw = innerWidth, vh = innerHeight;
    for (const v of document.querySelectorAll("video")) {
      if (v.muted || v.volume === 0 || v.ended || (v.paused && !(v.currentTime > 0))) continue;
      const r = v.getBoundingClientRect();
      if (r.width >= vw * 0.3 && r.height >= vh * 0.25) return v;
    }
    return null;
  }
  // Ads put a click-catcher (a link to the advertiser) over the picture. OK on anything that covers
  // most of the playing video toggles the video itself and never clicks through to the ad.
  function coversVideo(e, v) {
    if (e === v || e.contains?.(v)) return false;
    const a = e.getBoundingClientRect(), b = v.getBoundingClientRect();
    const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    return w > 0 && h > 0 && w * h >= b.width * b.height * 0.6;
  }
  let mediaOn = false;
  function reportMedia() {
    const on = !!mainVideo();
    if (on !== mediaOn) { mediaOn = on; send({ t: "media:playing", on }); }
  }
  document.addEventListener("playing", reportMedia, true);
  document.addEventListener("pause", reportMedia, true);
  document.addEventListener("ended", reportMedia, true);
  document.addEventListener("volumechange", reportMedia, true);
  setInterval(reportMedia, 1000);

  function activate(e) {
    if (!e) return;
    const v = e.tagName !== "VIDEO" && mainVideo();
    if (v && coversVideo(e, v)) { v.paused ? v.play() : v.pause(); return; }
    const info = Keys.describe(e);
    if (info.kind === "text") return openOSKFor(e);
    if (e.tagName === "IFRAME") { state.current = e; e.focus(); return; }
    if (e.tagName === "SELECT") { try { e.showPicker(); } catch (_) { e.focus(); } return; }
    if (e.tagName === "VIDEO") { e.paused ? e.play() : e.pause(); return; }
    const r = e.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (e.tagName === "A" || e.tagName === "BUTTON" || e.tagName === "SUMMARY" || e.tagName === "INPUT") e.click();
    else pointerSeq(e, x, y);
  }

  // ------------------------------------------------------------------ text editing (any frame)
  let editTarget = null;
  function nativeSet(field, value) {
    const proto = field.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function fieldValue(f) { return f.isContentEditable ? f.innerText : f.value || ""; }
  function applyEdit(f, op) {
    if (!f) return "";
    f.focus({ preventScroll: true });
    switch (op.op) {
      case "insert":
        if (!document.execCommand("insertText", false, op.text)) {
          if (!f.isContentEditable) nativeSet(f, fieldValue(f) + op.text);
        }
        break;
      case "backspace":
        if (!document.execCommand("delete") && !f.isContentEditable) nativeSet(f, fieldValue(f).slice(0, -1));
        break;
      case "clear":
        if (f.isContentEditable) { getSelection().selectAllChildren(f); document.execCommand("delete"); }
        else { f.select?.(); if (!document.execCommand("delete")) nativeSet(f, ""); }
        break;
      case "submit": submitField(f); break;
    }
    return fieldValue(f);
  }
  function submitField(f) {
    if (f.tagName === "TEXTAREA" || f.isContentEditable) return;
    const o = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true };
    const ok = f.dispatchEvent(new KeyboardEvent("keydown", o));
    f.dispatchEvent(new KeyboardEvent("keypress", o));
    f.dispatchEvent(new KeyboardEvent("keyup", o));
    if (ok && f.form) { try { f.form.requestSubmit(); } catch (_) { f.form.submit(); } }
  }

  function openOSKFor(f) {
    editTarget = f;
    state.current = f;
    state.editing = false;
    f.focus({ preventScroll: true });
    f.scrollIntoView({ block: "center", behavior: "smooth" });
    const req = { value: fieldValue(f), hint: OSK.hintFor(f.type, f.inputMode), secret: f.type === "password",
                  placeholder: f.placeholder || f.getAttribute("aria-label") || "" };
    if (TOP) oskShow({ ...req, local: true });
    else { oskRemote = true; send({ t: "osk:open", ...req }); }
  }

  // Sub-frame side: keys go to the top frame's keyboard; edits come back.
  let oskRemote = false;
  globalThis.chrome?.runtime?.onMessage?.addListener((msg, _s, reply) => {
    if (IS_EXT_PAGE) return; // extension pages only take worker broadcasts addressed to their tab (below)
    return onMessage(msg, reply);
  });
  function onMessage(msg, reply) {
    switch (msg.t) {
      case "osk:emit":
        if (msg.op === "close") { oskRemote = false; editTarget = null; reply({}); return; }
        reply({ value: applyEdit(editTarget, msg) });
        if (msg.op === "submit") { oskRemote = false; editTarget = null; }
        return;
      case "osk:show": if (TOP) oskShow({ ...msg, local: false }); reply({}); return;
      case "osk:key": if (TOP && osk) oskKey(msg.action); reply({}); return;
      case "osk:phone": if (TOP && osk) oskPhone(msg); reply({}); return;
      case "toast": if (TOP) toast(msg.text); reply({}); return;
      case "prompt:install": if (TOP) { promptInstall(msg); reply({ shown: true }); } return;
      case "menu:open": if (TOP) openMenu(msg.focusUrl); reply({}); return;
      case "mode:cursor": if (TOP) setMode("cursor"); reply({}); return;
      case "frame:exit":
        if (TOP) {
          const fr = document.activeElement;
          if (fr && fr.tagName === "IFRAME") { fr.blur(); window.focus(); state.current = fr; navigate(msg.dir || "down"); }
        }
        reply({});
        return;
    }
  }
  // New-tab page is an extension page: the worker reaches it by runtime broadcast.
  if (IS_EXT_PAGE && chrome.tabs?.getCurrent) {
    chrome.tabs.getCurrent((tab) => {
      chrome.runtime.onMessage.addListener((msg, _s, reply) => {
        if (msg._tab !== tab?.id) return;
        onMessage(msg, reply);
        return true;
      });
    });
  }

  // ------------------------------------------------------------------ on-screen keyboard (top frame UI)
  let osk = null; // {kb, root, value, local, field, secret, placeholder}
  function oskShow(o) {
    ensureUI();
    oskClose(true);
    const kb = new OSK.Keyboard(o.hint);
    const root = el("div", "osk glass");
    ui.layer.appendChild(root);
    osk = { kb, root, value: o.value || "", local: o.local, field: o.local ? (o.field || editTarget) : null,
            frameId: o.frameId, secret: o.secret, placeholder: o.placeholder || "" };
    renderOSK();
    send({ t: "osk:announce", open: true, value: osk.value, hint: o.placeholder || o.hint, mode: o.secret ? "password" : (o.hint || "text") });
  }
  // Typing from the phone remote (faction-remote routes it here while our OSK is open).
  async function oskPhone(m) {
    if (!osk) return;
    if (typeof m.text === "string" && m.text) await oskEmit({ op: "insert", text: m.text });
    else if (m.key === "BackSpace") await oskEmit({ op: "backspace" });
    else if (m.key === "Enter") { await oskEmit({ op: "submit" }); return oskClose(); }
    else if (m.key === "Escape") return oskClose();
    if (osk) renderOSK();
  }
  function renderOSK() {
    const { kb, root } = osk;
    root.textContent = "";
    const pv = el("div", "preview");
    const shown = osk.secret ? "•".repeat(osk.value.length) : osk.value;
    if (shown) pv.append(document.createTextNode(shown));
    pv.append(el("span", "caret"));
    if (!shown && osk.placeholder) pv.append(el("span", "hint", " " + osk.placeholder));
    root.append(pv);
    kb.rows.forEach((row, ri) => {
      const r = el("div", "krow");
      row.forEach((key, ci) => {
        const k = el("div", "key" + (key.wide > 1 ? " w" + key.wide : ""), kb.label(key));
        if (ri === kb.row && ci === kb.col) k.classList.add("on");
        if (key.op === "shift" && kb.shift) k.classList.add("lit");
        if (key.op === "symbols" && kb.mode === "symbols") k.classList.add("lit");
        r.append(k);
      });
      root.append(r);
    });
    root.append(el("div", "foot", "Select types · Back closes · Phone keyboard works too"));
  }
  async function oskEmit(op) {
    if (osk.local) {
      osk.value = osk.field ? (osk.field.__factionSetValue ? osk.field.__factionSetValue(op) : applyEdit(osk.field, op)) : osk.value;
    } else {
      const r = await send({ t: "osk:emit", frameId: osk.frameId, ...op });
      if (r && typeof r.value === "string") osk.value = r.value;
    }
  }
  async function oskKey(act) {
    if (!osk) return;
    if (["up", "down", "left", "right"].includes(act)) osk.kb.move(act);
    else if (act === "select") {
      const op = osk.kb.press();
      if (op.op === "submit") { await oskEmit(op); return oskClose(); }
      if (op.op !== "none") await oskEmit(op);
    } else if (act === "back") return oskClose();
    else if (act === "backspace") await oskEmit({ op: "backspace" });
    if (osk) renderOSK();
  }
  function oskClose(silent) {
    if (!osk) return;
    if (!osk.local) send({ t: "osk:emit", frameId: osk.frameId, op: "close" });
    osk.root.remove();
    const field = osk.local ? osk.field : null;
    osk = null;
    editTarget = null;
    if (!silent) send({ t: "osk:closed" });
    if (field && field.__factionOnClose) field.__factionOnClose();
  }

  // ------------------------------------------------------------------ modal layers (menu, prompt)
  function pushLayer(layer) {
    ensureUI();
    layer.prevFocus = state.current;
    layers.push(layer);
    ui.layer.appendChild(layer.root);
    const f = layer.initial || layer.focusables()[0];
    if (f) layerFocus(layer, f);
  }
  function popLayer(layer) {
    const i = layers.indexOf(layer);
    if (i < 0) return;
    layers.splice(i, 1);
    layer.root.remove();
    if (layer.prevFocus && layer.prevFocus.isConnected) focusEl(layer.prevFocus);
  }
  function layerFocus(layer, f) {
    layer.focused?.classList.remove("focus");
    layer.focused = f;
    f.classList.add("focus");
    f.focus({ preventScroll: true });
    f.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function layerKey(layer, act) {
    if (layer.onKey && layer.onKey(act)) return;
    if (act === "back") return layer.onBack ? layer.onBack() : popLayer(layer);
    if (act === "select") return layer.focused?.click();
    if (["up", "down", "left", "right"].includes(act)) {
      const items = layer.focusables().map((e) => ({ el: e, rect: e.getBoundingClientRect() }));
      const i = Spatial.pick(layer.focused ? layer.focused.getBoundingClientRect() : null, items, act);
      if (i >= 0) layerFocus(layer, items[i].el);
    }
  }
  const btn = (label, onClick, cls = "") => { const b = el("button", "b " + cls, label); b.tabIndex = -1; b.addEventListener("click", onClick); return b; };

  // ------------------------------------------------------------------ TV menu
  async function openMenu(focusUrl) {
    if (!TOP) return send({ t: "menu:open", focusUrl });
    if (layers.some((l) => l.kind === "menu")) return;
    const root = el("div");
    const scrim = el("div", "scrim");
    const panel = el("div", "panel glass");
    root.append(scrim, panel);
    const layer = { kind: "menu", root, focusables: () => [...panel.querySelectorAll("button, input")] };

    const url = el("input", "url");
    url.value = IS_EXT_PAGE || localStart ? "" : location.href;
    url.placeholder = "Search or type a web address";
    url.tabIndex = -1;
    url.addEventListener("click", () => {
      editTarget = null;
      url.__factionSetValue = (op) => {
        if (op.op === "insert") url.value += op.text;
        else if (op.op === "backspace") url.value = url.value.slice(0, -1);
        else if (op.op === "clear") url.value = "";
        else if (op.op === "submit") go(url.value);
        return url.value;
      };
      oskShow({ value: url.value, hint: "url", local: true, field: url, placeholder: url.placeholder });
    });
    const go = (text) => {
      text = text.trim();
      if (!text) return;
      popLayer(layer);
      const looksUrl = /^[a-z]+:\/\//i.test(text) || (/^[^\s]+\.[^\s]{2,}$/.test(text) && !text.includes(" "));
      if (looksUrl) send({ t: "nav:open", url: /^[a-z]+:\/\//i.test(text) ? text : "https://" + text });
      else send({ t: "nav:search", text });
    };

    const r1 = el("div", "row");
    r1.append(
      btn("‹ Back", () => { popLayer(layer); history.back(); }),
      btn("Forward ›", () => { popLayer(layer); history.forward(); }),
      btn("Reload", () => { popLayer(layer); location.reload(); }),
      url,
      btn("Go", () => go(url.value), "primary"),
    );
    const zoomLabel = btn("100%", async () => { await send({ t: "zoom:set", factor: 0 }); updZoom(); });
    const updZoom = async () => { const z = await send({ t: "zoom:get" }); if (typeof z === "number") zoomLabel.textContent = Math.round(z * 100) + "%"; };
    const zoomBy = async (d) => { const z = (await send({ t: "zoom:get" })) || 1; await send({ t: "zoom:set", factor: Math.max(0.5, Math.min(3, z + d)) }); updZoom(); };
    const r2 = el("div", "row");
    r2.append(
      btn(state.mode === "cursor" ? "Spatial mode" : "Cursor mode", () => { popLayer(layer); setMode(state.mode === "cursor" ? "nav" : "cursor"); }),
      btn("Zoom −", () => zoomBy(-0.1)), zoomLabel, btn("Zoom +", () => zoomBy(0.1)),
      btn("Toolbar", () => { popLayer(layer); send({ t: "window:fullscreen" }); }),
      btn("New tab", () => { popLayer(layer); send({ t: "tabs:new" }); }),
      btn("Close tab", () => send({ t: "tabs:close" })),
      btn("Exit browser", () => send({ t: "browser:exit" })),
    );
    if (/^https?:$/.test(location.protocol)) {
      r2.append(btn("Add to Apps", async () => {
        popLayer(layer);
        const result = await send({ t: "website:install" });
        toast(result?.ok ? "Added to Faction Apps" : (result?.error || result?.message || "Couldn’t add this site"));
      }));
    }
    updZoom();
    panel.append(r1, r2);

    layer.initial = focusUrl ? url : r1.firstChild;
    pushLayer(layer);
    if (focusUrl) url.click();

    const tabs = (await send({ t: "tabs:list" })) || [];
    if (Array.isArray(tabs) && tabs.length) {
      panel.append(el("div", "label", "Tabs"));
      const r3 = el("div", "row scroll");
      for (const t of tabs) {
        const b = btn("", () => { popLayer(layer); send({ t: "tabs:activate", id: t.id }); }, "tab" + (t.active ? " active" : ""));
        const own = (t.url || "").startsWith("chrome-extension://");
        b.append(el("span", "t", own ? "New tab" : t.title || "New tab"), el("span", "u", own ? "" : (t.url || "").replace(/^https?:\/\//, "")));
        r3.append(b);
      }
      panel.append(r3);
    }
    const dls = (await send({ t: "downloads:recent" })) || [];
    if (Array.isArray(dls) && dls.length) {
      panel.append(el("div", "label", "Recent downloads"));
      const r4 = el("div", "row scroll");
      for (const d of dls) {
        r4.append(btn(`${d.name} · ${d.category}`, () => {
          popLayer(layer);
          send(d.app ? { t: "pkg:inspect-install", path: d.path } : { t: "downloads:open", id: d.id });
        }, d.app ? "primary" : ""));
      }
      panel.append(r4);
    }
  }

  // ------------------------------------------------------------------ toasts and install prompt
  function toast(text, ms = 4000) {
    if (!TOP) return;
    ensureUI();
    const t = el("div", "toast glass", text);
    ui.toasts.append(t);
    requestAnimationFrame(() => t.classList.add("show"));
    setTimeout(() => { t.classList.remove("show"); setTimeout(() => t.remove(), 300); }, ms);
  }

  function promptInstall(p) {
    const root = el("div");
    const dlg = el("div", "dialog glass");
    root.append(el("div", "scrim"), dlg);
    const name = p.version ? `${p.name} ${p.version}` : p.name;
    dlg.append(el("h2", null, `Install ${name}?`),
      el("p", null, p.description || `This download is an app (${p.kind}). F4CTi0N can install it for you.`));
    const layer = { kind: "prompt", root, focusables: () => [...dlg.querySelectorAll("button")] };
    const done = (accept) => { popLayer(layer); send({ t: "prompt:result", id: p.id, accept }); };
    layer.onBack = () => done(false);
    const actions = el("div", "actions");
    const yes = btn("Install", () => done(true), "primary");
    actions.append(btn("Not now", () => done(false)), yes);
    dlg.append(actions);
    layer.initial = yes;
    pushLayer(layer);
  }

  // ------------------------------------------------------------------ cursor mode
  const cur = { x: innerWidth / 2, y: innerHeight / 2, held: new Map(), raf: 0, last: 0, hover: null };
  function setMode(m, own = false) {
    if (!TOP && m === "cursor") return send({ t: "mode:cursor" });
    if (m === "cursor" && !own) {
      // Prefer the system mouse mode (real pointer, touch surface = trackpad, OK clicks, Back
      // ends it). Fall back to the drawn cursor outside F4CTi0N or if the service is missing.
      send({ t: "mouse:on" }).then((r) => { if (!r || !r.ok) setMode("cursor", true); });
      return;
    }
    state.mode = m;
    ensureUI();
    ui.cursor.classList.toggle("on", m === "cursor");
    if (m === "cursor") {
      if (state.current?.isConnected) {
        const r = state.current.getBoundingClientRect();
        cur.x = r.left + r.width / 2; cur.y = r.top + r.height / 2;
      }
      drawCursor();
      toast("Cursor mode · Back returns to normal");
    } else {
      cur.held.clear();
      showRing();
    }
  }
  function drawCursor() { ui.cursor.style.left = cur.x + "px"; ui.cursor.style.top = cur.y + "px"; }
  function cursorHold(dir, down) {
    if (down && !cur.held.has(dir)) {
      cur.held.set(dir, performance.now());
      // A swipe from inputd may send press and release before the next frame.
      const step = 14 * (settings.cursorSpeed || 1);
      cursorMoveBy(dir === "right" ? step : dir === "left" ? -step : 0,
                   dir === "down" ? step : dir === "up" ? -step : 0);
    } else if (!down) cur.held.delete(dir);
    if (cur.held.size && !cur.raf) { cur.last = performance.now(); cur.raf = requestAnimationFrame(cursorTick); }
  }
  function cursorMoveBy(dx, dy) {
    const nx = cur.x + dx, ny = cur.y + dy;
    cur.x = Math.max(0, Math.min(innerWidth - 1, nx));
    cur.y = Math.max(0, Math.min(innerHeight - 1, ny));
    // Pushing past an edge scrolls whatever is under the cursor.
    const ox = nx - cur.x, oy = ny - cur.y;
    if (ox || oy) {
      const under = document.elementFromPoint(cur.x, cur.y);
      scrollContainer(under).scrollBy({ left: ox * 2, top: oy * 2, behavior: "instant" });
    }
    drawCursor();
    hoverAt();
  }
  function cursorTick(now) {
    const dt = Math.min(0.05, (now - cur.last) / 1000);
    cur.last = now;
    let dx = 0, dy = 0;
    for (const [dir, since] of cur.held) {
      const t = Math.min(1, (now - since) / 900);
      const v = (260 + 1300 * t * t) * (settings.cursorSpeed || 1) * dt;
      if (dir === "left") dx -= v; if (dir === "right") dx += v;
      if (dir === "up") dy -= v; if (dir === "down") dy += v;
    }
    cursorMoveBy(dx, dy);
    cur.raf = cur.held.size ? requestAnimationFrame(cursorTick) : 0;
  }
  let hoverT = 0;
  function hoverAt() {
    const now = performance.now();
    if (now - hoverT < 60) return;
    hoverT = now;
    const t = document.elementFromPoint(cur.x, cur.y);
    if (!t || t === host) return;
    const o = { bubbles: true, composed: true, clientX: cur.x, clientY: cur.y, view: window };
    if (t !== cur.hover) {
      cur.hover?.dispatchEvent(new MouseEvent("mouseout", { ...o, relatedTarget: t }));
      t.dispatchEvent(new MouseEvent("mouseover", { ...o, relatedTarget: cur.hover }));
      cur.hover = t;
    }
    t.dispatchEvent(new PointerEvent("pointermove", { ...o, pointerType: "mouse" }));
    t.dispatchEvent(new MouseEvent("mousemove", o));
  }
  function cursorClick() {
    ui.cursor.classList.add("press");
    setTimeout(() => ui.cursor.classList.remove("press"), 120);
    host.style.display = "none";
    let t = document.elementFromPoint(cur.x, cur.y);
    host.style.display = "";
    while (t && t.shadowRoot && t.shadowRoot.elementFromPoint) {
      const inner = t.shadowRoot.elementFromPoint(cur.x, cur.y);
      if (!inner || inner === t) break;
      t = inner;
    }
    if (!t) return;
    if (t.tagName === "IFRAME") { t.focus(); return; }
    const field = t.closest?.("input,textarea,[contenteditable=''],[contenteditable='true']");
    if (field && Keys.describe(field).kind === "text") return openOSKFor(field);
    pointerSeq(t, cur.x, cur.y);
    const f = t.closest?.(SEL);
    if (f) { try { f.focus({ preventScroll: true }); } catch (_) {} }
  }

  // ------------------------------------------------------------------ actions
  function doAction(act, phase = "down", repeat = false) {
    // 1. on-screen keyboard
    if (osk && TOP) { if (phase === "down") oskKey(act); return true; }
    if (oskRemote && !TOP) {
      if (phase === "down") send({ t: "osk:key", action: act });
      return true;
    }
    // 2. menu / prompt
    if (layers.length) { if (phase === "down") layerKey(layers[layers.length - 1], act); return true; }
    if (phase === "up") return act === "select" && state.mode === "nav" ? selectUp() : true;
    // 3. global
    if (act === "menu") { openMenu(false); return true; }
    if (act === "search") { openMenu(false); return true; }
    if (act === "toggle_cursor") { setMode(state.mode === "cursor" ? "nav" : "cursor"); return true; }
    // 4. cursor mode
    if (state.mode === "cursor") {
      if (["up", "down", "left", "right"].includes(act)) { cursorHold(act, true); return true; }
      if (act === "select") { if (!repeat) cursorClick(); return true; }
      if (act === "back") { setMode("nav"); return true; }
      if (act === "page_up" || act === "page_down") return false;
      return false;
    }
    // 5. spatial navigation
    state.pointerActive = false;
    if (["up", "down", "left", "right"].includes(act)) { navigate(act); return true; }
    if (act === "select") {
      if (!repeat && state.selectTimer === null) {
        state.selectTimer = setTimeout(() => {
          state.selectTimer = null;
          if (document.hasFocus() && state.mode === "nav" && !layers.length && !osk && !oskRemote)
            setMode("cursor");
        }, LONG_PRESS_MS);
      }
      return true;
    }
    if (act === "back") return backAction();
    return false;
  }
  function selectUp() {
    if (state.selectTimer === null) return false;
    clearTimeout(state.selectTimer);
    state.selectTimer = null;
    if (layers.length || osk || oskRemote) return true;
    const t = state.current && state.current.isConnected ? state.current : deepActive();
    if (t && t !== document.body) activate(t);
    else navigate("down");
    return true;
  }
  function backAction() {
    const a = deepActive();
    if (state.editing) {
      state.editing = false;
      a?.blur?.();
      state.current = a;
      showRing();
      return true;
    }
    return false; // let the page see Escape first; see onKeyUpBubble
  }
  function pageBack() {
    if (document.fullscreenElement) return;
    const modal = [...document.querySelectorAll("dialog[open], [aria-modal=true], [role=dialog], [role=alertdialog]")]
      .some((d) => d.checkVisibility?.() !== false && d.getBoundingClientRect().width > 0);
    if (modal) return;
    if (!TOP) return send({ t: "frame:exit", dir: "down" });
    // Back is the page's Back; only on the first page does it leave (closes this tab, or the
    // browser when it's the last one).
    goBack();
    return true;
  }
  // The background decides: a page another page opened closes and returns to it; otherwise the
  // page's own history, and on the first page leave (closes this tab, or the browser if it's the last).
  function goBack() {
    const canGoBack = history.length > 1;
    send({ t: "nav:back", canGoBack }).then((r) => {
      if (r === "history" || (r == null && canGoBack)) history.back();
      else if (r == null) send({ t: "browser:back-out" });
    });
  }

  // ------------------------------------------------------------------ keyboard wiring
  function onKeyDown(e) {
    if (!e.isTrusted || tvApp()) return;
    // Home belongs to F4CTi0N (the shell takes over); don't let Chromium also jump to its home page.
    if (e.key === "BrowserHome") { e.preventDefault(); e.stopImmediatePropagation(); return; }
    const act = Keys.action(e);
    if (act && tvVideo && !osk && !layers.length && state.mode !== "cursor") {
      if (tvKey(act)) { e.preventDefault(); e.stopImmediatePropagation(); }
      return;
    }
    const active = deepActive();
    const info = Keys.describe(active);
    if (!act) {
      if (info.kind === "text" && Keys.isTyping(e)) state.editing = true; // physical/phone keyboard typing
      if (osk && TOP && e.key === "Backspace") { e.preventDefault(); oskKey("backspace"); }
      return;
    }
    // Cursor mode also owns movement over inputs and native widgets.
    // While the OSK or a layer is up we own every mapped key.
    const owned = (osk && TOP) || (oskRemote && !TOP) || layers.length;
    const route = owned || state.mode === "cursor" ? "overlay" : Keys.route(act, info, { editing: state.editing, passthrough: passthrough(), fullscreenMedia: fullscreenMedia() });
    if (route !== "overlay") return;
    if (act === "back" && !owned && state.mode === "nav" && !state.editing) return; // page first
    if (doAction(act, "down", e.repeat)) { e.preventDefault(); e.stopImmediatePropagation(); }
  }
  function onKeyUp(e) {
    if (!e.isTrusted || tvApp()) return;
    const act = Keys.action(e);
    if (!act) return;
    if (state.mode === "cursor" && ["up", "down", "left", "right"].includes(act)) { cursorHold(act, false); e.preventDefault(); return; }
    if (act === "select" && state.mode === "nav" && !layers.length && !osk && !oskRemote) {
      if (selectUp()) { e.preventDefault(); e.stopImmediatePropagation(); }
    }
  }
  // Escape the page did not handle → our Back.
  function onKeyDownBubble(e) {
    if (!e.isTrusted || tvApp() || Keys.action(e) !== "back" || e.defaultPrevented) return;
    if (osk || oskRemote || layers.length || state.mode === "cursor" || passthrough()) return;
    if (fullscreenMedia()) return;
    if (pageBack()) e.preventDefault();
  }
  window.addEventListener("keydown", onKeyDown, true);
  window.addEventListener("keyup", onKeyUp, true);
  window.addEventListener("blur", () => {
    clearTimeout(state.selectTimer);
    state.selectTimer = null;
    cur.held.clear();
  });
  window.addEventListener("keydown", onKeyDownBubble, false);

  // Real mouse/pointer (inputd pointer profile, touchpad): hide the ring until the next d-pad press.
  window.addEventListener("mousemove", (e) => { if (e.isTrusted && (e.movementX || e.movementY)) { state.pointerActive = true; } }, true);
  document.addEventListener("focusin", (e) => {
    const t = e.composedPath()[0];
    if (t instanceof Element && t !== host && !host?.contains(t)) { state.current = t; if (!state.pointerActive) showRing(); }
  }, true);
  document.addEventListener("focusout", () => { state.editing = false; }, true);

  // ------------------------------------------------------------------ gamepad fallback (no F4CTi0N inputd)
  let gpRAF = 0;
  const gp = { prev: [], axisDir: null, axisAt: 0, axisRepeat: 0 };
  function startGamepad() {
    if (!TOP || !settings.gamepadActive || gpRAF) return;
    const BTN = { 0: "select", 1: "back", 2: "backspace", 3: "toggle_cursor", 9: "menu", 8: "search", 12: "up", 13: "down", 14: "left", 15: "right" };
    const poll = (now) => {
      gpRAF = requestAnimationFrame(poll);
      if (!document.hasFocus()) return;
      const pad = [...navigator.getGamepads()].find((p) => p && p.connected);
      if (!pad) return;
      pad.buttons.forEach((b, i) => {
        const was = gp.prev[i] || false, is = b.pressed;
        const act = BTN[i];
        if (act && is !== was) {
          if (act === "backspace") { if (is && osk) oskKey("backspace"); }
          else if (state.mode === "cursor" && ["up", "down", "left", "right"].includes(act) && !osk && !layers.length) cursorHold(act, is);
          else if (is) doAction(act, "down", false);
          else if (act === "select") doAction("select", "up");
        }
        gp.prev[i] = is;
      });
      const [lx, ly, rx, ry] = [pad.axes[0] || 0, pad.axes[1] || 0, pad.axes[2] || 0, pad.axes[3] || 0];
      if (state.mode === "cursor" && !osk && !layers.length) {
        const dz = (v) => (Math.abs(v) < 0.15 ? 0 : v * Math.abs(v));
        cursorMoveBy(dz(lx) * 22 * (settings.cursorSpeed || 1), dz(ly) * 22 * (settings.cursorSpeed || 1));
      } else {
        const dir = Math.abs(lx) > Math.abs(ly) ? (lx > 0.6 ? "right" : lx < -0.6 ? "left" : null) : (ly > 0.6 ? "down" : ly < -0.6 ? "up" : null);
        if (dir && (dir !== gp.axisDir || now - gp.axisAt > (gp.axisRepeat ? 110 : 380))) {
          gp.axisRepeat = dir === gp.axisDir; gp.axisDir = dir; gp.axisAt = now;
          doAction(dir, "down", false);
        } else if (!dir) { gp.axisDir = null; gp.axisRepeat = 0; }
      }
      if (Math.abs(ry) > 0.2 || Math.abs(rx) > 0.2) {
        const target = state.mode === "cursor" ? document.elementFromPoint(cur.x, cur.y) : state.current;
        scrollContainer(target).scrollBy({ left: rx * 24, top: ry * 24, behavior: "instant" });
      }
    };
    gpRAF = requestAnimationFrame(poll);
  }

  // Draw the ring as soon as the page settles, so the person sees where they are.
  if (TOP) addEventListener("load", () => { if (!state.current && !passthrough()) { const a = deepActive(); if (a && a !== document.body) { state.current = a; showRing(); } } }, { once: true });
})();
