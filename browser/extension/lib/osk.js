/* On-screen keyboard model: layouts, focus movement and key output.
 * Rendering lives in content/overlay.js; this file is DOM-free for tests. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LumenOSK = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const k = (label, out) => ({ label, out: out === undefined ? label : out });
  const op = (label, name, wide) => ({ label, op: name, wide: wide || 1 });

  function letters() {
    return [
      "1234567890".split("").map((c) => k(c)),
      "qwertyuiop".split("").map((c) => k(c)),
      "asdfghjkl".split("").map((c) => k(c)).concat([k("'")]),
      "zxcvbnm".split("").map((c) => k(c)).concat([k(","), k("."), k("-")]),
    ];
  }

  function symbols() {
    return [
      "1234567890".split("").map((c) => k(c)),
      "!@#$%^&*()".split("").map((c) => k(c)),
      ["-", "_", "=", "+", "[", "]", "{", "}", ";", ":"].map((c) => k(c)),
      ["\"", "'", "/", "\\", "?", "<", ">", "|", "~", "`"].map((c) => k(c)),
    ];
  }

  function bottomRow(hint) {
    const row = [op("⇧", "shift"), op("&123", "symbols")];
    if (hint === "url") row.push(k("/"), k(".com"), k("https://"));
    else if (hint === "email") row.push(k("@"), k(".com"));
    row.push(op("Space", "space", 3), op("⌫", "backspace"), op("Clear", "clear"), op("Done", "submit", 2));
    return row;
  }

  class Keyboard {
    constructor(hint) {
      this.hint = hint || "text";
      this.mode = "letters";
      this.shift = false;
      this.row = 1;
      this.col = 0;
      this.build();
    }

    build() {
      const main = this.mode === "symbols" ? symbols() : letters();
      this.rows = main.concat([bottomRow(this.hint)]);
      this.row = Math.min(this.row, this.rows.length - 1);
      this.col = Math.min(this.col, this.rows[this.row].length - 1);
    }

    current() {
      return this.rows[this.row][this.col];
    }

    label(key) {
      if (key.out !== undefined && this.shift && key.out.length === 1) return key.out.toUpperCase();
      return key.label;
    }

    /** Move highlight. Wraps horizontally; keeps visual column vertically. */
    move(dir) {
      const rowLen = (r) => this.rows[r].length;
      if (dir === "left") this.col = (this.col - 1 + rowLen(this.row)) % rowLen(this.row);
      else if (dir === "right") this.col = (this.col + 1) % rowLen(this.row);
      else if (dir === "up" || dir === "down") {
        const next = this.row + (dir === "up" ? -1 : 1);
        if (next < 0 || next >= this.rows.length) return false;
        const frac = (this.col + 0.5) / rowLen(this.row);
        this.row = next;
        this.col = Math.min(rowLen(next) - 1, Math.floor(frac * rowLen(next)));
      }
      return true;
    }

    /** Press the highlighted key. Returns an edit op for the field:
     *  {op:"insert",text} | {op:"backspace"} | {op:"clear"} | {op:"submit"} | {op:"none"} */
    press() {
      const key = this.current();
      if (key.out !== undefined) {
        let text = key.out;
        if (this.shift && text.length === 1) {
          text = text.toUpperCase();
          this.shift = false;
        }
        return { op: "insert", text };
      }
      switch (key.op) {
        case "shift": this.shift = !this.shift; return { op: "none" };
        case "symbols":
          this.mode = this.mode === "symbols" ? "letters" : "symbols";
          this.build();
          return { op: "none" };
        case "space": return { op: "insert", text: " " };
        case "backspace": return { op: "backspace" };
        case "clear": return { op: "clear" };
        case "submit": return { op: "submit" };
      }
      return { op: "none" };
    }
  }

  /** Map an <input> type / inputmode to a layout hint. */
  function hintFor(type, inputmode) {
    const t = String(inputmode || type || "").toLowerCase();
    if (t === "url") return "url";
    if (t === "email") return "email";
    if (t === "search") return "search";
    if (t === "number" || t === "tel" || t === "numeric" || t === "decimal") return "number";
    return "text";
  }

  return { Keyboard, hintFor };
});
