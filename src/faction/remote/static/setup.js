(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let chosen = null;

  const bars = (s) => "▂▄▆█".slice(0, Math.max(1, Math.ceil(s / 25)));
  async function load() {
    const box = $("nets");
    box.replaceChildren(Object.assign(document.createElement("p"), { textContent: "Looking for networks…" }));
    let list = [];
    try { list = await (await fetch("/setup/networks", { cache: "no-store" })).json(); } catch {}
    box.replaceChildren();
    if (!list.length) box.append(Object.assign(document.createElement("p"), { textContent: "No networks found. Tap Refresh." }));
    list.forEach((n) => {
      const b = document.createElement("button");
      b.className = "net glass";
      const name = document.createElement("span"); name.textContent = n.ssid;
      const meta = document.createElement("small");
      meta.textContent = `${n.known ? "Saved · " : ""}${n.secure ? "🔒 " : ""}${bars(n.signal)}`;
      b.append(name, meta);
      b.addEventListener("click", () => open(n, false));
      box.append(b);
    });
  }

  function open(n, hidden) {
    chosen = { ssid: n ? n.ssid : "", secure: n ? n.secure : true, known: n && n.known, hidden };
    $("pick").hidden = true; $("form").hidden = false; $("msg").textContent = "";
    $("formTitle").textContent = hidden ? "Hidden network" : chosen.ssid;
    $("ssid").hidden = !hidden; $("ssid").value = "";
    $("pw").hidden = !chosen.secure; $("pw").value = "";
    $("pw").placeholder = chosen.known ? "Password (leave empty to use saved)" : "Password";
    (hidden ? $("ssid") : chosen.secure ? $("pw") : $("go")).focus();
  }

  async function connect() {
    const ssid = chosen.hidden ? $("ssid").value.trim() : chosen.ssid;
    const password = chosen.secure ? $("pw").value : "";
    if (!ssid) { $("msg").textContent = "Enter the network name."; return; }
    if (password && password.length < 8) { $("msg").textContent = "Wi-Fi passwords are at least 8 characters."; return; }
    $("form").hidden = true; $("done").hidden = false;     // the hotspot drops on success
    try {
      const r = await (await fetch("/setup/connect", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ssid, password, hidden: chosen.hidden }),
      })).json();
      if (!r.ok) { $("done").hidden = true; $("form").hidden = false; $("msg").textContent = r.message || "Couldn't connect."; }
    } catch { /* connection lost = expected when the TV switches networks */ }
  }

  $("refresh").addEventListener("click", load);
  $("hiddenBtn").addEventListener("click", () => open(null, true));
  $("back").addEventListener("click", () => { $("form").hidden = true; $("pick").hidden = false; });
  $("go").addEventListener("click", connect);
  $("pw").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); connect(); } });
  $("showPw").addEventListener("change", (e) => { $("pw").type = e.target.checked ? "text" : "password"; });
  load();
})();
