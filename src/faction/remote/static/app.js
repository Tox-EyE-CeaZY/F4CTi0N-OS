// F4CTi0N phone remote. Protocol: docs/REMOTE-API.md
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const KEY_STORE = "faction.remote.key";
  const params = new URLSearchParams(location.search);
  let token = params.get("t");
  if (token) history.replaceState(null, "", location.pathname + location.hash);
  let ws = null, retry = 0, paired = false;

  const buzz = (ms = 8) => navigator.vibrate && navigator.vibrate(ms);
  const send = (m) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); };
  const action = (a) => { buzz(); send({ t: "action", a }); };

  function deviceName() {
    const ua = navigator.userAgent;
    if (/iPhone/.test(ua)) return "iPhone";
    if (/iPad/.test(ua)) return "iPad";
    if (/Android/.test(ua)) return "Android phone";
    return "Phone";
  }

  function overlay(title, text) {
    $("ovTitle").textContent = title || ""; $("ovText").textContent = text || "";
    $("overlay").hidden = !title;
  }

  // ---------------------------------------------------------------- connection
  function connect() {
    if (ws && ws.readyState <= 1) return;
    const key = localStorage.getItem(KEY_STORE);
    const q = key ? "key=" + encodeURIComponent(key)
      : token ? "token=" + encodeURIComponent(token) + "&name=" + encodeURIComponent(deviceName())
      : null;
    if (!q) { overlay("Not paired", "Open Settings → Phone Remote on the TV and scan the QR code."); return; }
    ws = new WebSocket(`wss://${location.host}/ws?${q}`);
    ws.onopen = () => { retry = 0; };
    ws.onmessage = (e) => { let m; try { m = JSON.parse(e.data); } catch { return; } onMessage(m, !!key); };
    ws.onclose = (e) => {
      $("dot").classList.remove("on");
      $("browserActions").hidden = true;
      if (e.code === 4401) return;            // handled in onMessage
      $("tvname").textContent = "Reconnecting…";
      setTimeout(connect, Math.min(8000, 500 * 2 ** retry++));
    };
  }

  function onMessage(m, usedKey) {
    switch (m.t) {
      case "paired": localStorage.setItem(KEY_STORE, m.key); token = null; break;
      case "hello":
        paired = true; overlay(null);
        $("tvname").textContent = m.tv; $("dot").classList.add("on"); break;
      case "browser": $("browserActions").hidden = !m.active; break;
      case "osk": onOsk(m); break;
      case "profiles": onProfiles(m); break;
      case "switch_profile":
        $("profStatus").textContent = m.ok ? "Switching… enter the PIN here if the TV asks." : "Couldn't switch profile.";
        if (m.ok) setTimeout(() => { $("profSheet").hidden = true; }, 1500);
        break;
      case "install": $("instStatus").textContent = m.ok ? (m.message || "Sent to TV") : ("Can't install: " + m.error); break;
      case "error":
        if (m.error === "unpaired") {
          if (usedKey) { localStorage.removeItem(KEY_STORE); if (token) { setTimeout(connect, 0); return; } }
          overlay("Pairing expired", m.message || "Scan the QR code on the TV again.");
        }
        break;
    }
  }

  // ---------------------------------------------------------------- d-pad & keys (hold to repeat)
  document.querySelectorAll("[data-a]").forEach((b) => {
    let t1 = null, t2 = null;
    const stop = () => { clearTimeout(t1); clearInterval(t2); b.classList.remove("flash"); };
    b.addEventListener("pointerdown", (e) => {
      e.preventDefault(); b.classList.add("flash"); action(b.dataset.a);
      if (["up", "down", "left", "right", "vol_up", "vol_down"].includes(b.dataset.a))
        t1 = setTimeout(() => { t2 = setInterval(() => action(b.dataset.a), 110); }, 400);
    });
    ["pointerup", "pointerleave", "pointercancel"].forEach((ev) => b.addEventListener(ev, stop));
  });

  // ---------------------------------------------------------------- keyboard (synced with TV OSK)
  const kb = $("kbInput");
  let prev = "", manualKb = false;
  function showKb(show) { $("kbPanel").hidden = !show; if (show) setTimeout(() => kb.focus(), 0); }
  $("kbBtn").addEventListener("click", () => { manualKb = $("kbPanel").hidden; showKb(manualKb); });
  $("oskTap").addEventListener("click", () => showKb(true));
  $("browserAddress").addEventListener("click", () => {
    send({ t: "key", k: "BrowserAddress" });
    kb.value = ""; prev = "";
    manualKb = true;
    showKb(true);
  });

  const MODES = {   // TV field kind -> phone keyboard
    text: ["text", "text"], search: ["search", "search"], url: ["url", "url"], email: ["email", "email"],
    number: ["text", "numeric"], password: ["password", "text"], pin: ["password", "numeric"],
  };
  function onOsk(m) {
    const [type, im] = MODES[m.mode] || MODES.text;
    kb.type = type; kb.inputMode = im;
    $("oskBanner").hidden = !m.open;
    if (m.open) {
      $("oskHint").textContent = m.hint ? `TV: ${m.hint}` : "The TV wants text";
      kb.placeholder = m.hint || "Type here, it appears on the TV";
      if (document.activeElement !== kb) { kb.value = m.value || ""; prev = kb.value; }
      showKb(true); buzz(20);           // some browsers only open the keyboard after a tap
    } else {
      if (kb.type === "password") { kb.value = ""; prev = ""; kb.type = "text"; }
      if (!manualKb) { kb.blur(); showKb(false); }
    }
  }

  // Diff old vs new value -> backspaces + inserted text. Works with autocorrect and IME composition.
  kb.addEventListener("input", (e) => {
    if (e.isComposing) return;
    flushDiff();
  });
  kb.addEventListener("compositionend", flushDiff);
  function flushDiff() {
    const cur = kb.value;
    let p = 0;
    while (p < prev.length && p < cur.length && prev[p] === cur[p]) p++;
    const del = [...prev.slice(p)].length;
    for (let i = 0; i < del; i++) send({ t: "key", k: "BackSpace" });
    const add = cur.slice(p);
    if (add) send({ t: "text", s: add });
    prev = cur;
  }
  kb.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); send({ t: "key", k: "Enter" }); buzz(); }
    else if (e.key === "Backspace" && kb.value === "") send({ t: "key", k: "BackSpace" });
  });
  document.querySelectorAll("[data-key]").forEach((b) =>
    b.addEventListener("click", () => {
      buzz(); send({ t: "key", k: b.dataset.key });
      if (b.dataset.key === "BackSpace") { kb.value = kb.value.slice(0, -1); prev = kb.value; }
      if (b.dataset.key === "Enter") { kb.value = ""; prev = ""; }
    }));

  // ---------------------------------------------------------------- profiles
  function avatar(p, el) {
    el.textContent = (p.name || p.user || "?").trim().charAt(0).toUpperCase();
    if (/^#[0-9a-fA-F]{3,8}$/.test(p.accent || "")) el.style.background = p.accent;
  }
  function onProfiles(m) {
    const list = m.profiles || [], cur = list.find((p) => p.user === m.active);
    $("profBtn").hidden = list.length === 0;
    if (cur) avatar(cur, $("profBtn"));
    const box = $("profList"); box.replaceChildren();
    list.forEach((p) => {
      const b = document.createElement("button"), a = document.createElement("span"), n = document.createElement("small");
      a.className = "avatar"; avatar(p, a);
      n.textContent = (p.name || p.user) + (p.has_pin ? " 🔒" : "");
      if (p.user === m.active) b.className = "active";
      b.append(a, n);
      b.addEventListener("click", () => {
        if (p.user === m.active) { $("profSheet").hidden = true; return; }
        buzz(); $("profStatus").textContent = "Asking the TV…"; send({ t: "switch_profile", user: p.user });
      });
      box.append(b);
    });
  }
  $("profBtn").addEventListener("click", () => { $("profStatus").textContent = ""; $("profSheet").hidden = false; });
  $("profClose").addEventListener("click", () => { $("profSheet").hidden = true; });

  // ---------------------------------------------------------------- touchpad
  const pad = $("pad"), pts = new Map();
  let acc = { dx: 0, dy: 0, sy: 0, sx: 0 }, raf = 0, downAt = 0, moved = 0, holdTimer = null;
  function flushPad() {
    raf = 0;
    const dx = Math.round(acc.dx), dy = Math.round(acc.dy);
    if (dx || dy) { send({ t: "pointer", dx, dy }); acc.dx -= dx; acc.dy -= dy; }
    const sy = Math.trunc(acc.sy / 24), sx = Math.trunc(acc.sx / 24);
    if (sy || sx) { send({ t: "scroll", dx: sx, dy: sy }); acc.sy -= sy * 24; acc.sx -= sx * 24; }
  }
  const queue = () => { if (!raf) raf = requestAnimationFrame(flushPad); };
  pad.addEventListener("pointerdown", (e) => {
    pad.setPointerCapture(e.pointerId);
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 1) {
      downAt = performance.now(); moved = 0;
      holdTimer = setTimeout(() => { if (moved < 8) { send({ t: "click", b: "right" }); buzz(25); downAt = 0; } }, 550);
    } else clearTimeout(holdTimer);
  });
  pad.addEventListener("pointermove", (e) => {
    const p = pts.get(e.pointerId); if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    moved += Math.abs(dx) + Math.abs(dy);
    if (pts.size >= 2) { acc.sx += dx / pts.size; acc.sy += dy / pts.size; }
    else {
      const speed = Math.hypot(dx, dy), gain = 1.4 + Math.min(speed / 12, 2.2); // pointer acceleration
      acc.dx += dx * gain; acc.dy += dy * gain;
    }
    if (moved > 8) clearTimeout(holdTimer);
    queue();
  });
  const up = (e) => {
    if (!pts.delete(e.pointerId)) return;
    clearTimeout(holdTimer);
    if (pts.size === 0 && downAt && moved < 8 && performance.now() - downAt < 250) { send({ t: "click", b: "left" }); buzz(); }
    if (pts.size === 0) downAt = 0;
  };
  ["pointerup", "pointercancel"].forEach((ev) => pad.addEventListener(ev, up));

  // ---------------------------------------------------------------- install
  function requestInstall(url) {
    if (!url) return;
    $("instStatus").textContent = "Sending…";
    send({ t: "install", url });
  }
  $("instBtn").addEventListener("click", () => requestInstall($("instUrl").value.trim()));
  if ("BarcodeDetector" in window) {
    $("scanBtn").hidden = false;
    $("scanBtn").addEventListener("click", scan);
  }
  async function scan() {
    const video = $("scanVideo");
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    } catch { $("instStatus").textContent = "Camera not available. Paste the link instead."; return; }
    video.srcObject = stream; video.hidden = false; await video.play();
    const det = new BarcodeDetector({ formats: ["qr_code"] });
    const stopAll = () => { stream.getTracks().forEach((t) => t.stop()); video.hidden = true; };
    const t0 = Date.now();
    while (Date.now() - t0 < 30000) {
      try {
        const codes = await det.detect(video);
        if (codes.length) {
          stopAll(); buzz(30);
          let v = codes[0].rawValue;
          try { const u = new URL(v); if (u.pathname === "/install" && u.searchParams.get("url")) v = u.searchParams.get("url"); } catch {}
          $("instUrl").value = v; requestInstall(v); return;
        }
      } catch {}
      await new Promise((r) => setTimeout(r, 200));
    }
    stopAll(); $("instStatus").textContent = "No QR code found.";
  }
  // Links like https://<tv>:7380/install?url=owner/repo land here as #install=...
  if (location.hash.startsWith("#install=")) {
    const u = decodeURIComponent(location.hash.slice(9));
    history.replaceState(null, "", location.pathname);
    $("instUrl").value = u; selectTab("install");
    const wait = setInterval(() => { if (paired) { clearInterval(wait); requestInstall(u); } }, 200);
    setTimeout(() => clearInterval(wait), 15000);
  }

  // ---------------------------------------------------------------- tabs
  function selectTab(name) {
    document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + name));
    document.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  }
  document.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => selectTab(b.dataset.tab)));

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && (!ws || ws.readyState > 1)) { retry = 0; connect(); }
  });
  connect();
})();
