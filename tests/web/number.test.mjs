import assert from "node:assert/strict";
import { test } from "node:test";

import { parseQuantity, stepped, storedText, unitDims } from "../../src/beachmark3d/web/static/setup-fields.js";

test("a number field takes sums and any unit that fits", () => {
  const cases = [
    ["5+3", "mm", 8], ["2*12.5", "mm", 25], ["1 in + 5", "mm", 30.4], ["(2 + 3) * 4 mm", "mm", 20],
    ["10 mm / 4", "mm", 2.5], ["10 mm / 2 mm", "", 5], ["-2 - 3", "N", -5], ["1 kN + 5", "N", 1005],
    ["2*3 N*m", "N*m", 6], ["0.5 in", "mm", 12.7], ["1 h - 30 min", "h", 0.5], ["35%", "", 0.35],
    ["3/8 in", "mm", 9.525], ["1 in + 3/8 in", "mm", 34.925],
    ["77 degF", "degC", 25], ["20+5", "degC", 25], ["2 rev/s", "rpm", 120],
  ];
  for (const [text, unit, number] of cases) {
    assert.deepEqual(parseQuantity(text, unit), { kind: "number", number, unit }, text);
  }
});

test("what cannot be read says why", () => {
  const cases = [
    ["2 mm * 3 mm", "mm", /cannot be multiplied/], ["5 N + 2", "mm", /like mm/], ["12,5", "mm", /Write 12\.5/],
    ["5+", "mm", /Cannot read/], ["(5+2", "mm", /bracket/], ["100+20 x", "N", /not a unit/], ["1/0", "", /zero/],
  ];
  for (const [text, unit, message] of cases) assert.match(parseQuantity(text, unit).message, message, text);
});

test("servo makers write torque and speed their own way", () => {
  // The torque of 1 kg on an arm of 1 cm is 0.0980665 N m.
  assert.deepEqual(unitDims("kg*cm"), unitDims("N*m"));
  assert.equal(parseQuantity("1 N*m", "kg*cm").number, 10.1972);
  assert.equal(storedText("11 kg·cm", "N*m"), "11 kg*cm");
  assert.equal(storedText("150 oz*in", "kg*cm"), "150 oz*in");
  assert.equal(storedText("0.16", "s/60 deg"), "0.16 s/60 deg");
  assert.equal(storedText("0.16 s/60°", "s/60 deg"), "0.16 s/60 deg");
  // 60 degrees in 0.2 s is 50 revolutions a minute.
  assert.equal(storedText("50 rpm", "s/60 deg"), "0.2 s/60 deg");
  assert.equal(storedText("0.2 s/60 deg", "rpm"), "0.2 s/60 deg");
  assert.equal(parseQuantity("0.2 s/60 deg", "rpm").number, 50);
});

test("a sum is stored as its result, one number with its unit as written", () => {
  assert.equal(storedText("100+20", "N"), "120 N");
  assert.equal(storedText("2 cm", "mm"), "2 cm");
  assert.equal(storedText("2*12.5", ""), "25");
});

test("an arrow steps in the second figure", () => {
  const cases = [["100", 1, "110"], ["45.6", 1, "46.6"], ["1.8", 1, "1.9"], ["1.8", -1, "1.7"],
    ["100", 10, "200"], ["100", 0.1, "101"], ["0", 1, "0.1"], ["25 (15 to 35)", 1, "26 (15 to 35)"],
    ["5+3", 1, "8.1"], ["12 in", 1, "13 in"]];
  for (const [text, by, next] of cases) assert.equal(stepped(text, "mm", by), next, `${text} ${by}`);
  assert.equal(stepped("5", "mm", 1, 0.5), "5.5");
  assert.equal(stepped("rod", "mm", 1), "rod");
});
