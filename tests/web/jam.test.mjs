// node --test tests/web/jam.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { chart, limits, page } from "../../src/beachmark3d/web/static/jam.js";

const found = {
  unit: "N", given: 30, output: "rail", at: [0, 0.5], force: [40, 600], capped: [false, true], energy: 0.001,
  friction: "low", unlooked: ["rod"], sentence: "Blocked.",
  rows: [{ where: "rod", title: "rod buckles", usual: null, reserve: 0.5 }],
};

test("what is beyond the printed range runs dashed, and no number is given for it", () => {
  assert.match(chart(found), /jam-line jam-over/);
  assert.doesNotMatch(chart(found), />600</);
});

test("a failure names its place once, and a reserve with no limit says so", () => {
  assert.match(page(found), />rod buckles</);
  assert.match(page(found), /over 100/);
});

test("a force that was cut is not a pass", () => {
  const cut = { ...found, cut: true, most: 600, rows: [{ where: "rod", title: "rod buckles", usual: 9, reserve: 3.69 }] };
  assert.match(page(cut), /3\.69 at most/);
  assert.match(page(cut), /is not a pass/);
  assert.match(page(cut), /more than 600 N/);
});

test("the limits are said with the answer", () => {
  const text = limits(found).join(" ");
  assert.match(text, /Pushing only/);
  assert.match(text, /1 mJ/);
  assert.match(text, /low end/);
});
