// node --test tests/web/viewer.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { crosses, explodeShifts } from "../../src/beachmark3d/web/static/marks.js";
import { finishOf, roughen } from "../../src/beachmark3d/web/static/material.js";
import { FACES, directionOf, faceMatrix } from "../../src/beachmark3d/web/static/viewcube.js";

const box = (x, y, z, dx, dy, dz) => ({ min: [x, y, z], max: [x + dx, y + dy, z + dz] });
const moved = ({ min, max }, by) => ({ min: min.map((v, k) => v + by[k]), max: max.map((v, k) => v + by[k]) });
const clear = (a, b) => [0, 1, 2].some((k) => a.min[k] >= b.max[k] || a.max[k] <= b.min[k]);

test("every part of an exploded view stands clear of the others, the ground part stays", () => {
  const boxes = new Map([
    ["frame", box(0, 0, 0, 100, 40, 30)],
    ["shaft", box(20, 15, 5, 10, 10, 40)],
    ["lever", box(20, 15, 20, 50, 10, 5)],
    ["slide", box(60, 10, 30, 20, 20, 10)],
  ]);
  const joints = [
    { parent: "world", child: "frame", pos: [0, 0, 0], axis: [0, 0, 1] },
    { parent: "frame", child: "shaft", pos: [25, 20, 5], axis: [0, 0, 1] },
    { parent: "shaft", child: "lever", pos: [25, 20, 22], axis: [0, 0, 1] },
    { parent: "frame", child: "slide", pos: [60, 20, 30], axis: [1, 0, 0] },
    { parent: "lever", child: "slide", pos: [70, 20, 30], axis: [0, 0, 1], closure: true },
  ];
  const shifts = explodeShifts(boxes, joints, 5);
  assert.deepEqual(shifts.get("frame"), [0, 0, 0]);
  const after = [...boxes].map(([name, b]) => moved(b, shifts.get(name)));
  for (let i = 0; i < after.length; i++) {
    for (let j = i + 1; j < after.length; j++) assert.ok(clear(after[i], after[j]), `parts ${i} and ${j} meet`);
  }
  // Each goes along its own axis, and a part further out goes further.
  assert.deepEqual(shifts.get("shaft").slice(0, 2), [0, 0]);
  assert.ok(shifts.get("lever")[2] > shifts.get("shaft")[2]);
  assert.deepEqual(shifts.get("slide").slice(1), [0, 0]);
});

test("the view cube looks along faces, edges and corners, the same from either face", () => {
  const face = (name) => FACES.find((f) => f[0] === name);
  assert.deepEqual(directionOf(face("Front"), 0, 0), [0, -1, 0]);
  assert.deepEqual(directionOf(face("Front"), 0, 1), directionOf(face("Top"), 0, -1));
  assert.deepEqual(directionOf(face("Front"), 1, 1), directionOf(face("Right"), -1, 1));
  assert.equal(FACES.length, 6);
  for (const [, out, right, up] of FACES) {
    // right, up and out turn the same way on every face, so no name reads mirrored
    const cross = [
      up[1] * out[2] - up[2] * out[1], up[2] * out[0] - up[0] * out[2], up[0] * out[1] - up[1] * out[0],
    ];
    assert.deepEqual(cross.map((x) => x + 0), right.map((x) => x + 0));
  }
});

test("seen from above, the top face of the view cube lies flat on the screen", () => {
  const view = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]; // a camera that looks down z
  assert.equal(faceMatrix(FACES[0], view, 50), "matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,0,25,1)");
});

test("parts look like what they are made of, and a stated colour wins", () => {
  assert.equal(finishOf({ material: "mild steel" }).metalness, 1);
  assert.equal(finishOf({ material: "aluminium 6061" }).name, "aluminium");
  assert.equal(finishOf({ material: "brass" }).name, "brass");
  assert.equal(finishOf({ material: "TPU" }).name, "rubber");
  assert.equal(finishOf({ material: "PLA" }).metalness, 0);
  assert.equal(finishOf({ material: "PLA", color: "#123456" }).color, "#123456");
});

test("a fracture face is roughened inside its outline only", () => {
  // A square cut face in the plane x = 0, as two triangles.
  const corners = [[0, 0, 0], [0, 10, 0], [0, 10, 10], [0, 0, 10]];
  const solid = {
    positions: Float32Array.from(corners.flat()),
    normals: Float32Array.from(corners.flatMap(() => [1, 0, 0])),
    cut: Float32Array.from([1, 1, 1, 1]),
    index: Uint32Array.from([0, 1, 2, 0, 2, 3]),
  };
  const rough = roughen(solid, [1, 0, 0], 1);
  assert.ok(rough.index.length > solid.index.length);
  let deepest = 0;
  for (let i = 0; i < rough.positions.length; i += 3) {
    const [x, y, z] = rough.positions.subarray(i, i + 3);
    deepest = Math.max(deepest, Math.abs(x));
    if (y === 0 || y === 10 || z === 0 || z === 10) assert.equal(x, 0, "the outline moved");
  }
  assert.ok(deepest > 0.1 && deepest <= 1);
});

test("a line is known to run through a label, or to pass by it", () => {
  const box = [10, 10, 50, 26];
  assert.ok(crosses([0, 0, 60, 40], ...box));
  assert.ok(crosses([20, 15, 25, 18], ...box), "from inside");
  assert.ok(!crosses([0, 30, 60, 30], ...box), "under it");
  assert.ok(!crosses([0, 0, 5, 5], ...box), "ends before it");
});
