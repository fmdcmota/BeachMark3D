import assert from "node:assert/strict";
import { test } from "node:test";

import { gravitySummary, problemText, progress } from "../../src/beachmark3d/web/static/setup-fields.js";
import { fieldName, massOf, materialEdits } from "../../src/beachmark3d/web/static/words.js";

const design = {
  bodies: [{ name: "crank", material: "PLA" }, { name: "rod", material: "PLA", density: 1240 }],
  joints: [
    { name: "crank_pin", parent: "crank", child: "rod" },
    { name: "wrist_pin", parent: "rod", child: "piston" },
  ],
};
const loadcase = {
  joint: {
    crank_pin: { type: "plain_pin", pin_fixed_to: "crank", pin: "steel", bush: "PLA" },
    wrist_pin: { type: "plain_pin", pin_fixed_to: "rod", pin: "PLA", bush: "PLA" },
  },
};

test("a part's material takes what was made of it along, and a steel pin stays", () => {
  const { edits, also, label } = materialEdits(design, loadcase, "rod", "PETG");
  assert.deepEqual(edits, [
    { path: ["part", "rod", "material"], value: "PETG" },
    { path: ["joint", "crank_pin", "bush"], value: "PETG" },
    { path: ["joint", "wrist_pin", "pin"], value: "PETG" },
  ]);
  assert.deepEqual(also, ["crank pin bush", "wrist pin pin"]);
  assert.equal(label, "Rod, material PLA → PETG");
});

test("the design's own material is not written", () => {
  const changed = { part: { rod: { material: "PETG" } }, joint: { crank_pin: { type: "plain_pin", bush: "PETG" } } };
  const { edits } = materialEdits(design, changed, "rod", "PLA");
  assert.deepEqual(edits[0], { path: ["part", "rod", "material"], value: undefined });
  assert.equal(materialEdits(design, loadcase, "rod", "PLA").edits.length, 0);
});

test("mass takes the density of the material chosen", () => {
  const app = { state: { loadcase: {}, schema: { materials: [{ name: "PETG", density: 1270 }] } },
    measure: () => ({ volume_mm3: 1000 }) };
  assert.equal(massOf(app, design.bodies[1]), 1.24);
  app.state.loadcase = { part: { rod: { material: "PETG" } } };
  assert.equal(massOf(app, design.bodies[1]), 1.27);
  assert.equal(massOf(app, { ...design.bodies[1], mass_g: 5 }), 5);
  // Unless the drawn shape is asked for instead of the design's mass.
  app.state.loadcase.part.rod.mass = "shape";
  assert.equal(massOf(app, { ...design.bodies[1], mass_g: 5 }), 1.27);
});

test("fields are called by their names", () => {
  const schema = { interfaces: { plain_pin: { dims: { d: { label: "Diameter" } }, roles: ["pin", "bush"] } } };
  assert.equal(fieldName("joint.crank_pin.bush", design, schema, loadcase), "Crank pin, material of the bush");
  assert.equal(fieldName("joint.crank_pin.d", design, schema, loadcase), "Crank pin, diameter");
  assert.equal(fieldName("drive.speed"), "Speed");
  assert.equal(fieldName("rod.hole_d", design), "Rod, hole d");
});

test("the motor's torque is worth giving and not needed", () => {
  const asks = [{ path: "drive.motor_torque" }, { path: "joint.crank_pin.type" }, { path: "drive.speed" }];
  const found = progress(asks, { drive: { joint: "crank_pin" } }, {});
  assert.deepEqual(found.useful, ["drive.motor_torque", "joint.crank_pin.type"]);
  assert.deepEqual(found.open, ["drive.speed", "duty.life", "load"]);
});

test("speed is asked for in the words of the panel, and gravity is summed up", () => {
  const said = "[drive]: give either speed, or sweep with stroke_time (not both)";
  assert.equal(problemText(said), "Give the speed");
  assert.equal(problemText(said, true), "Give both ends and the time for one stroke");
  assert.equal(gravitySummary(undefined), "−Z, assumed");
  assert.equal(gravitySummary({ direction: [0, -1, 0], strength: "1.62 m/s2" }), "−Y, 1.62 m/s²");
});
