// node --test tests/browser/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const ext = new URL("../../../browser/extension/", import.meta.url).pathname;
const Spatial = require(ext + "lib/spatial.js");
const OSK = require(ext + "lib/osk.js");
const Keys = require(ext + "lib/keys.js");
const Cat = require(ext + "lib/categorize.js");

const R = (left, top, width = 100, height = 50) => ({ rect: { left, top, width, height } });

test("spatial: grid moves to the obvious neighbour", () => {
  // 3x2 grid
  const items = [R(0, 0), R(150, 0), R(300, 0), R(0, 100), R(150, 100), R(300, 100)];
  const from = items[4].rect;
  assert.equal(Spatial.pick(from, items, "up"), 1);
  assert.equal(Spatial.pick(from, items, "left"), 3);
  assert.equal(Spatial.pick(from, items, "right"), 5);
  assert.equal(Spatial.pick(from, items, "down"), -1);
});

test("spatial: prefers aligned item over closer misaligned one", () => {
  const from = { left: 0, top: 0, width: 100, height: 50 };
  const items = [R(400, 80), R(0, 200)];
  assert.equal(Spatial.pick(from, items, "down"), 1);
});

test("spatial: nothing focused picks top-left visible", () => {
  const items = [R(500, 900), R(300, 20), R(20, 20)];
  assert.equal(Spatial.pick(null, items, "down", { left: 0, top: 0, width: 1280, height: 720 }), 2);
});

test("spatial: long row to item below a wide header", () => {
  const header = { left: 0, top: 0, width: 1200, height: 60 };
  const items = [R(0, 100), R(600, 100), R(1100, 100)];
  assert.notEqual(Spatial.pick(header, items, "down"), -1);
});

test("osk: typing, shift and submit", () => {
  const kb = new OSK.Keyboard("text");
  assert.equal(kb.current().label, "q");
  assert.deepEqual(kb.press(), { op: "insert", text: "q" });
  kb.move("right");
  assert.deepEqual(kb.press(), { op: "insert", text: "w" });
  // go to bottom row, shift is first
  kb.move("down"); kb.move("down"); kb.move("down");
  kb.col = 0;
  assert.equal(kb.current().op, "shift");
  kb.press();
  kb.row = 1; kb.col = 0;
  assert.deepEqual(kb.press(), { op: "insert", text: "Q" });
  assert.deepEqual(kb.press(), { op: "insert", text: "q" }, "shift is one-shot");
  kb.row = kb.rows.length - 1; kb.col = kb.rows[kb.row].length - 1;
  assert.deepEqual(kb.press(), { op: "submit" });
});

test("osk: url layout has .com and wraps horizontally", () => {
  const kb = new OSK.Keyboard("url");
  const bottom = kb.rows[kb.rows.length - 1];
  assert.ok(bottom.some((k) => k.out === ".com"));
  kb.col = 0; kb.move("left");
  assert.equal(kb.col, kb.rows[kb.row].length - 1);
  assert.equal(kb.move("up") && kb.move("up") && kb.move("up"), false, "stops at top row");
});

test("osk: symbols toggle", () => {
  const kb = new OSK.Keyboard();
  kb.row = kb.rows.length - 1; kb.col = 1;
  kb.press();
  assert.equal(kb.mode, "symbols");
  assert.equal(kb.rows[1][0].out, "!");
});

test("osk: hint mapping", () => {
  assert.equal(OSK.hintFor("url"), "url");
  assert.equal(OSK.hintFor("text", "email"), "email");
  assert.equal(OSK.hintFor("tel"), "number");
  assert.equal(OSK.hintFor("password"), "text");
});

test("keys: remote keys map to actions", () => {
  assert.equal(Keys.action({ key: "ArrowUp" }), "up");
  assert.equal(Keys.action({ key: "Enter" }), "select");
  assert.equal(Keys.action({ key: "Escape" }), "back");
  assert.equal(Keys.action({ key: "ContextMenu" }), "menu");
  assert.equal(Keys.action({ key: "BrowserSearch" }), "search");
  assert.equal(Keys.action({ key: "ArrowUp", ctrlKey: true }), null);
  assert.equal(Keys.action({ key: "a" }), null);
});

test("keys: routing respects fields, widgets, passthrough and fullscreen video", () => {
  const S = (o = {}) => ({ editing: false, passthrough: false, fullscreenMedia: false, ...o });
  const text = Keys.describe({ tagName: "INPUT", type: "search" });
  assert.equal(text.kind, "text");
  assert.equal(Keys.route("down", text, S()), "overlay", "not editing: arrows leave the field");
  assert.equal(Keys.route("left", text, S({ editing: true })), "page", "editing: caret moves");
  assert.equal(Keys.route("back", text, S({ editing: true })), "overlay");
  const slider = Keys.describe({ tagName: "DIV", role: "slider" });
  assert.equal(Keys.route("left", slider, S()), "page");
  assert.equal(Keys.route("select", slider, S()), "overlay");
  assert.equal(Keys.route("up", Keys.describe({ tagName: "A" }), S({ passthrough: true })), "page");
  assert.equal(Keys.route("menu", Keys.describe({ tagName: "A" }), S({ passthrough: true })), "overlay");
  assert.equal(Keys.route("select", Keys.describe(null), S({ fullscreenMedia: true })), "page");
  assert.equal(Keys.describe({ tagName: "DIV", isContentEditable: true }).kind, "text");
  assert.equal(Keys.describe({ tagName: "INPUT", type: "range" }).kind, "arrows");
});

test("categorize: downloads go to the right folder", () => {
  assert.equal(Cat.suggestPath("movie.MKV"), "Videos/movie.MKV");
  assert.equal(Cat.suggestPath("song.flac"), "Music/song.flac");
  assert.equal(Cat.suggestPath("pic.jpeg"), "Images/pic.jpeg");
  assert.equal(Cat.suggestPath("tube.faction"), "Apps/tube.faction");
  assert.equal(Cat.suggestPath("game.apk"), "Apps/game.apk");
  assert.equal(Cat.suggestPath("bundle.zip"), "Files/bundle.zip");
  assert.equal(Cat.suggestPath("report.pdf"), "Files/report.pdf");
  assert.equal(Cat.suggestPath("noext", "video/mp4"), "Videos/noext");
  assert.equal(Cat.suggestPath("sub/dir.mp4"), "sub/dir.mp4", "site-chosen folders are kept");
  assert.ok(Cat.maybeInstallable("/home/p1/Downloads/Files/bundle.zip"));
  assert.ok(Cat.maybeInstallable("x.flatpakref"));
  assert.ok(!Cat.maybeInstallable("x.mp4"));
});
