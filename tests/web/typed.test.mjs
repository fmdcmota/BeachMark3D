// node --test tests/web/typed.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { parseQuantity, unitDims } from "../../src/beachmark3d/web/static/setup-fields.js";
import { unit, UNITS } from "../../src/beachmark3d/web/static/text.js";
import { plain } from "../../src/beachmark3d/web/static/typed.js";

test("every unit that is shown can be typed", () => {
  for (const key of Object.keys(UNITS).filter(Boolean)) {
    const shown = unit(key);
    assert.deepEqual(unitDims(plain(shown)), unitDims(plain(key)), shown);
    // A field takes its own unit as printed.
    const read = parseQuantity(plain(`2 ${shown}`), key === "W/m2K" ? "W/m2/K" : key);
    assert.equal(read.number, 2, `2 ${shown}: ${read.message}`);
  }
});

test("a sum with a bracket stays a sum", () => {
  assert.equal(plain("6 / (2 + 1)"), "6 / (2 + 1)");
  assert.equal(plain("25 (15 to 35)"), "25 (15 to 35)");
  assert.equal(plain("2 mm³/(N m)"), "2 mm3/N/m");
});
