// node --test tests/web/study.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { axis, barsDrawing, HOLDS, mapDrawing, placeLabels, sweepDrawing, valueText } from "../../src/beachmark3d/web/static/study-chart.js";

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

test("a map has a cell for each place tested, names each region once and names its lines", () => {
  const xs = [0, 1, 2], ys = [0, 1, 2];
  const known = [];
  for (const x of xs) {
    for (const y of ys) {
      const reserve = 3 / (1 + x + y);
      known.push({ at: { a: x, b: y }, results: { "pin.wear": { reserve, title: "Pin wears" } } });
    }
  }
  const side = (key) => ({ key, label: key, unit: "N", now: 1 });
  const map = mapDrawing({ variable: side("a"), up: side("b"), points: known, xs, ys, chosen: { a: 2, b: 2 } }, 700, 500);
  assert.equal(map.svg.match(/class="st-cell"/g).length, 9);
  assert.equal(map.svg.match(/>pin wears</g).length, 1);
  assert.equal(map.svg.match(new RegExp(`>${HOLDS}<`, "g")).length, 1);
  assert.doesNotMatch(map.svg, /nothing fails/);
  for (const line of ["1× is passed", "1.5× is passed"]) assert.match(map.svg, new RegExp(line));
  assert.match(map.svg, /st-chosen/);
  assert.deepEqual(map.at(map.start()).values, { a: 1, b: 1 });
  assert.deepEqual(map.at({ px: 699, py: 27 }).values, { a: 2, b: 2 });
});

test("materials stand side by side, and one that cannot be worked out has no bar", () => {
  const rows = [
    { material: "PETG", now: true, reserve: 0.8, by: "Pin wears", more: 0, missed: [], note: "" },
    { material: "POM", now: false, reserve: null, by: "", more: 0, missed: [], note: "nothing could be assessed" },
  ];
  const chart = barsDrawing({ rows }, 700, 200);
  assert.match(chart.svg, />PETG</);
  assert.match(chart.svg, /nothing could be assessed/);
  assert.deepEqual(chart.at(chart.move(chart.start(), 0, -1)).values, { material: "POM" });
});

test("a map does not say that all holds where parts run into each other", () => {
  const xs = [0, 1], ys = [0, 1];
  const points = xs.flatMap((x) => ys.map((y) => ({ at: { a: x, b: y }, results: { "pin.wear": { reserve: 2, title: "Pin wears" } } })));
  const side = (key) => ({ key, label: key, unit: "N", now: 0 });
  const map = mapDrawing({ variable: side("a"), up: side("b"), points, xs, ys, hit: [{}] }, 700, 400);
  assert.doesNotMatch(map.svg, new RegExp(HOLDS));
  assert.match(map.svg, />parts run into each other</);
  assert.doesNotMatch(map.svg, /class="st-hit"/); // every cell: the name says it
  const some = mapDrawing({ variable: side("a"), up: side("b"), points, xs, ys, hit: [{ a: 1 }] }, 700, 400);
  assert.equal(some.svg.match(/class="st-hit"/g).length, 2);
});
