// node --test tests/web/beside.test.mjs
import assert from "node:assert/strict";
import { before, test } from "node:test";

import { besideOutline, settle, sizesOn, within } from "../../src/beachmark3d/web/static/beside.js";
import { Features } from "../../src/beachmark3d/web/static/features.js";
import { build, ready } from "../../src/beachmark3d/web/static/solid.js";

before(() => ready());

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const at = (x, y, z) => [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z];
const rect = (x0, y0, x1, y1) => ({ op: "polygon", points: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const circle = (r, c = [0, 0]) => ({ op: "circle", r, at: c });
const extrude = (region, height, frame = I) => ({ op: "extrude", region, height, frame });
const bore = (r, c) => extrude(circle(r, c), 20, at(0, 0, -5));
/** A bar of 60 by 20 by 6 with holes of 5 and 8, 34 apart. */
const BAR = { op: "cut", of: [extrude(rect(-10, -10, 50, 10), 6), bore(2.5, [0, 0]), bore(4, [34, 0])] };
const mm = (name, value, label) => ({ name, value, label, unit: "mm" });
const found = async (shape, params) => sizesOn(new Features(await build(shape), shape), params);

test("a size is pointed at where the part shows it", async () => {
  const sizes = await found(BAR, [mm("pin_d", 5), mm("shaft_d", 8), mm("centres", 34), mm("thickness", 6), mm("length", 60)]);
  assert.deepEqual([...sizes].map(([name, { kind }]) => [name, kind]),
    [["pin_d", "round"], ["shaft_d", "round"], ["centres", "centres"], ["thickness", "span"], ["length", "span"]]);
  // Between the axes on either side of the part, and up each axis to where it leaves the part.
  const { sides } = sizes.get("centres");
  assert.deepEqual(sides.map((s) => s.from[2]).map(Math.round).sort(), [0, 6]);
  for (const { from, to, axes } of sides) {
    assert.ok(Math.abs(Math.hypot(...from.map((x, i) => x - to[i])) - 34) < 1e-6);
    assert.deepEqual(axes.map(([start]) => start), [from, to]);
  }
});

test("the axis of a raised boss is drawn on to its end", async () => {
  const raised = { op: "union", of: [extrude(rect(-10, -10, 50, 10), 6), extrude(circle(8), 20)] };
  const boss = { op: "cut", of: [raised, extrude(circle(2.5), 30, at(0, 0, -5)), bore(4, [34, 0])] };
  const spot = (await found(boss, [mm("centres", 34)])).get("centres");
  const top = spot.sides.find((s) => Math.abs(s.from[2] - 6) < 1e-6);
  const beyond = top.axes.map(([a, b]) => Math.round(Math.abs(b[2] - a[2]))).sort((a, b) => a - b);
  assert.deepEqual(beyond, [0, 14]);
});

test("a size that is not on the part, or could be two things, is left to the list", async () => {
  const sizes = await found(BAR, [mm("clearance", 0.2), mm("teeth", 12), { name: "count", value: 6, unit: "" }]);
  assert.equal(sizes.size, 0);
  const cube = extrude(rect(0, 0, 12, 12), 12);
  assert.equal((await found(cube, [mm("side", 12)])).size, 0);
  assert.equal((await found(BAR, [mm("pin_d", 5), mm("other_pin", 5)])).size, 0);
});

const apart = (a, b) => a.left + a.w <= b.left || b.left + b.w <= a.left || a.top + a.h <= b.top || b.top + b.h <= a.top;
const VIEW = { width: 700, height: 500 };

test("figures keep off each other, off what they point at and off what lies over the view", () => {
  const items = Array.from({ length: 6 }, (_, i) => ({ x: 340 + (i % 3) * 12, y: 240 + i * 6, w: 84, h: 24, away: [i % 2 ? 1 : -1, -1] }));
  const legend = { left: 0, top: 0, w: 90, h: 220 };
  const boxes = settle(items, [legend], VIEW);
  for (const [i, box] of boxes.entries()) {
    assert.ok(apart(box, legend));
    assert.ok(box.left >= 0 && box.top >= 0 && box.left + box.w <= VIEW.width && box.top + box.h <= VIEW.height);
    for (const other of boxes.slice(i + 1)) assert.ok(apart(box, other));
    for (const { x, y } of items) assert.ok(apart(box, { left: x - 2, top: y - 2, w: 4, h: 4 }));
  }
});

test("a figure stays where it was while the view turns a little", () => {
  const item = { x: 300, y: 250, w: 84, h: 24, away: [1, -1] };
  const [first] = settle([item], [], VIEW);
  const [next] = settle([{ ...item, x: 306, y: 247, away: [1, -0.6], last: first.offset }], [], VIEW);
  assert.deepEqual(next.offset, first.offset);
});

test("the bar stands under the part, and beside it where there is no room", () => {
  const part = [[200, 150], [400, 150], [400, 300], [200, 300]];
  const bar = { w: 220, h: 28 };
  assert.deepEqual(besideOutline(part, bar, [], VIEW).top, 314);
  const taken = { left: 0, top: 305, w: 700, h: 60 };
  const box = besideOutline(part, bar, [taken], VIEW);
  assert.ok(apart({ ...box, w: 220, h: 28 }, taken));
  assert.equal(within({ ...box, w: 220, h: 28 }, part), 0);
  const whole = besideOutline([[-50, -50], [750, -50], [750, 550], [-50, 550]], bar, [], VIEW);
  assert.ok(whole.top > 400 && whole.top + 28 < VIEW.height);
});
