// node --test tests/web/keys.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { KEYS, matches, VERSION } from "../../src/beachmark3d/web/static/keys.js";
import { failureText } from "../../src/beachmark3d/web/static/menus.js";

const press = (key, held = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...held });

test("a key is the one printed, with exactly its modifiers", () => {
  assert.ok(matches("Ctrl+S", press("s", { ctrlKey: true })));
  assert.ok(matches("Ctrl+S", press("s", { metaKey: true })));
  assert.ok(!matches("Ctrl+S", press("S", { ctrlKey: true, shiftKey: true })));
  assert.ok(matches("Ctrl+Shift+S", press("S", { ctrlKey: true, shiftKey: true })));
  assert.ok(matches("Space", press(" ")));
  assert.ok(matches("?", press("?", { shiftKey: true })));
  assert.ok(!matches("H", press("h", { altKey: true })));
  assert.ok(matches("Alt+H", press("h", { altKey: true })));
});

test("no two keys that do something are the same", () => {
  const taken = Object.values(KEYS).flat().filter((k) => k.run).map((k) => k.keys);
  assert.equal(new Set(taken).size, taken.length);
});

test("the version shown is the package's", () => {
  const init = readFileSync(new URL("../../src/beachmark3d/__init__.py", import.meta.url), "utf8");
  assert.ok(init.includes(`__version__ = "${VERSION}"`));
});

test("a failure is copied as one line", () => {
  const report = { life_wanted: { value: 200 }, ranking: [{ mode: "heat", name: "Crank pin overheats", fail_share: 0.58,
    reserve: { low: 0.37, median: 0.85, high: 3.4, unlimited: {} } }] };
  assert.equal(failureText(report, "heat"),
    "Crank pin overheats: reserve 0.85× (0.37 to 3.4), fails in 58% of samples within 200 h");
});
