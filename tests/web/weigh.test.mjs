// Weigh it against SolidWorks. A 10 x 20 x 30 mm block is 6000 mm3, and in PLA at 1.24 g/cm3 7.44 g.
import assert from "node:assert/strict";
import { test } from "node:test";

import { verdict } from "../../src/beachmark3d/web/static/weigh.js";

const block = { volume: 6000, density: 1240 };

test("a block that was read right", () => {
  assert.deepEqual(verdict(block, { mass_g: 7.44 }), { same: true, words: "The same mass" });
  assert.deepEqual(verdict(block, { mass_g: 7.45, volume_mm3: 6001 }), { same: true, words: "The same shape" });
});

test("another density, or another shape", () => {
  const water = verdict(block, { mass_g: 6, volume_mm3: 6000 });
  assert.equal(water.words, "The same shape. Its density there is 1 g/cm\u00b3, 1.24 here");
  assert.match(verdict(block, { mass_g: 8.184 }).words, /^10% more in SolidWorks: its density there is 1.364 .*or the shape differs/);
  assert.equal(verdict(block, { volume_mm3: 5580 }).words, "Not the same shape: 7% less in SolidWorks");
});

test("what cannot be compared is not passed", () => {
  assert.equal(verdict({ volume: null, density: 1240, gaps: 1 }, { mass_g: 7 }).words, "Can't compare: 1 face could not be read");
  assert.equal(verdict({ volume: 6000, density: null }, { mass_g: 7.44 }).same, null);
  assert.equal(verdict(block, {}).same, null);
});
