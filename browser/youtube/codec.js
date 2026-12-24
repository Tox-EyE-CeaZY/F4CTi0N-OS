/* Injected over DevTools by faction-devtools-relay (no extension). Steers YouTube toward video this
 * machine decodes in hardware (low heat and power), and only away from formats it would have to
 * decode on the CPU. Mode comes from window.__factionCodecMode (set by faction-youtube from the
 * setting youtube.codec):
 *   auto (default)  ask the browser which of H.264 / VP9 / AV1 the GPU decodes. If H.264 is
 *                   hardware-decoded and VP9/AV1 is not, hide VP9/AV1 (usually caps YouTube at
 *                   1080p). A GPU that decodes VP9/AV1 itself keeps them and 4K. If the answer
 *                   is missing or unclear, nothing is changed.
 *   h264            always hide VP9 and AV1.
 *   any             do nothing. */
(function () {
  "use strict";
  if (window.__factionCodec || !/(^|\.)youtube\.com$/.test(location.hostname)) return;   // injected into every page and again on reload
  window.__factionCodec = true;
  const mode = window.__factionCodecMode || "auto";
  if (mode === "any") return;

  const VP9 = /\b(vp0?9|vp09)\b/i, AV1 = /\b(av01|av1)\b/i;
  let hideVP9 = mode === "h264", hideAV1 = mode === "h264";
  const bad = (t) => typeof t === "string" && ((hideVP9 && VP9.test(t)) || (hideAV1 && AV1.test(t)));

  for (const C of [window.MediaSource, window.ManagedMediaSource]) {
    if (!C || !C.isTypeSupported) continue;
    const orig = C.isTypeSupported.bind(C);
    C.isTypeSupported = (t) => (bad(t) ? false : orig(t));
  }
  const mp = window.HTMLMediaElement && HTMLMediaElement.prototype;
  if (mp && mp.canPlayType) {
    const orig = mp.canPlayType;
    mp.canPlayType = function (t) { return bad(t) ? "" : orig.call(this, t); };
  }
  const mc = navigator.mediaCapabilities;
  const origInfo = mc && mc.decodingInfo ? mc.decodingInfo.bind(mc) : null;
  if (origInfo) {
    mc.decodingInfo = (cfg) => {
      const ct = cfg && cfg.video && cfg.video.contentType;
      if (bad(ct)) return Promise.resolve({ supported: false, smooth: false, powerEfficient: false });
      return origInfo(cfg);
    };
  }

  if (mode === "auto") {
    // powerEfficient is true when the codec is decoded by the GPU. Until this answers (a few ms,
    // before YouTube's own scripts have loaded) nothing is hidden.
    const probe = (contentType) => origInfo({
      type: "media-source",
      video: { contentType, width: 1920, height: 1080, bitrate: 6000000, framerate: 30 },
    }).then((r) => !!(r && r.supported && r.powerEfficient), () => null);
    if (origInfo) {
      Promise.all([
        probe('video/mp4; codecs="avc1.640028"'),
        probe('video/webm; codecs="vp09.00.40.08"'),
        probe('video/mp4; codecs="av01.0.08M.08"'),
      ]).then(([h264, vp9, av1]) => {
        if (h264 !== true) return;                 // can't tell, or H.264 isn't hardware here: leave YouTube alone
        hideVP9 = vp9 === false;                   // null (unknown) keeps it
        hideAV1 = av1 === false;
        window.__factionCodecResult = { h264, vp9, av1, hideVP9, hideAV1 };
      });
    }
  }
})();
