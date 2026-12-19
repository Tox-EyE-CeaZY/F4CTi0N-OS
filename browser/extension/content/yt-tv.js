/* EXPERIMENTAL: YouTube only serves its lean-back TV UI (youtube.com/tv) to TV user agents.
 * Paired with rules/youtube-tv-ua.json (HTTP header). Unverified against current YouTube. */
(function () {
  const UA = "Mozilla/5.0 (SMART-TV; Linux; Tizen 6.0) AppleWebKit/537.36 (KHTML, like Gecko) 76.0.3809.146/6.0 TV Safari/537.36";
  try { Object.defineProperty(Navigator.prototype, "userAgent", { get: () => UA, configurable: true }); } catch (_) {}
})();
