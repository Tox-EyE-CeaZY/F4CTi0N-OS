/* Isolated world: pass YouTube's Exit (posted by tv-identity.js) to the background worker,
 * and keep Home for F4CTi0N (inputd's Home key must not make Chromium navigate). */
(function () {
  "use strict";
  window.addEventListener("message", (e) => {
    if (e.source === window && e.data && e.data.faction === "youtube:exit") {
      chrome.runtime.sendMessage({ t: "exit" }).catch(() => {});
    }
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "BrowserHome") { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
})();
