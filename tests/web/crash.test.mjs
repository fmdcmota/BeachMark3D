// node --test tests/web/crash.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { detailsText, harmless, linesOf, press } from "../../src/beachmark3d/web/static/crash.js";

test("the details are the version, Windows, what was pressed and the lines", () => {
  for (let i = 0; i < 12; i++) press(`c${i}`);
  const text = detailsText({ version: "0.1.0", system: "Windows-11", lines: ["TypeError: no"] });
  assert.equal(text, "BeachMark3D 0.1.0\nWindows-11\nPressed: c4, c5, c6, c7, c8, c9, c10, c11\n\nTypeError: no");
});

test("the address of the server is left out, and a browser's own remarks are not faults", () => {
  const error = { stack: "Error: x\n    at f (http://127.0.0.1:5000/tree.js:3:1)" };
  assert.deepEqual(linesOf(error), ["Error: x", "    at f (tree.js:3:1)"]);
  assert.ok(harmless("ResizeObserver loop limit exceeded"));
  assert.ok(!harmless("x is not a function"));
});
