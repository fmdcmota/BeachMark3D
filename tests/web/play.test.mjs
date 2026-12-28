// node --test tests/web/play.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { chart, limits } from "../../src/beachmark3d/web/static/play.js";

test("the line breaks off where nothing can be said, and what is missing is named", () => {
  const found = {
    unit: "mm", at: [0, 0.25, 0.5, 0.75], worst: [0.1, null, 0.2, 0.1], unknown: ["crank_pin"],
    gears: [], screws: [], bearings: [], rows: [], refused: 1,
  };
  assert.equal(chart(found).match(/<polyline/g).length, 2);
  const text = limits(found).join(" ");
  assert.match(text, /crank pin/);
  assert.match(text, /dead point/);
});
