"use strict";
// Name-only tiles (no third-party logos). Colours are just mood.
const WATCH = [
  { n: "Netflix", s: "netflix.com", u: "https://www.netflix.com/", c: ["#4a1416", "#140708"] },
  { n: "Prime Video", s: "primevideo.com", u: "https://www.primevideo.com/", c: ["#163a5a", "#08131f"] },
  { n: "Disney+", s: "disneyplus.com", u: "https://www.disneyplus.com/", c: ["#1a2a6a", "#0a0f26"] },
  { n: "Twitch", s: "twitch.tv", u: "https://www.twitch.tv/", c: ["#3b2470", "#130b26"] },
  { n: "Spotify", s: "open.spotify.com", u: "https://open.spotify.com/", c: ["#14502c", "#07190e"] },
];

function tile({ n, s, u, c, fav }) {
  const a = document.createElement("a");
  a.className = "tile";
  a.href = u;
  if (c) { a.style.setProperty("--c1", c[0]); a.style.setProperty("--c2", c[1]); }
  if (fav) { const i = document.createElement("img"); i.className = "fav"; i.src = fav; i.alt = ""; a.append(i); }
  const nn = document.createElement("span"); nn.className = "n"; nn.textContent = n;
  const ss = document.createElement("span"); ss.className = "s"; ss.textContent = s;
  a.append(nn, ss);
  return a;
}

document.getElementById("watch").append(...WATCH.map(tile));

globalThis.chrome?.topSites?.get((sites) => {
  const list = (sites || []).filter((x) => !WATCH.some((w) => new URL(w.u).host === new URL(x.url).host)).slice(0, 8);
  if (!list.length) return;
  document.getElementById("top").append(...list.map((x) =>
    tile({ n: x.title || new URL(x.url).host, s: new URL(x.url).host, u: x.url })));
  document.getElementById("top-wrap").hidden = false;
});

function clock() {
  const d = new Date();
  document.getElementById("clock").textContent = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  document.getElementById("date").textContent = d.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
}
clock();
setInterval(clock, 10000);

const q = document.getElementById("q");
function go() {
  const text = q.value.trim();
  if (!text) return;
  const looksUrl = /^[a-z]+:\/\//i.test(text) || (/^[^\s]+\.[^\s]{2,}$/.test(text) && !text.includes(" "));
  if (looksUrl) location.href = /^[a-z]+:\/\//i.test(text) ? text : "https://" + text;
  else if (globalThis.chrome?.search) chrome.search.query({ text, disposition: "CURRENT_TAB" });
  else location.href = "https://www.google.com/search?q=" + encodeURIComponent(text);
}
document.getElementById("search").addEventListener("submit", (e) => { e.preventDefault(); go(); });
q.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isTrusted) { e.preventDefault(); go(); } });

// Start with the ring on the search box (not editing; Select opens the keyboard).
q.focus();
