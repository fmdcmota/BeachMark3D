// The smallest gap between parts over a cycle, against hand sums.
//   node --test tests/web/gap.test.mjs
import assert from "node:assert/strict";
import { before, test } from "node:test";

import { search, words } from "../../src/beachmark3d/web/static/gap.js";
import { triangles } from "../../src/beachmark3d/web/static/near.js";
import { build, ready } from "../../src/beachmark3d/web/static/solid.js";

before(() => ready());

test("two triangles: side by side, one over the other, and through each other", () => {
  const flat = [[0, 0, 0], [10, 0, 0], [0, 10, 0]];
  assert.equal(triangles(flat, [[13, 0, 0], [20, 0, 0], [13, 5, 0]]).gap, 3);
  assert.equal(triangles(flat, [[2, 2, 4], [3, 2, 9], [2, 3, 9]]).gap, 4);
  assert.equal(triangles(flat, [[2, 2, -1], [3, 2, 5], [2, 3, 5]]).gap, 0);
});

const extrude = (region, height) => ({ op: "extrude", region, height, frame: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0] });
const rect = (x0, y0, x1, y1) => ({ op: "polygon", points: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const STEPS = 360;
const turning = (pose) => {
  const poses = Array.from({ length: STEPS }, (_, i) => pose((i + 0.5) / STEPS));
  return { pos: poses.map(() => [0, 0, 0]), quat: poses };
};
const held = turning(() => [0, 0, 0, 1]);
const part = (name, shape, track) => ({ name, solid: build(shape), track });
const run = (parts, pairs) => {
  const going = search({ parts, pairs });
  let next = going.next();
  while (!next.done) next = going.next();
  return next.value;
};

test("an arm that goes round passes 3 mm from a wall, a quarter of a turn on", () => {
  // The arm reaches x = 40 along +x, 4 wide: its far corners are at sqrt(40² + 2²) = 40.05 from the
  // axis. The wall's near face is at y = 43, so the corner comes within 43 - 40.05 = 2.95 mm.
  const arm = part("arm", extrude(rect(0, -2, 40, 2), 5),
    turning((u) => [0, 0, Math.sin(Math.PI * u), Math.cos(Math.PI * u)]));
  const wall = part("wall", extrude(rect(-10, 43, 10, 48), 5), held);
  const found = run([wall, arm], [[0, 1, "free"]]);
  assert.ok(Math.abs(found.gap - (43 - Math.hypot(40, 2))) < 0.01, `${found.gap}`);
  const degrees = ((found.step + 0.5) / STEPS) * 360;
  assert.ok(Math.abs(degrees - (90 + Math.atan2(2, 40) * 57.2958)) < 1.5, `${degrees}`);
  assert.match(words(found, degrees, "deg"), /^Arm passes 3\.0 mm from wall at 9[0-9] degrees\.$/);
  // Joined parts are left out.
  assert.equal(run([wall, arm], [[0, 1, "joined"]]).gap, null);
});

test("what runs into another part is said to, and has no gap", () => {
  const arm = part("arm", extrude(rect(0, -2, 40, 2), 5),
    turning((u) => [0, 0, Math.sin(Math.PI * u), Math.cos(Math.PI * u)]));
  const wall = part("wall", extrude(rect(-10, 30, 10, 48), 5), held);
  const found = run([wall, arm], [[0, 1, "free"]]);
  assert.equal(found.gap, null);
  assert.deepEqual(found.touching, [["wall", "arm"]]);
});
