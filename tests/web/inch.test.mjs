// Inch units, against sums done by hand: 1 in is 25.4 mm, 1 lbf is 4.4482216 N, 1 lb is
// 453.59237 g and 1 psi is 6894.757 Pa.

import { test } from "node:test";
import assert from "node:assert/strict";

import { label, say, setInch, siText } from "../../src/beachmark3d/web/static/inch.js";
import { parseQuantity, shownText, stepped, storedText } from "../../src/beachmark3d/web/static/setup-fields.js";

test("in metric nothing is touched", () => {
  setInch(false);
  assert.equal(say("30 N on 4 mm"), "30 N on 4 mm");
  assert.equal(storedText("2", "mm"), "2 mm");
});

test("what is shown is turned into inches and pounds", () => {
  setInch(true);
  for (const [metric, inch] of [
    ["30 N", "6.74 lbf"],
    ["1.2e+04 N", "2,700 lbf"],
    ["2.52 N m", "22.3 lbf·in"],
    ["0.3 N·m", "2.66 lbf·in"],
    ["40 MPa", "5,800 psi"],
    ["500 g", "17.6 oz"],
    ["8 × 22 × 7 mm", "0.315 × 0.866 × 0.276 in"],
    ["between 25.4 and 50.8 mm", "between 1 and 2 in"],
    ["1, 2, 3 mm", "0.0394, 0.0787, 0.118 in"],
    ["0.5 MPa·m/s", "14,300 psi·ft/min"],
    ["7×10⁻⁵ mm³/(N·m)", "4.83×10⁻¹⁰ in³/(lbf·in)"],
    ["30 N (range 20 to 40)", "6.74 lbf (range 4.5 to 8.99)"],
  ]) assert.equal(say(metric), inch);
  for (const same of ["20 rpm", "3 W", "25 °C", "M3 bolt", "Test 2"]) assert.equal(say(same), same);
  assert.equal(say("Test 2, 4 mm wide"), "Test 2, 0.157 in wide");
  assert.equal(label("Longest side, mm")[0], "Longest side, in");
  assert.equal(label("7×10⁻⁵ mm³/(N·m)"), null);
  setInch(false);
});

test("a field shows inches, reads a bare number as inches, and leaves the file as written", () => {
  setInch(true);
  assert.deepEqual(shownText("25.4 mm", "mm"), { text: "1", suffix: "in" });
  assert.deepEqual(shownText("2 in", "mm"), { text: "2", suffix: "in" });
  assert.equal(parseQuantity("2", "mm").number, 50.8);
  assert.equal(parseQuantity("10 mm", "mm").number, 10);
  assert.equal(storedText("2", "mm"), "2 in");
  assert.equal(storedText("3", "N"), "3 lbf");
  assert.equal(storedText("10 mm", "mm"), "10 mm");
  assert.equal(stepped("1.2", "mm", 1), "1.3");
  assert.equal(siText("1", "mm"), "25.4");
  setInch(false);
});
