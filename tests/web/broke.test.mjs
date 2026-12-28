// node --test tests/web/broke.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { hours, page } from "../../src/beachmark3d/web/static/broke.js";

test("weeks and days are turned into hours of running", () => {
  assert.equal(hours("40", "h", ""), 40);
  assert.equal(hours("2", "weeks", "3"), 42);
  assert.equal(hours("2", "days", "0"), null);
  assert.equal(hours("", "h", ""), null);
});

test("what the test does not look at comes first when it saw nothing coming", () => {
  const found = { seen: false, answer: "No.", rows: [], unlooked: ["a knock or a drop"], take: null };
  assert.ok(page(found).indexOf("a knock") > 0);
  assert.doesNotMatch(page(found), /data-take/);
  const rows = [{ label: "Press force", need: "108 N", times: "3.6 times", now: "30 N", range: "", note: "" }];
  assert.ok(page({ ...found, rows }).indexOf("a knock") < page({ ...found, rows }).indexOf("Press force"));
});
