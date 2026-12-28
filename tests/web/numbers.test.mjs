import test from "node:test";
import assert from "node:assert/strict";
import { changes, count, ends, passes, table } from "../../src/beachmark3d/web/static/numbers.js";
import { filled } from "../../src/beachmark3d/web/static/store.js";

const now = { reserve: 0.72, mode: "a" };
const input = { key: "k", value: 7e-5, low: 1e-5, high: 1e-3, unit: "mm3/N/m", origin: "table", assumed: false };

test("an end on the other side of 1, or another failure, can change the answer", () => {
  assert.ok(changes({ used: true, low: { reserve: 1.2, mode: "a" }, high: now }, now));
  assert.ok(changes({ used: true, low: now, high: { reserve: 0.5, mode: "b" } }, now));
  assert.ok(!changes({ used: true, low: { reserve: 0.6, mode: "a" }, high: now }, now));
  assert.ok(!changes({ used: false }, now));
});

test("what is said of the ends", () => {
  assert.equal(ends({ low: null, high: null }, undefined, now), "no range");
  assert.equal(ends(input, { used: false }, now), "not looked up");
});

test("the count, the filters and the table", () => {
  assert.match(count([input], { k: "weighed" }, []), /1 numbers: 0 yours.*1 from tables.*1 has a reason/);
  assert.ok(!passes(input, "bare", { k: "x" }, new Set()));
  assert.ok(passes(input, "changes", {}, new Set(["k"])));
  const copied = table({ inputs: [input] }, { k: "a\tb" }, new Map(), now, () => "Wear rate");
  assert.equal(copied.split("\n")[1].split("\t").length, 6);
});

test("the saved report takes the title block and the reasons as they are now", () => {
  const page = '<!--by--><!--/by--><div><span data-why="a &amp; b"><span class="quiet">no reason given</span></span></div>';
  const made = filled(page, { day: new Date(2026, 0, 1), changed: false, compared: "", picture: null, notes: "",
    by: { author: "A <Person>" }, why: { "a & b": "Weighed <it>" } });
  assert.match(made, /Author<\/th><td colspan="3">A &#60;Person&#62;/);
  assert.match(made, /<span data-why="a &amp; b">Weighed &#60;it&#62;<\/span><\/div>/);
});
