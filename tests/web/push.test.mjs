// Clicking where a load pushes: what is taken from a click, what is written, and what takes it back.
//   node --test tests/web/push.test.mjs
import assert from "node:assert/strict";
import { before, test } from "node:test";

import { Features } from "../../src/beachmark3d/web/static/features.js";
import { STILL_WORDS, plannedLoads, standsStill } from "../../src/beachmark3d/web/static/planned.js";
import { directionOf, inPart, mountPush, pinEnd, pickedPlace, placedLoad } from "../../src/beachmark3d/web/static/push.js";
import { build, ready } from "../../src/beachmark3d/web/static/solid.js";
import { createApp } from "../../src/beachmark3d/web/static/store.js";
import * as T from "../../src/beachmark3d/web/static/vendor/three.js";

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const rect = (x0, y0, x1, y1) => ({ op: "polygon", points: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const circle = (r, at) => ({ op: "circle", r, at });
const extrude = (region, height, z = 0) => ({ op: "extrude", region, height, frame: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z] });
/** The rocker of the STEP linkage: 40 between its holes, round ends of radius 6, 5 thick. */
const ROCKER = {
  op: "cut", of: [
    { op: "union", of: [extrude(rect(0, -6, 40, 6), 5), extrude(circle(6, [0, 0]), 5), extrude(circle(6, [40, 0]), 5)] },
    extrude(circle(2.1, [0, 0]), 7, -1), extrude(circle(2.1, [40, 0]), 7, -1),
  ],
};
let solid;
let mesh;
before(async () => {
  await ready();
  solid = await build(ROCKER);
  const geometry = new T.BufferGeometry();
  geometry.setAttribute("position", new T.Float32BufferAttribute(solid.positions, 3));
  geometry.setIndex([...solid.index]);
  mesh = new T.Mesh(geometry, new T.MeshBasicMaterial({ side: T.DoubleSide }));
});

/** Where a ray in the part's axes meets the rocker: the triangle and the point. */
function met(from, way) {
  const ray = new T.Raycaster(new T.Vector3(...from), new T.Vector3(...way).normalize());
  const [hit] = ray.intersectObject(mesh);
  return [hit.faceIndex, hit.point.toArray()];
}

const near = (got, want, tolerance = 0.01) => got.forEach((v, k) =>
  assert.ok(Math.abs(v - want[k]) <= tolerance, `got [${got}], expected [${want}]`));

// The rocker as drawn: its pivot at (60, 0, 5), its own x towards (-0.10065, 0.99492, 0).
const drawn = new T.Matrix4().makeRotationZ(Math.atan2(0.99492, -0.10065)).setPosition(60, 0, 5);
const world = (p, matrix) => new T.Vector3(...p).applyMatrix4(matrix).toArray();

const TABLE = [
  // from, along the ray; the place; the direction into it
  { meant: "the tip", ray: [[60, 0, 2.5], [-1, 0, 0]], at: [46, 0, 2.5], into: [-1, 0, 0], snapped: false },
  { meant: "inside the far hole", ray: [[40, 0, 1.3], [0.3, 1, 0]], at: [40, 0, 2.5], snapped: true },
  { meant: "inside the near hole", ray: [[0, 0, 4], [-1, -0.4, 0]], at: [0, 0, 2.5], snapped: true },
];

test("the tip is taken where it is clicked, a hole by the middle of its axis, at any moment and exploded", () => {
  near(world([46, 0, 2.5], drawn), [55.37, 45.766, 7.5]); // as in the drawing
  near(world([40, 0, 2.5], drawn), [55.974, 39.797, 7.5]);
  const poses = {
    "as drawn": drawn,
    "a quarter of the cycle on": new T.Matrix4().makeRotationZ(2.3).setPosition(60, 0, 5),
    exploded: new T.Matrix4().makeTranslation(12, -7, 40).multiply(drawn),
  };
  // Both with the shape of the design and with the triangles only, as from a STEP file.
  for (const shape of [ROCKER, null]) {
    const features = new Features(solid, shape);
    for (const { meant, ray, at, into, snapped } of TABLE) {
      const [t, point] = met(...ray);
      for (const [when, matrix] of Object.entries(poses)) {
        const place = pickedPlace(features, t, inPart(matrix, world(point, matrix)));
        near(place.at, at);
        assert.equal(place.snapped, snapped, `${meant}, ${when}`);
        if (into) near(directionOf("into", place.normal).part, into);
        assert.equal(placedLoad({}, "rocker", place).direction, undefined, meant); // the way stays to be said
      }
    }
  }
});

test("a flat face is pushed into, where it was clicked, rounded to 0.1 mm", () => {
  const [t, point] = met([17.04, 2.96, 20], [0, 0, -1]);
  const load = placedLoad({ name: "load 1", force: "5 N" }, "rocker", pickedPlace(new Features(solid, ROCKER), t, point));
  assert.deepEqual(load, { name: "load 1", force: "5 N", body: "rocker", at: ["17 mm", "3 mm", "5 mm"] });
});

test("a way that was chosen stays, but not one into a face that was clicked before", () => {
  const place = { at: [1, 2, 3], normal: [1, 0, 0], snapped: false };
  assert.deepEqual(placedLoad({ direction: [0, 0, -1] }, "rocker", place).direction, [0, 0, -1]);
  assert.equal(placedLoad({ direction: { part: [0, 1, 0] } }, "rocker", place).direction, undefined);
});

test("the flat end of a pin stands for its axis, and the part that turns on it can be chosen", async () => {
  const pin = await build({ op: "union", of: [extrude(circle(2, [0, 0]), 10)] });
  const features = new Features(pin, null);
  const geometry = new T.BufferGeometry();
  geometry.setAttribute("position", new T.Float32BufferAttribute(pin.positions, 3));
  geometry.setIndex([...pin.index]);
  const ray = new T.Raycaster(new T.Vector3(0.7, 0.4, 30), new T.Vector3(0, 0, -1));
  const [hit] = ray.intersectObject(new T.Mesh(geometry, new T.MeshBasicMaterial({ side: T.DoubleSide })));
  const at = (x, y, z) => ({ pos: [x, y, z], quat: [0, 0, 0, 1] });
  const design = {
    bodies: [{ name: "pin", placement: at(50, 0, 0) }, { name: "lever", placement: at(10, 0, 2) }],
    joints: [{ parent: "lever", child: "pin", ...at(50, 0, 4) }],
  };
  assert.deepEqual(pinEnd(design, "pin", features, hit.faceIndex), { at: [0, 0, 10], others: [{ name: "lever", at: [40, 0, 8] }] });
  design.joints[0].pos = [60, 0, 4]; // a joint about another line
  assert.equal(pinEnd(design, "pin", features, hit.faceIndex), null);
});

test("no size of a force is made up", () => {
  const load = placedLoad({ name: "load 1" }, "rocker", { at: [1, 2, 3], normal: [1, 0, 0], snapped: false });
  assert.equal(load.force, undefined);
  assert.equal(load.moment, undefined);
});

const BODY = { name: "rocker", frames: [], placement: { pos: [60, 0, 5], quat: [0, 0, 0, 1] } };
const turning = () => {
  const angles = Array.from({ length: 24 }, (_, i) => 0.5 * Math.sin((2 * Math.PI * i) / 24));
  return { drive: { joint: "crank" }, bodies: { rocker: {
    pos: angles.map(() => [60, 0, 5]), quat: angles.map((a) => [0, 0, Math.sin(a / 2), Math.cos(a / 2)]),
  } } };
};

test("a place on the pivot is said to stand still, before any test", () => {
  const design = { bodies: [BODY] };
  const load = (x, direction = "against_motion") => ({ body: "rocker", at: [`${x} mm`, "0 mm", "2.5 mm"], direction });
  assert.equal(standsStill(design, turning(), load(0)), true);
  assert.equal(standsStill(design, turning(), load(40)), false);
  assert.equal(standsStill(design, turning(), load(0, [0, 0, -1])), false);
  assert.equal(standsStill(design, null, load(0)), false); // nothing is driven yet, so nothing is known
  assert.equal(standsStill(design, { drive: { joint: "crank" }, bodies: {} }, load(40)), true);
  assert.match(STILL_WORDS, /^This point stands still, so nothing can push against its motion\./);
});

test("a direction into a face turns with the part", () => {
  const load = { name: "load 1", body: "rocker", at: ["46 mm", "0 mm", "2.5 mm"], force: "10 N", direction: { part: [-1, 0, 0] } };
  const [{ force }] = plannedLoads({ bodies: [BODY] }, { load: [load] }, turning());
  near(force[0], [-10, 0, 0]);
  assert.ok(Math.abs(force[6][1]) > 4);
});

// ------------------------------------------------------------------ in the page

globalThis.matchMedia = () => ({ matches: true });
globalThis.requestAnimationFrame = (fn) => setTimeout(fn);
globalThis.addEventListener = () => {};
const element = () => ({ dataset: {}, style: {}, hidden: false, addEventListener() {} });
globalThis.document = { createElement: element };
globalThis.FileList = class {};
globalThis.fetch = async (url) => ({ json: async () => ({ ok: true, ...(url.endsWith("move") ? { motion: null } : {
  design: { name: "Bars", main: "bars.json", joints: [], meshes: [], motion: null, bodies: [{ ...BODY, params: [] }] },
  draft: {}, draft_notes: [], asks: [], schema: {}, problems: [],
}) }) });

/** The store, the model that is pointed at, and the pick as stage.js runs it. */
async function page() {
  const app = createApp();
  app.isOn = () => false; // commands.js gives it, and nothing is being measured
  await app.openDesign({ "bars.json": "x" }, { main: "bars.json" });
  app.setLoadcase("load", [{ name: "load 1" }]);
  const features = new Features(solid, ROCKER);
  let clicked = null;
  const viewer = {
    canvas: { hidden: false, style: {} }, options: {}, painters: new Set(), after: new Set(),
    bodies: new Map([["rocker", { group: { visible: true } }]]),
    hit: () => clicked && { name: "rocker", triangle: clicked[0], point: new T.Vector3(...world(clicked[1], drawn)) },
    features: () => features, placeOf: () => drawn, invalidate() {},
  };
  let ask = null;
  app.on("pick", (next) => {
    ask = next;
    ask.end = (value) => {
      const held = ask;
      ask = null;
      held.done(value);
    };
  });
  const asked = [];
  app.on("ask", ({ path }) => asked.push(path));
  mountPush(app, viewer, { append() {} });
  return { app, asked, click: (where) => { clicked = where; ask.tool.press(0, 0); }, escape: () => ask.end(null), ask: () => ask };
}

test("one click fills in the part and the place and leaves the way open, and one undo takes all of it back", async () => {
  const { app, asked, click, ask } = await page();
  const before = structuredClone(app.state.loadcase);
  app.emit("push", { index: 0 });
  assert.equal(ask().words, "Click where it pushes. Escape to type it instead.");
  click(null); // on nothing
  assert.deepEqual(app.state.loadcase, before);
  assert.ok(ask(), "still picking");
  click(met([60, 0, 2.5], [-1, 0, 0]));
  assert.equal(ask(), null);
  assert.deepEqual(app.state.loadcase.load, [{ name: "load 1", body: "rocker", at: ["46 mm", "0 mm", "2.5 mm"] }]);
  assert.equal(asked.at(-1), "load.0.force"); // the cursor goes to the one thing that is still needed
  app.undo();
  assert.deepEqual(app.state.loadcase, before);
});

test("escape leaves the load as it was and goes to the field where it can be typed", async () => {
  const { app, asked, escape } = await page();
  const before = structuredClone(app.state.loadcase);
  app.emit("push", { index: 0 });
  escape();
  assert.deepEqual(app.state.loadcase, before);
  assert.equal(asked.at(-1), "load.0.at");
});
