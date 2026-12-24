/* TV app adapters: which sites get the TV skin, and anything the generic reader
 * (lib/tvapp-read.js) can't work out alone. Most sites need only `hosts`.
 *
 *   hosts     host names (a subdomain matches too)
 *   name      shown in the skin's top bar
 *   player    RegExp on location.pathname: the site's own video player (the skin steps aside)
 *   form      RegExp on location.pathname: sign-in/account pages (the skin steps aside, so
 *             passwords are only ever typed into the real page with the normal overlay keyboard)
 *   skipRow   RegExp on row titles to leave out (ads, legal, upsell)
 *   tiles / rows / tabs / hero   functions that replace a generic step (see tvapp-read.js)
 *
 * Community add-ons will be able to ship more of these (planned, not built yet). */
(function (root) {
  "use strict";
  const SITES = [
    {
      id: "paramountplus",
      name: "Paramount+",
      hosts: ["paramountplus.com"],
      player: /^\/(shows\/video|movies\/video|live-tv\/stream|video)\//,
      form: /^\/(account\/signin|account\/signup|account\/flow|signup|signin)\b/,
      skipRow: /^(pick a plan|so many ways to watch|still have questions|are you a student|looking for a gift card|connect with provider)/i,
    },
  ];

  function hostMatches(host, list) {
    return list.some((h) => host === h || host.endsWith("." + h));
  }

  /** Adapter for this location, or null. `forced` = the page asked for the skin (tests, preview). */
  function forLocation(loc, forced) {
    const host = String(loc.hostname || "").toLowerCase();
    const site = SITES.find((s) => hostMatches(host, s.hosts));
    if (site) return site;
    return forced ? { id: "generic", name: "", hosts: [host] } : null;
  }

  root.LumenTvSites = { SITES, forLocation };
})(typeof self !== "undefined" ? self : this);
