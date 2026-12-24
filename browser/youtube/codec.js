/* Injected over DevTools by faction-devtools-relay (no extension). Tells YouTube this browser can't
 * play VP9 or AV1, so it streams H.264 (avc1), which the MacBook's graphics chip decodes in
 * hardware. VP9/AV1 would be decoded on the CPU: hotter, louder and more power. Same idea as the
 * h264ify extension. YouTube usually offers H.264 only up to 1080p, so 4K/1440p are not offered.
 * Switch off with the setting youtube.codec = any. */
(function () {
  "use strict";
  if (window.__factionCodec || !/(^|\.)youtube\.com$/.test(location.hostname)) return;   // injected into every page and again on reload
  window.__factionCodec = true;
  const BAD = /\b(vp0?9|vp09|av01|av1)\b/i;
  const bad = (t) => typeof t === "string" && BAD.test(t);

  const ms = window.MediaSource;
  if (ms && ms.isTypeSupported) {
    const orig = ms.isTypeSupported.bind(ms);
    ms.isTypeSupported = (t) => (bad(t) ? false : orig(t));
  }
  const mms = window.ManagedMediaSource;
  if (mms && mms.isTypeSupported) {
    const orig = mms.isTypeSupported.bind(mms);
    mms.isTypeSupported = (t) => (bad(t) ? false : orig(t));
  }
  const vp = window.HTMLMediaElement && HTMLMediaElement.prototype;
  if (vp && vp.canPlayType) {
    const orig = vp.canPlayType;
    vp.canPlayType = function (t) { return bad(t) ? "" : orig.call(this, t); };
  }
  const mc = navigator.mediaCapabilities;
  if (mc && mc.decodingInfo) {
    const orig = mc.decodingInfo.bind(mc);
    mc.decodingInfo = (cfg) => {
      const ct = cfg && cfg.video && cfg.video.contentType;
      if (bad(ct)) return Promise.resolve({ supported: false, smooth: false, powerEfficient: false });
      return orig(cfg);
    };
  }
})();
