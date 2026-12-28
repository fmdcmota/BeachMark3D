// Which page of Properties a value or a choice leads to.
import assert from "node:assert/strict";
import { test } from "node:test";

import { pageFor, pageOf } from "../../src/beachmark3d/web/static/properties.js";

const state = {
  design: {
    bodies: [{ name: "base" }, { name: "arm[0]" }, { name: "arm[1]" }],
    joints: [{ name: "pin", kind: "revolute", parent: "base", child: "arm[0]" }],
    meshes: [],
  },
  loadcase: { load: [{ name: "pull", body: "base" }], gear: { first: { joint_a: "pin", joint_b: "pin" } } },
};

test("every value has a page", () => {
  const pages = {
    "drive.at": { kind: "drive" }, "output.travel": { kind: "output" }, "duty.life": { kind: "duty" },
    "duty.runs_for": { kind: "duty" }, "duty.ambient": { kind: "room" }, "gravity.direction": { kind: "room" },
    "load.0.force": { kind: "load", name: 0 }, load: { kind: "loads" }, no_external_load: { kind: "loads" },
    "joint.pin.clearance": { kind: "joint", name: "pin" }, "gear.first.backlash": { kind: "gear", name: "first" }, gear: { kind: "gears" },
    'part."arm[1]".width': { kind: "body", name: "arm[1]" }, "arm.bore": { kind: "body", name: "arm[0]" }, "base.depth": { kind: "body", name: "base" },
  };
  for (const [path, page] of Object.entries(pages)) assert.deepEqual(pageOf(state, path), page, path);
});

test("what is no longer there leads to its list, or to the design", () => {
  assert.deepEqual(pageOf(state, "load.3.force"), { kind: "loads" });
  assert.deepEqual(pageOf(state, "gear.gone.module"), { kind: "gears" });
  assert.deepEqual(pageOf(state, "joint.gone.d"), { kind: "design" });
  assert.deepEqual(pageOf(state, "gone.width"), { kind: "design" });
  assert.deepEqual(pageOf({ design: null, loadcase: {} }, "duty.life"), { kind: "duty" });
});

test("what is chosen in the model or in the list has a page", () => {
  assert.deepEqual(pageFor(state, null), { kind: "design" });
  assert.deepEqual(pageFor(state, { kind: "body", name: "arm[1]" }), { kind: "body", name: "arm[1]" });
  assert.deepEqual(pageFor(state, { kind: "joint", name: "pin" }), { kind: "joint", name: "pin" });
  assert.deepEqual(pageFor(state, { kind: "mode", name: "drive.stall" }), { kind: "drive" });
});
