// node --test tests/web/planned.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { plannedLoads } from "../../src/beachmark3d/web/static/planned.js";

const half = Math.SQRT1_2;
const design = {
  bodies: [
    {
      name: "arm",
      placement: { pos: [0, 0, 5], quat: [0, 0, 0, 1] },
      frames: [{ name: "tip", pos: [10, 0, 0], quat: [0, 0, 0, 1] }],
    },
  ],
};
// Four steps of a turn about z.
const motion = {
  bodies: {
    arm: {
      pos: [[0, 0, 5], [0, 0, 5], [0, 0, 5], [0, 0, 5]],
      quat: [[0, 0, 0, 1], [0, 0, half, half], [0, 0, 1, 0], [0, 0, -half, half]],
    },
  },
};
const near = (a, b) => a.forEach((x, i) => assert.ok(Math.abs(x - b[i]) < 1e-9, `${a} is not ${b}`));
const plan = (load, moving = motion) => plannedLoads(design, { load: [{ body: "arm", ...load }] }, moving);

test("a load against the motion points back along the path", () => {
  const [{ at, force }] = plan({ at: "tip", force: "2 kN +/- 10%", direction: "against_motion" });
  near(at[1], [0, 10, 5]);
  near(force[0], [0, -2000, 0]); // the tip starts at +x and moves along +y
  near(force[1], [2000, 0, 0]);
});

test("directions of the world stay, and directions of the part turn with it", () => {
  near(plan({ at: ["1 cm", "0 mm", "0 mm"], force: "3 N", direction: [0, 0, -2] })[0].force[1], [0, 0, -3]);
  near(plan({ at: "tip", force: "3 N", direction: { part: [1, 0, 0] } })[0].force[1], [0, 3, 0]);
});

test("a load that is not fully stated is left out, or has no arrow yet", () => {
  assert.deepEqual(plan({ at: "tip", direction: "against_motion" }), []);
  assert.deepEqual(plan({ at: "nowhere", force: "3 N" }), []);
  near(plan({ at: "tip", force: "3 N" })[0].force[0], [0, 0, 0]);
  near(plan({ at: "tip", force: "3 N", direction: "against_motion" }, null)[0].force[0], [0, 0, 0]);
});

test("a load that changes through the cycle has its size at each step", () => {
  // Steps are at 1/8, 3/8, 5/8 and 7/8 of the cycle; the load rises to half way and then stops.
  const schedule = [[0, 0], [0.5, 1], [0.5, 0]];
  const [{ force }] = plan({ at: "tip", force: "200 N", direction: [0, 0, -1], schedule });
  force.forEach((f, i) => near(f, [0, 0, [-50, -150, 0, 0][i]]));
});
