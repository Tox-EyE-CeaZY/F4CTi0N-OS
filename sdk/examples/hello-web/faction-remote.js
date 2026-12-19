/*
 * faction-remote.js: remote/controller support for F4CTi0N web apps. No dependencies.
 *
 * Every remote, controller and phone already arrives as normal keys (arrows, Enter, Esc,
 * media keys), so most apps need nothing. This helper adds:
 *   LumenRemote.onAction(cb)       normalized actions: up down left right select back menu
 *                                   play_pause next prev vol_up vol_down mute search home
 *   LumenRemote.spatialNav(opts)   d-pad focus movement over [data-focusable] elements
 *   LumenRemote.connect(opts)      optional WebSocket to the local remote API for extra
 *                                   events (touchpad swipes) and to send actions/text
 * Docs: docs/REMOTE-API.md
 */
(function (global) {
  "use strict";

  var KEY_TO_ACTION = {
    ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
    Enter: "select", " ": "select", Escape: "back", BrowserBack: "back", GoBack: "back",
    Backspace: null, ContextMenu: "menu", Compose: "menu", MediaPlayPause: "play_pause",
    MediaPlay: "play_pause", MediaPause: "play_pause", MediaTrackNext: "next",
    MediaTrackPrevious: "prev", AudioVolumeUp: "vol_up", AudioVolumeDown: "vol_down",
    AudioVolumeMute: "mute", BrowserSearch: "search", BrowserHome: "home"
  };
  var API_URL = "ws://127.0.0.1:7381/api";

  function isTyping(el) {
    if (!el) return false;
    var t = (el.tagName || "").toLowerCase();
    return t === "input" || t === "textarea" || el.isContentEditable;
  }

  var listeners = [];
  function emit(action, ev) {
    for (var i = 0; i < listeners.length; i++) {
      try { if (listeners[i](action, ev) === true && ev && ev.preventDefault) ev.preventDefault(); }
      catch (e) { console.error(e); }
    }
  }

  document.addEventListener("keydown", function (ev) {
    var a = KEY_TO_ACTION[ev.key];
    if (!a) return;
    // while typing, arrows/space/backspace belong to the text field
    if (isTyping(document.activeElement) && (a === "left" || a === "right" || ev.key === " ")) return;
    emit(a, ev);
  }, true);

  /** Register cb(action, event). Return true from cb to preventDefault. Returns an unsubscribe fn. */
  function onAction(cb) {
    listeners.push(cb);
    return function () { listeners = listeners.filter(function (l) { return l !== cb; }); };
  }

  /* ---------- spatial navigation ---------- */
  function spatialNav(opts) {
    opts = opts || {};
    var selector = opts.selector || "[data-focusable], .focusable";
    var cls = opts.focusClass || "faction-focus";
    var current = null;

    function items() {
      return Array.prototype.filter.call(document.querySelectorAll(selector), function (el) {
        var r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && !el.disabled;
      });
    }
    function center(r) { return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }
    function focus(el) {
      if (!el) return;
      if (current) current.classList.remove(cls);
      current = el;
      el.classList.add(cls);
      if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
      el.focus({ preventScroll: true });
      el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: opts.smooth === false ? "auto" : "smooth" });
      if (opts.onFocus) opts.onFocus(el);
    }
    function move(dir) {
      var list = items();
      if (!current || list.indexOf(current) < 0) { focus(list[0]); return true; }
      var a = center(current.getBoundingClientRect()), best = null, bestScore = Infinity;
      list.forEach(function (el) {
        if (el === current) return;
        var b = center(el.getBoundingClientRect());
        var dx = b.x - a.x, dy = b.y - a.y;
        var main = dir === "left" ? -dx : dir === "right" ? dx : dir === "up" ? -dy : dy;
        var cross = dir === "left" || dir === "right" ? Math.abs(dy) : Math.abs(dx);
        if (main <= 1) return;
        var score = main + cross * 2;          // prefer straight lines
        if (score < bestScore) { bestScore = score; best = el; }
      });
      if (best) focus(best);
      return !!best;
    }
    onAction(function (a) {
      if (a === "up" || a === "down" || a === "left" || a === "right") {
        if (isTyping(document.activeElement) && (a === "left" || a === "right")) return false;
        move(a);
        return true;
      }
      if (a === "select" && current && !isTyping(current)) { current.click(); return true; }
      return false;
    });
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", function () { focus(items()[0]); });
    } else { focus(items()[0]); }
    return { move: move, focus: focus, current: function () { return current; }, items: items };
  }

  /* ---------- WebSocket remote API (optional) ---------- */
  function connect(opts) {
    opts = opts || {};
    var ws, closed = false, retry = 1000;
    var api = {
      send: function (msg) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg)); },
      action: function (a) { api.send({ t: "action", a: a }); },
      text: function (s) { api.send({ t: "text", s: s }); },
      close: function () { closed = true; if (ws) ws.close(); }
    };
    function open() {
      try { ws = new WebSocket(opts.url || API_URL); } catch (e) { return; }
      ws.onopen = function () { retry = 1000; if (opts.subscribe) api.send({ t: "subscribe" }); if (opts.onOpen) opts.onOpen(); };
      ws.onmessage = function (m) {
        var msg; try { msg = JSON.parse(m.data); } catch (e) { return; }
        if (opts.onMessage) opts.onMessage(msg);
        // swipes and touch-only gestures are not keys: forward them as actions
        if (msg.t === "action" && /^swipe_/.test(msg.a || "")) emit(msg.a, null);
      };
      ws.onclose = function () { if (!closed) setTimeout(open, retry = Math.min(retry * 2, 15000)); };
    }
    open();
    return api;
  }

  global.LumenRemote = { onAction: onAction, spatialNav: spatialNav, connect: connect, KEY_TO_ACTION: KEY_TO_ACTION };
})(window);
