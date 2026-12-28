import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.matchMedia ??= () => ({ matches: false, addEventListener() {} });
const { outlined, placeLabels, spots } = await import("../../src/beachmark3d/web/static/stage.js");
const { inWords } = await import("../../src/beachmark3d/web/static/status.js");

const design = {
  bodies: [
    { name: "base", material: "PLA", mass_g: 40, shape_complete: true },
    { name: "pinion", material: "PLA", density: 1240, shape_complete: true },
    { name: "wheel", material: "PLA", shape_complete: true },
  ],
  joints: [
    { name: "motor", kind: "revolute", parent: "base", child: "pinion", pos: [0, 0, 0], quat: [0, 0, 0, 1] },
    { name: "bearing", kind: "revolute", parent: "base", child: "wheel", pos: [40, 0, 0], quat: [0, 0, 0, 1] },
    { name: "wheel key", kind: "fixed", parent: "base", child: "wheel", pos: [40, 0, 0], quat: [0, 0, 0, 1] },
  ],
  meshes: [{ name: "reduction", joint_a: "motor", joint_b: "bearing", part_a: "pinion", part_b: "wheel" }],
};
const names = (refs) => refs.map((r) => `${r.kind} ${r.name}`);

test("a gear pair and a fixed joint outline both of their parts", () => {
  assert.deepEqual(names(outlined(design, null, { kind: "mesh", name: "reduction" })), ["body pinion", "body wheel"]);
  assert.deepEqual(names(outlined(design, null, { kind: "joint", name: "wheel key" })), ["body wheel", "body base"]);
  assert.deepEqual(names(outlined(design, null, { kind: "joint", name: "motor" })), ["joint motor"]);
  assert.deepEqual(outlined(design, null, null), []);
});

test("each gear is painted with its own reserve", () => {
  const row = (mode, reserve) => ({ mode, reserve: { median: reserve } });
  const at = [10, 0, 0];
  const result = {
    motion: { joints: {} },
    places: {
      a: { kind: "mesh", name: "reduction", body: "pinion", at },
      b: { kind: "mesh", name: "reduction", body: "wheel", at },
    },
    report: { life_wanted: { value: 100 }, ranking: [row("a", 1), row("b", 10)] },
  };
  const found = spots(design, result, 100, null).map((s) => [s.bodies, s.value, s.ring]);
  assert.deepEqual(found, [[["pinion"], 1, 10], [["wheel"], 0, 30]]);
});

test("the status line names a part with its mass and a joint with its peak force", () => {
  const app = {
    state: { design, stale: false, result: { loads: { joints: { motor: { force: [[3, 4, 0], [0, 6, 8]] } } } } },
    measure: () => ({ volume_mm3: 1000 }),
  };
  assert.equal(inWords(app, { kind: "body", name: "base" }), "Base, PLA, 40 g");
  assert.equal(inWords(app, { kind: "body", name: "pinion" }), "Pinion, PLA, 1.24 g");
  assert.equal(inWords(app, { kind: "body", name: "wheel" }), "Wheel, PLA");
  assert.equal(inWords(app, { kind: "joint", name: "motor" }), "Motor, turning joint between base and pinion, peak force 10 N");
  app.state.stale = true;
  assert.equal(inWords(app, { kind: "joint", name: "motor" }), "Motor, turning joint between base and pinion");
});

test("labels cover neither each other nor what is in the way", () => {
  const blocked = [{ left: 0, top: 0, w: 800, h: 100 }];
  const label = { x: 400, y: 160, w: 120, h: 20 };
  const boxes = placeLabels([{ ...label, callout: true }, label, label], { width: 800, height: 600, blocked });
  const all = [...blocked, ...boxes];
  for (const [i, a] of all.entries()) {
    for (const b of all.slice(i + 1)) {
      const apart = a.left + a.w <= b.left || b.left + b.w <= a.left || a.top + a.h <= b.top || b.top + b.h <= a.top;
      assert.ok(apart, JSON.stringify([a, b]));
    }
  }
});

test("a label stays where it was while there is room", () => {
  const room = { width: 800, height: 600, blocked: [] };
  const [first] = placeLabels([{ x: 400, y: 300, w: 30, h: 20 }], room);
  const [next] = placeLabels([{ x: 410, y: 300, w: 30, h: 20, last: first.offset }], room);
  assert.equal(next.left, first.left + 10);
});

test("the model is kept clear of a block in a corner only where it would reach into it", async () => {
  const { covers, hull } = await import("../../src/beachmark3d/web/static/viewer.js");
  const key = { x: "left", y: "bottom", width: 100, height: 80 };
  const diamond = hull([[400, 50], [750, 300], [400, 550], [50, 300], [400, 300]]);
  assert.equal(diamond.length, 4);
  assert.equal(covers(diamond, key, 800, 600), false);
  // A side that passes through the corner of the block counts, with no point inside it.
  assert.equal(covers(hull([[10, 440], [160, 590], [160, 440]]), key, 800, 600), true);
});

test("a key of loads alone is left out, as each arrow has its figure", async () => {
  const { needed } = await import("../../src/beachmark3d/web/static/legend.js");
  assert.equal(needed({ painted: null, arrows: ["load"] }), false);
  assert.equal(needed({ painted: null, arrows: [] }), false);
  assert.equal(needed({ painted: null, arrows: ["load", "joint"] }), true);
  assert.equal(needed({ painted: "risk", arrows: [] }), true);
});

test("the key runs as the reserve bars do: fails on the left, 1x in the middle", async () => {
  const { SCALES } = await import("../../src/beachmark3d/web/static/legend.js");
  const { rampCss } = await import("../../src/beachmark3d/web/static/theme.js");
  const { colour, line } = SCALES.risk;
  assert.ok(Math.abs(line - 0.5) < 1e-9);
  assert.equal(colour(0), rampCss(1));
  assert.equal(colour(line), rampCss(1));
  assert.equal(colour(1), rampCss(0));
  assert.equal(SCALES.life.colour(1), rampCss(1));
});

test("a picture or a film asked for before the parts are drawn says so", async () => {
  const { NOT_DRAWN, Viewer } = await import("../../src/beachmark3d/web/static/viewer.js");
  const early = Object.create(Viewer.prototype);
  assert.throws(() => early.picture({ labels: true }), { message: NOT_DRAWN });
  await assert.rejects(early.record(), { message: NOT_DRAWN });
});
