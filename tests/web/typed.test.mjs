// node --test tests/web/typed.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { parseQuantity, unitDims } from "../../src/beachmark3d/web/static/setup-fields.js";
import { unit, UNITS } from "../../src/beachmark3d/web/static/text.js";
import { offer, plain } from "../../src/beachmark3d/web/static/typed.js";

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

test("a mass in a force field is offered as its weight, and never taken by itself", () => {
  assert.deepEqual(offer("2 kg", "N"), { says: "2 kg weighs 19.6 N", use: "19.6 N" });
  assert.equal(offer("500g", "N").use, "4.9 N");
  assert.equal(parseQuantity("2 kg", "N").kind, "bad");
  assert.equal(offer("2 kg", "mm"), null);
  assert.equal(offer("2 kgf", "N"), null);
  assert.equal(offer("2", "N"), null);
});

test("fractions of an inch are one number", () => {
  const mm = (text) => parseQuantity(plain(text), "mm").number;
  assert.equal(mm("1/2 in"), 12.7);
  assert.equal(mm("1 1/2 in"), 38.1);
  assert.equal(mm("-3/8 inch"), -9.525);
  assert.equal(plain("1/2 in +/- 1/64 in"), "0.5 in +/- 0.015625 in");
  assert.equal(plain("1/0 in"), "1/0 in");
  assert.equal(plain("10 mm + 25.4/2"), "10 mm + 25.4/2");
});

test("weeks and hours a day are offered in hours of running", () => {
  assert.deepEqual(offer("2 weeks", "h"), { says: "2 weeks day and night is 336 h", use: "336 h" });
  assert.equal(offer("a day", "h").use, "24 h");
  assert.equal(offer("1 week day and night", "h").says, "1 week day and night is 168 h");
  assert.deepEqual(offer("2 h a day", "h"), { says: "2 h a day, for a year, is 730 h", use: "730 h" });
  assert.equal(offer("2 h/day for 3 weeks", "h").use, "42 h");
  assert.equal(offer("a week", "min").use, "10080 min");
  assert.equal(offer("2 weeks", "N"), null);
  assert.equal(offer("2 h", "h"), null);
});
