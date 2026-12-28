// node --test tests/web/features.test.mjs
import assert from "node:assert/strict";
import { before, test } from "node:test";

import { Features, bestCircle, circleOf } from "../../src/beachmark3d/web/static/features.js";
import { build, ready } from "../../src/beachmark3d/web/static/solid.js";

before(() => ready());

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const at = (x, y, z) => [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z];
const rect = (x0, y0, x1, y1) => ({ op: "polygon", points: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const circle = (r, c = [0, 0]) => ({ op: "circle", r, at: c });
const extrude = (region, height, frame = I) => ({ op: "extrude", region, height, frame });
/** A plate of 40 by 20 by 6 with a hole of 5 at (10, 10) and a boss of 8 on it at (30, 10). */
const PLATE = {
  op: "union", of: [
    { op: "cut", of: [extrude(rect(0, 0, 40, 20), 6), extrude(circle(2.5, [10, 10]), 8, at(0, 0, -1))] },
    extrude(circle(4, [30, 10]), 9, at(0, 0, 5)),
  ],
};

const near = (a, b, tolerance = 1e-3) => assert.ok(Math.abs(a - b) <= tolerance, `got ${a}, expected ${b}`);
const faces = (features) => {
  const all = new Set();
  for (let t = 0; t < features.mesh.count; t++) all.add(features.faceAt(t));
  return [...all];
};

test("holes and bosses are found with the design's own sizes", async () => {
  const round = faces(new Features(await build(PLATE), PLATE)).filter((f) => f.kind === "round");
  const hole = round.find((f) => f.hole);
  const boss = round.find((f) => !f.hole);
  assert.equal(round.length, 2);
  assert.equal(hole.r, 2.5);
  near(Math.abs(hole.to - hole.from), 6);
  assert.equal(boss.r, 4);
  near(Math.abs(boss.to - boss.from), 8); // the part of it that stands out of the plate
  assert.ok(hole.exact && boss.exact && hole.turn > 6.2);
});

test("without the design the same faces are found from the triangles, and say so", async () => {
  const round = faces(new Features(await build(PLATE))).filter((f) => f.kind === "round");
  assert.equal(round.length, 2);
  near(round.find((f) => f.hole).r, 2.5, 5e-3);
  assert.ok(round.every((f) => !f.exact));
});

test("a block has flat faces, straight edges and eight corners, and nothing round", async () => {
  const block = extrude(rect(0, 0, 30, 20), 10);
  const features = new Features(await build(block), block);
  assert.deepEqual([...new Set(faces(features).map((f) => f.kind))], ["flat"]);
  assert.equal(features.flats.length, 6);
  near(features.flats[0].area, 600);
  assert.equal(features.edges.filter((e) => e.kind === "line").length, 12);
  assert.equal(features.corners.length, 8);
});

test("the rim of a hole is a circle that knows its hole", async () => {
  const features = new Features(await build(PLATE), PLATE);
  const rims = features.edges.filter((e) => e.kind === "circle" && e.r === 2.5);
  assert.equal(rims.length, 2);
  const face = features.behind(rims[0]);
  assert.ok(face.hole);
  near(Math.abs(face.to - face.from), 6);
  assert.equal(features.stated.length, 2);
});

test("a polygon with few sides is not taken for a circle", async () => {
  const hex = extrude({ op: "polygon", points: Array.from({ length: 6 }, (_, i) => [10 * Math.cos((i * Math.PI) / 3), 10 * Math.sin((i * Math.PI) / 3)]) }, 5);
  const features = new Features(await build(hex), hex);
  assert.deepEqual([...new Set(faces(features).map((f) => f.kind))], ["flat"]);
  assert.ok(features.edges.every((e) => e.kind === "line"));
});

test("a circle through points", () => {
  const on = (a) => [3 + 5 * Math.cos(a), -2 + 5 * Math.sin(a)];
  const exact = circleOf(on(0.1), on(1.3), on(4));
  near(exact.x, 3, 1e-9);
  near(exact.r, 5, 1e-9);
  const best = bestCircle([0, 0.4, 1, 1.7, 2.2].map(on));
  near(best.y, -2, 1e-9);
  near(best.r, 5, 1e-9);
  assert.equal(circleOf([0, 0], [1, 1], [2, 2]), null);
});
