import assert from "node:assert/strict";
import { test } from "node:test";

import { openAt, shiftAt, stagesOf } from "../../src/beachmark3d/web/static/explode.js";

// A base, a shaft in it, two copies of a wheel on the shaft.
const shifts = new Map([["base", [0, 0, 0]], ["shaft", [0, 0, 10]], ["wheel[1]", [0, 0, 30]], ["wheel[2]", [0, 0, 40]]]);
const joints = [
  { parent: "world", child: "base" }, { parent: "base", child: "shaft" },
  { parent: "shaft", child: "wheel[1]" }, { parent: "shaft", child: "wheel[2]" },
];
const stages = stagesOf(shifts, joints);

test("wholly apart is where the layout says, together is nowhere", () => {
  for (const [name, by] of shifts) {
    assert.deepEqual(shiftAt(stages, name, 1), by);
    assert.deepEqual(shiftAt(stages, name, 0), [0, 0, 0]);
  }
});

test("what went on last comes off first, copies go together, and a part takes along what it holds", () => {
  const early = (name) => shiftAt(stages, name, 0.2)[2];
  assert.equal(early("shaft"), 0);
  assert.ok(early("wheel[1]") > 0);
  assert.equal(early("wheel[2]") / early("wheel[1]"), 30 / 20);
  const late = (name) => shiftAt(stages, name, 0.7)[2];
  assert.ok(late("shaft") > 0 && late("shaft") < 10);
  assert.ok(Math.abs(late("wheel[1]") - 20 - late("shaft")) < 1e-9);
});

test("the film starts and ends together and is apart in between", () => {
  assert.deepEqual([openAt(0), openAt(0.54), openAt(0.999)], [0, 1, 0]);
});
