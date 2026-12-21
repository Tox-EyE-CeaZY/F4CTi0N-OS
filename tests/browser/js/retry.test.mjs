import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const code = readFileSync(new URL("../../../browser/extension/newtab/retry.js", import.meta.url), "utf8");

async function openRetry(url) {
  const navigations = [];
  let keydown;
  const button = { focus() { this.focused = true; }, click() { this.onclick(); } };
  await vm.runInNewContext(code, {
    URL,
    document: { getElementById: id => id === "reload" ? button : {} },
    location: { replace: target => navigations.push(target) },
    window: { addEventListener: (type, fn) => { if (type === "keydown") keydown = fn; } },
    chrome: {
      tabs: { getCurrent: async () => ({ id: 42 }) },
      storage: { session: { get: async () => ({ "retry:42": { url, error: "net::ERR_BLOCKED_BY_CLIENT" } }) } },
    }
  });
  return { button, navigations, press: (key, repeat = false) => keydown({ key, repeat, preventDefault() {} }) };
}

test("Reload has focus and a held OK retries just once", async () => {
  const url = "https://example.org/test";
  const page = await openRetry(url);
  assert.equal(page.button.focused, true);
  page.press("Enter");
  page.press("Enter", true);
  assert.deepEqual(page.navigations, [url]);
});

test("Back returns to the start page and internal URLs never get retried", async () => {
  const page = await openRetry("https://example.org/");
  page.press("Escape");
  assert.deepEqual(page.navigations, ["index.html"]);
  const blocked = await openRetry("chrome-extension://missing/newtab/index.html");
  assert.deepEqual(blocked.navigations, ["index.html"]);
});
