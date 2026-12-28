// node --test tests/web/study.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { axis, mapDrawing, placeLabels, quads, sweepDrawing, valueText } from "../../src/beachmark3d/web/static/study-chart.js";

const inner = { x0: 36, x1: 736, y0: 10, y1: 310 };
const flat = (label, y, k) => ({ label, k, places: [[36, y], [386, y], [736, y]] });
const apart = (a, b) => a.x1 <= b.x0 || b.x1 <= a.x0 || a.y1 <= b.y0 || b.y1 <= a.y0;

test("names on lines that run close together do not lie on each other", () => {
  const lines = ["crank pin overheats", "main bearing overheats", "motor stalls", "motor cannot start it"]
    .map((label, k) => flat(label, 150 + 9 * k, k));
  const { placed } = placeLabels(lines, inner, 250);
  assert.equal(placed.length, 4);
  placed.forEach((a, i) => placed.slice(i + 1).forEach((b) => assert.ok(apart(a.box, b.box), `${a.words} on ${b.words}`)));
});

test("an axis has round places", () => {
  assert.deepEqual(axis(6, 24, 9), [6, 8, 10, 12, 14, 16, 18, 20, 22, 24]);
  assert.equal(valueText(11.4641, "mm"), "11.5 mm");
  assert.equal(valueText(25, "degC"), "25 °C");
});

const points = [6, 12, 24].map((x, i) => ({ at: { "rod.thick": x }, results: {}, gap: i === 2 ? "cannot be made" : undefined }));
const done = {
  variable: { key: "rod.thick", label: "Rod, thickness", unit: "mm", now: 12 },
  points, range: [6, 24], search: null,
  read: {
    x: [6, 12, 24], low: [0.5, 1.2, null], gaps: [null, null, "cannot be made"],
    lines: [{ label: "Crank pin overheats", values: [0.5, 1.2, null] }],
  },
};

test("a curve leaves a gap with its reason, and the crosshair reads and moves", () => {
  const chart = sweepDrawing(done, 700, 400);
  assert.match(chart.svg, /st-gap/);
  assert.match(chart.svg, /crank pin overheats/);
  assert.deepEqual(chart.start(), { i: 1 });
  assert.deepEqual(chart.move({ i: 1 }, 5), { i: 2 });
  assert.match(chart.at({ i: 2 }).html, /cannot be made/);
  assert.match(chart.at({ i: 0 }).html, /0\.50×/);
  assert.deepEqual(chart.at({ i: 0 }).values, { "rod.thick": 6 });
});

test("a map names its regions once each and fills in from coarse to fine", () => {
  const xs = [0, 1, 2], ys = [0, 1, 2];
  const known = new Map();
  for (const x of xs) {
    for (const y of ys) {
      const reserve = 3 / (1 + x + y);
      known.set(`${x} ${y}`, { at: { a: x, b: y }, results: { "pin.wear": { reserve, title: "Pin wears" } } });
    }
  }
  assert.equal(quads(xs, ys, (i, j) => known.get(`${i} ${j}`)).length, 4);
  const side = (key) => ({ key, label: key, unit: "N", now: 1 });
  const map = mapDrawing({ variable: side("a"), up: side("b"), points: [...known.values()], xs, ys }, 700, 500);
  assert.equal(map.svg.match(/>pin wears</g).length, 1);
  assert.equal(map.svg.match(/>nothing fails</g).length, 1);
  assert.deepEqual(map.at(map.start()).values, { a: 1, b: 1 });
});
