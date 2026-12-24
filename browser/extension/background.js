/* F4CTi0N OS overlay — service worker.
 * - Sorts downloads into Videos/Music/Images/Files/Apps.
 * - Detects installable downloads and asks the person (in-page prompt) to install,
 *   via the native host org.faction.browser -> D-Bus org.faction.Packages.
 * - Tab/window commands for the TV menu, OSK relay between frames,
 *   and OSK state to faction-remote so phones pop their keyboard. */
"use strict";
importScripts("lib/categorize.js");
const C = self.LumenCategorize;

const HOST = "org.faction.browser";
const REMOTE_WS = "ws://127.0.0.1:7381/api";

// ---------- native host ----------
let factionPresent = null; // cached ping result
let hostInfo = {};

function native(msg) {
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendNativeMessage(HOST, msg, (resp) => {
        if (chrome.runtime.lastError || !resp) resolve({ ok: false, error: chrome.runtime.lastError?.message || "no response" });
        else resolve(resp);
      });
    } catch (e) {
      resolve({ ok: false, error: String(e) });
    }
  });
}

async function ping() {
  if (factionPresent !== null) return factionPresent;
  const r = await native({ t: "ping" });
  factionPresent = !!(r.ok && r.faction);
  hostInfo = r.ok ? r : {};
  return factionPresent;
}

// ---------- downloads: sort ----------
chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  chrome.storage.local.get({ autoSort: true }, (s) => {
    if (!s.autoSort) return suggest();
    suggest({ filename: C.suggestPath(item.filename, item.mime), conflictAction: "uniquify" });
  });
  return true; // async suggest
});

// ---------- downloads: install prompt ----------
const pendingPrompts = new Map(); // promptId -> {path, tabId}

chrome.downloads.onChanged.addListener(async (delta) => {
  if (!delta.state || delta.state.current !== "complete") return;
  const [item] = await chrome.downloads.search({ id: delta.id });
  if (!item || !C.maybeInstallable(item.filename)) return;
  const folder = C.category(item.filename, item.mime);
  const info = await native({ t: "inspect", path: item.filename });
  if (!info.ok) {
    if (folder === "Apps") toastActive(`Saved to Downloads/Apps. Install it from Apps when F4CTi0N is running.`);
    return;
  }
  if (!info.installable) {
    if (folder === "Apps") toastActive(`Can't install ${C.basename(item.filename)}: ${info.reason || "not supported"}`);
    return;
  }
  await promptInstall(item.filename, info.manifest || {});
});

async function promptInstall(path, manifest) {
  const id = crypto.randomUUID();
  const tab = await activeTab();
  pendingPrompts.set(id, { path, tabId: tab?.id });
  const payload = { t: "prompt:install", id, path, name: manifest.name || C.basename(path),
                    version: manifest.version || "", description: manifest.description || "",
                    kind: manifest.type || C.extOf(path) };
  let shown = false;
  if (tab && tab.id !== undefined) {
    try {
      const r = await sendToTab(tab.id, payload);
      shown = !!(r && r.shown);
    } catch (_) { /* chrome:// page, no content script */ }
  }
  if (!shown) {
    // Fall back to the shell's own dialog (org.faction.Shell.Prompt).
    pendingPrompts.delete(id);
    const r = await native({ t: "prompt", path, manifest });
    if (r.ok && r.accepted) install(path, tab?.id);
  }
}

function install(path, tabId) {
  const port = chrome.runtime.connectNative(HOST);
  const notify = (text) => (tabId !== undefined ? toast(tabId, text) : toastActive(text));
  port.onMessage.addListener((m) => {
    if (m.t === "progress" && m.message) notify(`${m.message} ${m.percent ?? ""}%`.trim());
    if (m.t === "done") {
      notify(m.ok ? `Installed. Find it in Apps.` : `Install failed: ${m.message || "unknown error"}`);
      port.disconnect();
    }
  });
  port.onDisconnect.addListener(() => void chrome.runtime.lastError);
  port.postMessage({ t: "install", path });
  notify("Installing…");
}

// ---------- helpers ----------
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return tab;
}

/** Message a tab's top frame (or a given frame). Our new-tab page is an extension page,
 *  which content-script messaging can't reach, so it gets a runtime broadcast instead. */
async function sendToTab(tabId, msg, frameId = 0) {
  try {
    const tab = await chrome.tabs.get(tabId);
    if (tab.url && tab.url.startsWith(chrome.runtime.getURL(""))) {
      return await chrome.runtime.sendMessage({ ...msg, _tab: tabId });
    }
  } catch (_) { /* fall through */ }
  return chrome.tabs.sendMessage(tabId, msg, { frameId });
}

function toast(tabId, text) {
  sendToTab(tabId, { t: "toast", text }).catch(() => {});
}

async function toastActive(text) {
  const tab = await activeTab();
  if (tab) toast(tab.id, text);
}

// ---------- faction-remote: phone keyboard ----------
// While our OSK is open, faction-remote routes phone typing to this socket
// ({"t":"text"} / {"t":"key"}) instead of uinput; we put it into the field.
let ws = null;
let wsQueue = [];
let oskTabId = null;
function remoteSend(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) return ws.send(JSON.stringify(obj));
  wsQueue.push(obj);
  if (ws && ws.readyState === WebSocket.CONNECTING) return;
  try {
    ws = new WebSocket(REMOTE_WS);
    ws.onopen = () => { wsQueue.forEach((o) => ws.send(JSON.stringify(o))); wsQueue = []; };
    ws.onmessage = (ev) => {
      let m;
      try { m = JSON.parse(ev.data); } catch (_) { return; }
      if (oskTabId === null || (m.t !== "text" && m.t !== "key")) return;
      sendToTab(oskTabId, { t: "osk:phone", text: m.s, key: m.k }).catch(() => {});
    };
    ws.onerror = () => { wsQueue = []; };
    ws.onclose = () => { ws = null; };
  } catch (_) { wsQueue = []; }
}
function oskAnnounce(tabId, open, msg = {}) {
  oskTabId = open ? tabId : null;
  remoteSend(open ? { t: "osk", open: true, value: msg.value || "", hint: msg.hint || "", mode: msg.mode || "text" }
                  : { t: "osk", open: false });
  // Keep the socket while the OSK is up (also keeps this worker alive); drop it after.
  if (!open) setTimeout(() => { if (oskTabId === null && ws) ws.close(); }, 1000);
}

// ---------- messages from content scripts / new tab ----------
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  const tabId = sender.tab?.id;
  const handlers = {
    "tabs:list": async () => {
      const tabs = await chrome.tabs.query({ currentWindow: true });
      return tabs.map((t) => ({ id: t.id, title: t.title, url: t.url, active: t.active, favIconUrl: t.favIconUrl }));
    },
    "tabs:activate": async () => { await chrome.tabs.update(msg.id, { active: true }); return true; },
    "tabs:close": async () => { await chrome.tabs.remove(msg.id ?? tabId); return true; },
    "tabs:new": async () => { await chrome.tabs.create({ url: msg.url || undefined }); return true; },
    "nav:open": async () => { await chrome.tabs.update(tabId, { url: msg.url }); return true; },
    "zoom:get": async () => chrome.tabs.getZoom(tabId),
    "zoom:set": async () => { await chrome.tabs.setZoom(tabId, msg.factor); return true; },
    "window:fullscreen": async () => {
      const w = await chrome.windows.getCurrent();
      const state = w.state === "fullscreen" ? "maximized" : "fullscreen";
      await chrome.windows.update(w.id, { state });
      return state;
    },
    "browser:exit": async () => {
      for (const w of await chrome.windows.getAll()) await chrome.windows.remove(w.id);
      return true;
    },
    // Back on a tab's first page: close that tab, or the whole browser if it's the last one.
    "browser:back-out": async () => {
      const tabs = await chrome.tabs.query({});
      if (tabs.length > 1 && tabId != null) await chrome.tabs.remove(tabId);
      else for (const w of await chrome.windows.getAll()) await chrome.windows.remove(w.id);
      return true;
    },
    "website:install": async () => {
      // Use the browser's tab metadata, never a URL supplied by the page.
      if (sender.frameId !== 0 || tabId == null) return { ok: false };
      const tab = await chrome.tabs.get(tabId);
      if (!/^https?:\/\//i.test(tab.url || "")) return { ok: false };
      return native({ t: "install-website", url: tab.url, title: tab.title || "" });
    },
    "downloads:recent": async () => {
      const items = await chrome.downloads.search({ orderBy: ["-startTime"], limit: 8, state: "complete" });
      return items.map((d) => ({ id: d.id, path: d.filename, name: C.basename(d.filename),
                                 category: C.category(d.filename, d.mime), app: C.maybeInstallable(d.filename) }));
    },
    "downloads:open": async () => { chrome.downloads.open(msg.id); return true; },
    "pkg:inspect-install": async () => {
      const info = await native({ t: "inspect", path: msg.path });
      if (info.ok && info.installable) await promptInstall(msg.path, info.manifest || {});
      else toast(tabId, `Not an installable app${info.reason ? ": " + info.reason : ""}`);
      return true;
    },
    "prompt:result": async () => {
      const p = pendingPrompts.get(msg.id);
      pendingPrompts.delete(msg.id);
      if (p && msg.accept) install(p.path, tabId);
      return true;
    },
    // OSK relay: a sub-frame owns the field, the top frame draws the keyboard.
    "osk:open": async () => {
      await sendToTab(tabId, { ...msg, t: "osk:show", frameId: sender.frameId });
      return true;
    },
    "osk:key": async () => {
      await sendToTab(tabId, { t: "osk:key", action: msg.action });
      return true;
    },
    "osk:emit": async () => {
      return chrome.tabs.sendMessage(tabId, msg, { frameId: msg.frameId });
    },
    // Sub-frame asks the top frame to do something only it can draw.
    "frame:exit": async () => { await sendToTab(tabId, msg); return true; },
    "menu:open": async () => { await sendToTab(tabId, msg); return true; },
    "mode:cursor": async () => { await sendToTab(tabId, msg); return true; },
    // Cursor mode = the system mouse mode when F4CTi0N is there: a real pointer, and the Siri
    // Remote's touch surface works as a trackpad instead of stepping a drawn cursor.
    "mouse:on": async () => native({ t: "mouse", on: true }),
    "nav:search": async () => { await chrome.search.query({ text: msg.text, tabId }); return true; },
    "osk:closed": async () => { oskAnnounce(tabId, false); return true; },
    "osk:announce": async () => { oskAnnounce(tabId, !!msg.open, msg); return true; },
    "settings:get": async () => {
      const s = await chrome.storage.local.get(DEFAULT_SETTINGS);
      const faction = await ping();
      if (s.gamepad === "auto") s.gamepadActive = !faction;
      else s.gamepadActive = s.gamepad === "on";
      s.tier = hostInfo.tier || "full";
      s.reduceMotion = !!hostInfo.reduceMotion;
      return s;
    },
    "nav:back": async () => {
      if (tabId != null && (await closeOpened(tabId))) return "closed";
      return msg.canGoBack ? "history" : (await handlers["browser:back-out"](), "closed");
    },
    "media:playing": async () => { if (tabId != null) await setMediaFrame(tabId, sender.frameId ?? 0, !!msg.on, sender.tab?.url); return true; },
    "settings:set": async () => { await chrome.storage.local.set(msg.values || {}); return true; },
  };
  const h = handlers[msg && msg.t];
  if (!h) return false;
  h().then(reply, (e) => reply({ error: String(e) }));
  return true;
});

const DEFAULT_SETTINGS = {
  autoSort: true,
  gamepad: "auto",           // auto = only when F4CTi0N's inputd isn't running
  cursorSpeed: 1.0,
  // Sites that are already built for a remote get keys untouched.
  passthrough: ["youtube.com/tv", "www.youtube.com/tv", "app.plex.tv/desktop#!/tv"],
};

chrome.runtime.onInstalled.addListener(async () => {
  const cur = await chrome.storage.local.get(null);
  const fill = {};
  for (const [key, v] of Object.entries(DEFAULT_SETTINGS)) if (!(key in cur)) fill[key] = v;
  await chrome.storage.local.set(fill);
});

// Chromium doesn't run content scripts on its internal error pages. Offer a
// focused Reload button for failed top-level web requests, never interstitials.
const retryable = new Set(["net::ERR_BLOCKED_BY_CLIENT", "net::ERR_INTERNET_DISCONNECTED",
  "net::ERR_NAME_NOT_RESOLVED", "net::ERR_CONNECTION_REFUSED", "net::ERR_CONNECTION_TIMED_OUT"]);
chrome.webNavigation.onErrorOccurred.addListener(async ({ tabId, frameId, error, url }) => {
  if (frameId !== 0 || tabId < 0 || !retryable.has(error) || !/^https?:\/\//i.test(url)) return;
  try {
    const tab = await chrome.tabs.get(tabId);
    if ((tab.pendingUrl || tab.url) !== url) return;
    await chrome.storage.session.set({ ["retry:" + tabId]: { url, error } });
    await chrome.tabs.update(tabId, { url: chrome.runtime.getURL("newtab/retry.html") });
  } catch (_) { /* tab closed */ }
});
chrome.tabs.onRemoved.addListener(id => chrome.storage.session.remove(["retry:" + id, "media:" + id, "mediapage:" + id]));

// ---------- no pop-ups from a playing video ----------
// Ads are links to the advertiser: OK on the picture (or any click while the ad runs) opened the
// advertiser's site in a new window, one per press, on top of the show. A tab where a video is
// playing with sound (content scripts report it per frame) can't open new tabs or windows; the new
// one is closed straight away and the ad keeps playing. Sign-in pop-ups come from pages without a
// playing video, so they still open. Kept in session storage: the service worker sleeps.
async function mediaFrames(tabId) {
  const k = "media:" + tabId;
  return (await chrome.storage.session.get(k))[k] || [];
}
async function setMediaFrame(tabId, frameId, on, pageUrl) {
  const frames = new Set(await mediaFrames(tabId));
  on ? frames.add(frameId) : frames.delete(frameId);
  const set = { ["media:" + tabId]: [...frames] };
  if (on && /^https?:/i.test(pageUrl || "")) set["mediapage:" + tabId] = pageUrl;
  await chrome.storage.session.set(set);
}
// Rough "same site": the last two labels of the host (www.paramountplus.com ~ paramountplus.com).
const site = (u) => { try { return new URL(u).hostname.split(".").slice(-2).join("."); } catch (_) { return ""; } };
// The ad can also take over the page itself (a link with target=_top): the player was replaced by
// the advertiser's site, whose redirects then trapped Back. A link that leaves the site while a
// video was playing there is undone: the tab goes back to the page that was playing.
chrome.webNavigation.onCommitted.addListener(async ({ tabId, frameId, url, transitionType, transitionQualifiers }) => {
  if (frameId !== 0) return;
  const k = "mediapage:" + tabId;
  const playing = (await mediaFrames(tabId)).length > 0;
  const page = (await chrome.storage.session.get(k))[k];
  await chrome.storage.session.remove("media:" + tabId);   // a new page: nothing plays yet
  const byPage = transitionType === "link" && !(transitionQualifiers || []).includes("forward_back");
  if (playing && page && byPage && /^https?:/i.test(url) && site(url) !== site(page)) {
    await chrome.tabs.update(tabId, { url: page });
    toast(tabId, "Blocked a page the video tried to open");
    return;
  }
  if (!playing) chrome.storage.session.remove(k);
});
chrome.webNavigation.onCreatedNavigationTarget.addListener(async ({ sourceTabId, tabId }) => {
  if (sourceTabId == null) return;
  if (!(await mediaFrames(sourceTabId)).length) {
    // Allowed (a sign-in window, a link opened in a new tab): remember who opened it, so Back
    // can always close it and return there, even when the site redirects and keeps history full.
    await chrome.storage.session.set({ ["opener:" + tabId]: sourceTabId });
    return;
  }
  try { await chrome.tabs.remove(tabId); } catch (_) { return; }
  toast(sourceTabId, "Blocked a page the video tried to open");
});
chrome.tabs.onRemoved.addListener((id) => chrome.storage.session.remove("opener:" + id));
// Back on a page that another page opened: close it and go back to the opener. Ad and sign-in
// pages often redirect, so their own history Back only bounced between redirects and trapped
// the person there.
async function closeOpened(tabId) {
  const k = "opener:" + tabId;
  const opener = (await chrome.storage.session.get(k))[k];
  if (opener == null) return false;
  try {
    const o = await chrome.tabs.get(opener);
    await chrome.tabs.update(o.id, { active: true });
    await chrome.windows.update(o.windowId, { focused: true });
  } catch (_) { /* opener gone: still close this one */ }
  await chrome.tabs.remove(tabId);
  return true;
}
