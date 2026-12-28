// node --test tests/web/clash.test.mjs
import assert from "node:assert/strict";
import { before, test } from "node:test";

import { driveOf, findClashes, plan, watchClashes } from "../../src/beachmark3d/web/static/clash.js";
import { gapBetween, tree } from "../../src/beachmark3d/web/static/near.js";
import { build, ready } from "../../src/beachmark3d/web/static/solid.js";

before(() => ready());

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const extrude = (region, height, z = 0) => ({
  op: "extrude", region, height, frame: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z],
});
const rect = (x0, y0, x1, y1) => ({ op: "polygon", points: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const circle = (r, at = [0, 0]) => ({ op: "circle", r, at });
const still = { pos: [0, 0, 0], quat: [0, 0, 0, 1] };

/** A track of `n` steps with `pose(u)` at the share u of the cycle. */
const track = (pose, n = 72) => {
  const poses = Array.from({ length: n }, (_, i) => pose(i / n));
  return { pos: poses.map((p) => p.pos), quat: poses.map((p) => p.quat) };
};
const turning = track((u) => ({ pos: [0, 0, 0], quat: [0, 0, Math.sin(Math.PI * u), Math.cos(Math.PI * u)] }));
const held = track(() => still);
const degrees = Array.from({ length: 72 }, (_, i) => 5 * i);
const part = (name, shape, moves = held) => ({ name, solid: build(shape), rest: still, track: moves });
const search = (a, b, how) => findClashes({ parts: [a, b], pairs: [[0, 1, how]], drive: degrees });

// A bar from the middle out to x = 50, turning about z.
const bar = () => part("bar", extrude(rect(0, -5, 50, 5), 6), turning);

test("a bar that sweeps into a post: where it starts, how deep, and at which part of the turn", () => {
  const post = part("post", extrude(circle(4, [0, 40]), 16));
  const [found, ...more] = search(post, bar(), "free");
  assert.equal(more.length, 0);
  assert.equal(found.kind, "moving");
  // The bar's side reaches the post asin((5 + 4) / 40) = 13 degrees before the post's middle.
  assert.ok(Math.abs(found.at_value - 77) < 1, `at ${found.at_value}`);
  assert.ok(Math.abs(found.share - 77 / 360) < 0.003);
  assert.ok(Math.abs(found.depth_mm - 6) < 0.1, `depth ${found.depth_mm}`);
  assert.equal(found.fit_mm, 0);
  assert.ok(Math.hypot(found.world[0], found.world[1] - 40) < 6);
});

test("a thin wall that the bar passes through between two steps of the motion is found", () => {
  const wall = part("wall", extrude(rect(-0.5, 44, 0.5, 48), 6));
  const [found] = search(wall, bar(), "free");
  assert.ok(Math.abs(found.at_value - 84) < 2, `at ${found.at_value}`);
});

test("a pin that turns in its hole is left alone, and one that runs on into the eye's side is not", () => {
  const eye = part("eye", { op: "cut", of: [extrude(circle(10), 6), extrude(circle(3.9), 6)] });
  const pin = part("pin", extrude(circle(4), 12, -3), turning);
  assert.deepEqual(search(eye, pin, "joined"), []);
  // The same pin moving 3 mm to the side and back.
  const shaken = part("pin", extrude(circle(4), 12, -3),
    track((u) => ({ pos: [1.5 - 1.5 * Math.cos(2 * Math.PI * u), 0, 0], quat: still.quat })));
  const [found] = search(eye, shaken, "joined");
  assert.ok(found.depth_mm > 2, `depth ${found.depth_mm}`);
  assert.ok(found.fit_mm < 0.4);
});

test("joined parts that are drawn run into their stop are still found where they run into it", () => {
  const stop = part("stop", extrude(rect(10, 0, 20, 10), 10));
  const slides = track((u) => ({ pos: [-4 + 4 * Math.cos(2 * Math.PI * u), 0, 0], quat: still.quat }));
  const ram = { ...part("ram", extrude(rect(2, 0, 12, 10), 10), slides), rest: still };
  const [found] = search(stop, ram, "joined");
  assert.equal(found.fit_mm, 0);
  assert.ok(Math.abs(found.depth_mm - 2) < 0.05);
});

test("overlap in the drawn position is told apart from what the motion does", () => {
  const post = part("post", extrude(circle(4, [20, 0]), 16));
  assert.deepEqual(search(post, bar(), "free").map((f) => f.kind), ["drawn"]);
  assert.deepEqual(search(post, bar(), "still").map((f) => f.kind), ["fixed"]);
});

const body = (name, extra = {}) => ({ name, shape: {}, shape_complete: true, placement: still, ...extra });
const solid = { triangles: 12, watertight: true };
const solidsOf = (names) => new Map(names.map((name) => [name, solid]));

test("pairs meant to touch are left out, and parts that cannot be tested are named", () => {
  const design = {
    bodies: [body("base"), body("boss"), body("lid"), body("wheel", { gear: { teeth: 30 } }),
      body("pinion", { gear: { teeth: 15 } }), body("case", { shape_complete: false }), body("wire", { shape: null })],
    joints: [
      { name: "seat", kind: "fixed", parent: "base", child: "boss" },
      { name: "hinge", kind: "revolute", parent: "boss", child: "lid" },
      { name: "w", kind: "revolute", parent: "base", child: "wheel" },
      { name: "p", kind: "revolute", parent: "base", child: "pinion" },
    ],
    meshes: [{ part_a: "wheel", part_b: "pinion" }],
  };
  const { parts, pairs, untested, meshed } = plan(design, solidsOf(["base", "boss", "lid", "wheel", "pinion", "case"]));
  const named = pairs.map(([a, b, how]) => `${parts[a].name} ${parts[b].name} ${how}`);
  assert.ok(named.includes("base lid joined") && named.includes("boss lid joined"));
  assert.ok(named.includes("lid wheel free"));
  assert.ok(!named.some((n) => n.startsWith("base boss") || n.startsWith("wheel pinion")));
  assert.equal(meshed, 1);
  assert.deepEqual(untested, [{ part: "case", why: "incomplete" }, { part: "wire", why: "not_drawn" }]);
});

test("the drive that gives every position", () => {
  const design = { joints: [{ name: "a", kind: "revolute" }, { name: "s", kind: "prismatic", limit: [0, 20] }] };
  assert.deepEqual(driveOf(design, { drive: { joint: "a", speed: "60 rpm" } }), { joint: "a", speed: "20 rpm" });
  assert.deepEqual(driveOf(design, { drive: { joint: "s" } }).sweep, ["0 mm", "20 mm"]);
  assert.equal(driveOf(design, {}), null);
});

test("the gap between two surfaces is never more than the true one, and 0 where they meet", () => {
  const mesh = (x) => {
    const s = build(extrude(rect(x, 0, x + 10, 10), 10));
    return tree({ verts: s.positions, tris: s.index });
  };
  const rows = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  const gap = (x) => gapBetween(mesh(0), mesh(0), { pos: [x, 0, 0], rows }, 20);
  assert.ok(Math.abs(gap(13) - 3) < 1e-6);
  assert.equal(gap(9), 0);
  assert.equal(gap(10), 0);
  assert.equal(gap(100), 20);
});

/** The search of the app, with a server that answers `move` as told. */
function watched(move, patience) {
  const app = {
    state: {
      design: { joints: [{ name: "pin", kind: "revolute" }], bodies: [], meshes: [] },
      files: {}, main: "m", params: {}, loadcase: { drive: { joint: "pin" } },
    },
    solids: new Map(),
    on() {},
  };
  let asked = 0;
  globalThis.fetch = async () => ({ json: () => ((asked += 1), move(asked)) });
  watchClashes(app, { patience });
  return { app, asked: () => asked };
}

test("a search that failed is made again for the next test", async () => {
  const { app, asked } = watched(async () => {
    throw new Error("no");
  });
  assert.deepEqual(await app.clashes(), { failed: true });
  assert.deepEqual(await app.clashes(), { failed: true });
  assert.equal(asked(), 2);
});

test("a search that nothing answers is given up, and made again", async () => {
  const { app, asked } = watched(() => new Promise(() => {}), 30);
  assert.deepEqual(await app.clashes(), { failed: true });
  await app.clashes();
  assert.equal(asked(), 2);
});

test("a pair that takes too long is named, not taken for clear", () => {
  const post = part("post", extrude(circle(4, [0, 40]), 16));
  const found = findClashes({ parts: [post, bar()], pairs: [[0, 1, "free"]], drive: degrees, limit: -1 });
  assert.deepEqual([...found], []);
  assert.deepEqual(found.slow, [["post", "bar"]]);
});
