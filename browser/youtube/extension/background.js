/* F4CTi0N YouTube: YouTube's Exit closes the app window. faction-youtube runs its own Chromium
 * instance, so closing its only window ends the app and the shell comes back. */
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (msg && msg.t === "exit" && sender.tab) chrome.windows.remove(sender.tab.windowId).catch(() => {});
});
