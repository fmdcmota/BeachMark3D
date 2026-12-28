// node --test tests/web/measure.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { alone, asText, between, figure, joined } from "../../src/beachmark3d/web/static/measure.js";

const point = (...at) => ({ type: "point", at });
const plane = (at, way) => ({ type: "plane", at, way });
const axis = (at, way, r, more = {}) => ({ type: "axis", at, way, r, turn: 2 * Math.PI, hole: true, part: "plate",
  ends: [-3, 3].map((k) => at.map((x, i) => x + k * way[i])), ...more });
const line = (a, b) => {
  const long = Math.hypot(...b.map((x, i) => x - a[i]));
  return { type: "line", ends: [a, b], at: a.map((x, i) => (x + b[i]) / 2), way: b.map((x, i) => (x - a[i]) / long) };
};
const Z = [0, 0, 1];
const rows = (found) => Object.fromEntries(found.rows.map((r) => [r.name, Number(r.value.toFixed(6))]));

test("two holes side by side: between their axes, and the wall that is left", () => {
  const found = between(axis([0, 0, 0], Z, 2), axis([10, 0, 4], Z, 3));
  assert.deepEqual(rows(found), { "Between axes": 10, "Wall between": 5 });
  assert.deepEqual(found.line, [[0, 0, 0], [10, 0, 0]]); // square to the axes, not aslant
  assert.ok(found.exact);
});

test("holes of two parts have a gap between them, not a wall", () => {
  assert.deepEqual(rows(between(axis([0, 0, 0], Z, 2), axis([10, 0, 0], Z, 3, { part: "rod" }))), { "Between axes": 10, Gap: 5 });
});

test("a pin in its hole: the play on the diameter", () => {
  const found = between(axis([0, 0, 0], Z, 3.1), axis([0, 0, 2], Z, 3, { hole: false }));
  assert.deepEqual(rows(found), { "Between axes": 0, "Play on the diameter": 0.2 });
});

test("axes that cross or pass at an angle", () => {
  const found = between(axis([0, 0, 0], Z, 1), axis([0, 7, 3], [1, 0, 0], 1));
  assert.deepEqual(rows(found), { Angle: 90, "Axes pass at": 7 });
});

test("faces: the distance when they are parallel, otherwise the angle", () => {
  assert.deepEqual(rows(between(plane([0, 0, 0], Z), plane([5, 5, 12], [0, 0, -1]))), { Distance: 12 });
  const steep = Math.PI / 6;
  assert.deepEqual(rows(between(plane([0, 0, 0], Z), plane([0, 0, 0], [0, Math.sin(steep), Math.cos(steep)]))), { Angle: 30 });
});

test("a hole beside a face, whichever of the two is picked first", () => {
  const [hole, side] = [axis([0, 8, 0], Z, 2), { ...plane([3, 0, 3], [0, -1, 0]), part: "plate" }];
  assert.deepEqual(rows(between(hole, side)), { "Axis to face": 8, "Wall left": 6 });
  assert.deepEqual(rows(between(side, hole)), rows(between(hole, side)));
  assert.deepEqual(between(side, hole).line, [...between(hole, side).line].reverse());
});

test("points, edges and balls", () => {
  assert.deepEqual(rows(between(point(0, 0, 0), point(3, 4, 0))), { Distance: 5, "Along X": 3, "Along Y": 4, "Along Z": 0 });
  assert.deepEqual(rows(between(point(0, 0, 0), point(0, 4, 0))), { Distance: 4 });
  assert.deepEqual(rows(between(line([0, 0, 0], [10, 0, 0]), point(20, 6, 0))), { Distance: 6 });
  assert.deepEqual(rows(between(line([0, 0, 0], [10, 0, 0]), line([0, 2, 0], [4, 2, 0]))), { Distance: 2 });
  assert.deepEqual(rows(between({ type: "ball", at: [0, 0, 9], r: 2 }, plane([0, 0, 0], Z))), { Distance: 9 });
});

test("one thing by itself", () => {
  assert.deepEqual([alone(axis([0, 0, 0], Z, 2.5)).title, rows(alone(axis([0, 0, 0], Z, 2.5)))], ["Hole", { Diameter: 5, Depth: 6 }]);
  assert.deepEqual(rows(alone(axis([0, 0, 0], Z, 2.5, { turn: 1.5 }))), { Radius: 2.5, Length: 6 });
  assert.deepEqual(rows(alone(line([0, 0, 0], [0, 3, 4]))), { Length: 5 });
  assert.equal(alone(plane([0, 0, 0], Z)).title, "Flat face");
});

test("what comes from the triangles is given coarser and says so", () => {
  const found = between({ ...axis([0, 0, 0], Z, 2), exact: false }, axis([10.00449, 0, 0], Z, 3));
  assert.equal(found.exact, false);
  assert.equal(figure(10.00449, true), "10.004");
  assert.equal(figure(10.00449, false), "10");
  assert.equal(figure(-0.0001), "0");
  const text = asText([{ label: "hole of plate" }, { label: "hole of rod" }], found);
  assert.equal(text, "hole of plate to hole of rod\nBetween axes: 10 mm\nWall between: 5 mm\nFrom the drawn triangles");
});

test("the pieces of an edge are joined into one line", () => {
  const [a, b, c, d] = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]];
  const [ring] = joined([[a, b], [c, d], [c, b], [d, a]]);
  assert.equal(ring.length, 5);
  assert.deepEqual(ring[0], ring.at(-1));
  assert.equal(joined([[a, b], [c, d]]).length, 2);
});
