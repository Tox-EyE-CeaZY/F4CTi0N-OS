/* F4CTi0N YouTube: make the page see the same TV device the request headers describe.
 *
 * youtube.com/tv (YouTube's own TV interface) only serves TV/console clients. It checks the
 * User-Agent (set for the whole browser by faction-youtube's --user-agent) AND Chromium's
 * client hints, which still say "Chromium / Linux" even with --user-agent. The headers are
 * fixed by rules/client-hints.json; this fixes the JavaScript side (navigator.userAgentData),
 * so both say what Cobalt (the engine YouTube's TV apps run on) reports: brand + "Starboard".
 *
 * It also routes YouTube's own "Exit" (window.close) to bridge.js, which closes the app. */
(function () {
  "use strict";
  const BRAND = "F4CTi0N";
  const ua = navigator.userAgent;
  const m = /Cobalt\/(\d+)\.([\w]+)\.(\d+)/.exec(ua);
  const major = m ? m[1] : "27";
  const full = m ? `${m[1]}.${m[2]}.${m[3]}` : "27.lts.3";
  const arch = /aarch64|arm/i.test(ua) ? "arm" : "x86";
  const brands = Object.freeze([Object.freeze({ brand: BRAND, version: major })]);
  const fullVersionList = Object.freeze([Object.freeze({ brand: BRAND, version: full })]);
  const low = { brands, mobile: false, platform: "Starboard" };
  const high = {
    ...low, architecture: arch, bitness: "64", model: "", platformVersion: "",
    uaFullVersion: full, fullVersionList, wow64: false, formFactors: Object.freeze(["TV"]),
  };

  const proto = typeof NavigatorUAData === "function" ? NavigatorUAData.prototype : Object.prototype;
  const data = Object.create(proto);
  const own = (k, v) => Object.defineProperty(data, k, { value: v, enumerable: true });
  own("brands", brands);
  own("mobile", false);
  own("platform", "Starboard");
  Object.defineProperty(data, "getHighEntropyValues", {
    value: function getHighEntropyValues(hints) {
      const out = { ...low };
      for (const h of Array.isArray(hints) ? hints : []) if (h in high) out[h] = high[h];
      return Promise.resolve(out);
    },
  });
  Object.defineProperty(data, "toJSON", { value: function toJSON() { return { ...low }; } });

  try {
    Object.defineProperty(Navigator.prototype, "userAgentData", { get: () => data, configurable: true });
  } catch (_) { /* not configurable: leave it */ }

  // YouTube's Exit calls window.close(). Chromium ignores that for a window the page didn't
  // open, so hand it to the extension (bridge.js -> background.js closes the window).
  if (window === window.top) {
    const close = window.close.bind(window);
    window.close = function () {
      window.postMessage({ faction: "youtube:exit" }, location.origin);
      setTimeout(close, 300);
    };
  }
})();
