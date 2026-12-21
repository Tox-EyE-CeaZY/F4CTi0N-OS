"use strict";
(async () => {
  const tab = await chrome.tabs.getCurrent();
  const key = "retry:" + tab.id;
  const failure = (await chrome.storage.session.get(key))[key];
  const home = () => location.replace("index.html");
  if (!failure || !/^https?:\/\//i.test(failure.url)) return home();
  document.getElementById("reason").textContent = new URL(failure.url).host + " · " + failure.error;
  const reload = document.getElementById("reload");
  reload.focus();
  reload.onclick = () => location.replace(failure.url);
  window.addEventListener("keydown", e => {
    if (e.key === "Escape" || e.key === "BrowserBack") { e.preventDefault(); home(); }
    if (e.key === "Enter") { e.preventDefault(); if (!e.repeat) reload.click(); }
  });
})();
