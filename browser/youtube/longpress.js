/* Injected over DevTools by faction-devtools-relay (no extension). Holding OK on YouTube's TV UI opens its options menu for the focused item. YouTube's TV client
 * recognises a hold from repeated key-downs (event.repeat) while OK stays down. Whatever sits
 * between inputd and the page (uinput, gamescope/Xwayland) doesn't always deliver them, so the
 * page may see one key-down then a key-up. This supplies the repeats: after HOLD_MS with OK still
 * down and no real repeat seen, it dispatches repeat key-downs until the key goes up.
 * Real repeats (when they do arrive) switch it off, so nothing doubles. A normal tap is untouched. */
(function () {
  "use strict";
  if (window.__factionLongPress || !/(^|\.)youtube\.com$/.test(location.hostname)) return;   // injected into every page and again on reload
  window.__factionLongPress = true;
  const HOLD_MS = 500, EVERY_MS = 100;
  let down = null, timer = 0, sawRepeat = false;

  const isOK = (e) => e.key === "Enter" || e.keyCode === 13;
  function stop() { clearInterval(timer); clearTimeout(timer); timer = 0; down = null; }

  function synth(target) {
    const e = new KeyboardEvent("keydown", {
      key: "Enter", code: "Enter", keyCode: 13, which: 13, repeat: true,
      bubbles: true, cancelable: true, composed: true,
    });
    // KeyboardEvent's init ignores keyCode/which; YouTube reads them.
    Object.defineProperty(e, "keyCode", { get: () => 13 });
    Object.defineProperty(e, "which", { get: () => 13 });
    (target && target.isConnected ? target : document.body || document).dispatchEvent(e);
  }

  window.addEventListener("keydown", (e) => {
    if (!e.isTrusted || !isOK(e)) return;
    if (e.repeat) { sawRepeat = true; return; }
    stop();
    sawRepeat = false;
    down = e.target;
    timer = setTimeout(() => {
      if (sawRepeat || !down) return;
      synth(document.activeElement || down);
      timer = setInterval(() => {
        if (sawRepeat || !down) return stop();
        synth(document.activeElement || down);
      }, EVERY_MS);
    }, HOLD_MS);
  }, true);

  window.addEventListener("keyup", (e) => { if (e.isTrusted && isOK(e)) stop(); }, true);
  window.addEventListener("blur", stop);
})();
