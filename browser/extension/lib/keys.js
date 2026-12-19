/* Map DOM key events from the "F4CTi0N Remote" uinput device (docs/REMOTE-API.md)
 * and plain keyboards to overlay actions. DOM-free. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LumenKeys = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const MAP = {
    ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
    Enter: "select", NumpadEnter: "select",
    Escape: "back", BrowserBack: "back", GoBack: "back",
    ContextMenu: "menu",          // KEY_COMPOSE
    BrowserSearch: "search",      // KEY_SEARCH
    F2: "menu",                   // convenience for desktop testing
    PageUp: "page_up", PageDown: "page_down",
  };

  /** @returns action name or null */
  function action(ev) {
    if (ev.ctrlKey || ev.altKey || ev.metaKey) return null;
    return MAP[ev.key] || MAP[ev.code] || null;
  }

  // Roles/elements that use arrow keys themselves; spatial nav leaves them alone.
  const ARROW_ROLES = ["slider", "spinbutton", "listbox", "menu", "menubar", "grid", "tree", "treegrid", "radiogroup", "combobox"];
  const ARROW_INPUT_TYPES = ["range", "number", "date", "time", "datetime-local", "month", "week", "color"];
  const TEXT_INPUT_TYPES = ["", "text", "search", "url", "email", "password", "tel"];

  /** Describe an element enough to decide routing. Accepts a DOM element or a plain object for tests. */
  function describe(el) {
    if (!el) return { kind: "none" };
    const tag = String(el.tagName || "").toLowerCase();
    const type = String((el.getAttribute && el.getAttribute("type")) || el.type || "").toLowerCase();
    const role = String((el.getAttribute && el.getAttribute("role")) || el.role || "").toLowerCase();
    const ce = el.isContentEditable === true;
    if (tag === "textarea" || ce) return { kind: "text", multiline: true };
    if (tag === "input" && TEXT_INPUT_TYPES.includes(type)) return { kind: "text", multiline: false, type: type || "text" };
    if (tag === "input" && ARROW_INPUT_TYPES.includes(type)) return { kind: "arrows" };
    if (tag === "select") return { kind: "arrows" };
    if (tag === "video" || tag === "audio") return { kind: "media" };
    if (ARROW_ROLES.includes(role)) return { kind: "arrows" };
    if (role === "textbox" || role === "searchbox") return { kind: "text", multiline: false };
    return { kind: "plain" };
  }

  /**
   * Decide what the overlay does with an action given the focus state.
   * @returns "overlay" (we handle it) | "page" (let it through)
   */
  function route(act, info, state) {
    if (!act) return "page";
    if (act === "menu" || act === "search") return "overlay";
    if (state.passthrough) return "page";
    if (state.fullscreenMedia) return "page"; // players own all keys; Esc exits fullscreen natively
    if (info.kind === "text") {
      if (state.editing) return act === "back" ? "overlay" : "page";
      return "overlay"; // not editing yet: arrows leave the field, select opens the OSK
    }
    if (info.kind === "arrows" && ["up", "down", "left", "right"].includes(act)) return "page";
    if (info.kind === "media" && ["left", "right"].includes(act)) return "page";
    return "overlay";
  }

  /** Is this key something a person types (so a text field is being edited directly)? */
  function isTyping(ev) {
    if (ev.ctrlKey || ev.altKey || ev.metaKey) return false;
    return (typeof ev.key === "string" && ev.key.length === 1) || ev.key === "Backspace" || ev.key === "Delete";
  }

  return { action, describe, route, isTyping, MAP };
});
