/* Spatial navigation: pick the best element in a direction from a set of rects.
 * Pure geometry so it can be unit-tested without a DOM. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LumenSpatial = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const ORTHO_WEIGHT = 2;      // misalignment costs more than distance
  const OVERLAP_BONUS = 0.5;   // rows/columns that overlap win ties
  const EPS = 1;               // px tolerance for "beyond the edge"

  function center(r) {
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }

  function edges(r) {
    return { l: r.left, r: r.left + r.width, t: r.top, b: r.top + r.height };
  }

  /** Is candidate c in direction dir from rect a? */
  function inDirection(a, c, dir) {
    const A = edges(a), C = edges(c);
    const ca = center(a), cc = center(c);
    switch (dir) {
      case "up": return C.b <= A.t + EPS || (cc.y < ca.y && C.t < A.t - EPS && !(C.b > A.b));
      case "down": return C.t >= A.b - EPS || (cc.y > ca.y && C.b > A.b + EPS && !(C.t < A.t));
      case "left": return C.r <= A.l + EPS || (cc.x < ca.x && C.l < A.l - EPS && !(C.r > A.r));
      case "right": return C.l >= A.r - EPS || (cc.x > ca.x && C.r > A.r + EPS && !(C.l < A.l));
    }
    return false;
  }

  function overlap(a0, a1, b0, b1) {
    return Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
  }

  /** Lower is better. */
  function score(a, c, dir) {
    const A = edges(a), C = edges(c);
    let primary, ortho, ov;
    if (dir === "up" || dir === "down") {
      primary = dir === "up" ? A.t - C.b : C.t - A.b;
      ov = overlap(A.l, A.r, C.l, C.r);
      ortho = ov > 0 ? 0 : Math.min(Math.abs(C.l - A.r), Math.abs(A.l - C.r));
    } else {
      primary = dir === "left" ? A.l - C.r : C.l - A.r;
      ov = overlap(A.t, A.b, C.t, C.b);
      ortho = ov > 0 ? 0 : Math.min(Math.abs(C.t - A.b), Math.abs(A.t - C.b));
    }
    primary = Math.max(0, primary);
    const span = dir === "up" || dir === "down" ? Math.min(a.width, c.width) : Math.min(a.height, c.height);
    const ovRatio = span > 0 ? Math.min(1, ov / span) : 0;
    return (primary + ORTHO_WEIGHT * ortho) * (1 - OVERLAP_BONUS * ovRatio) + primary * 0.01;
  }

  /**
   * @param {{left,top,width,height}|null} from current focus rect (null = nothing focused)
   * @param {Array<{rect:{left,top,width,height}}>} items candidates
   * @param {"up"|"down"|"left"|"right"} dir
   * @param {{left,top,width,height}} [viewport] used when nothing is focused
   * @returns index into items, or -1
   */
  function pick(from, items, dir, viewport) {
    if (!items.length) return -1;
    if (!from) {
      // Nothing focused: take the top-left-most visible item.
      const vp = viewport || { left: 0, top: 0, width: Infinity, height: Infinity };
      let best = -1, bestS = Infinity;
      items.forEach((it, i) => {
        const r = it.rect;
        const visible = r.top + r.height > vp.top && r.top < vp.top + vp.height &&
                        r.left + r.width > vp.left && r.left < vp.left + vp.width;
        const s = (visible ? 0 : 1e9) + (r.top - vp.top) * 3 + (r.left - vp.left);
        if (s < bestS) { bestS = s; best = i; }
      });
      return best;
    }
    let best = -1, bestS = Infinity;
    items.forEach((it, i) => {
      const r = it.rect;
      if (r.left === from.left && r.top === from.top && r.width === from.width && r.height === from.height) return;
      if (!inDirection(from, r, dir)) return;
      const s = score(from, r, dir);
      if (s < bestS) { bestS = s; best = i; }
    });
    return best;
  }

  return { pick, score, inDirection };
});
