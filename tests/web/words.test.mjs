import assert from "node:assert/strict";
import { test } from "node:test";

import { gravitySummary, impossible, problemText, progress } from "../../src/beachmark3d/web/static/setup-fields.js";
import { fieldName, massOf, materialEdits, problemList } from "../../src/beachmark3d/web/static/words.js";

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

test("a value below zero that can never be right is to correct at once", () => {
  const schema = { interfaces: { plain_pin: { dims: { d: { sign: "+" }, clearance: { sign: "0+" }, lead: { sign: "any" } } } }, gears: { dims: { module: { sign: "+" } } } };
  const given = {
    drive: { speed: "-60 rpm", motor_torque: "-0.8 N*m", sweep: ["-30 deg", "30 deg"] }, duty: { life: "-5 h", ambient: "-10 degC" },
    load: [{ force: { value: "0 N", low: "-1 N" } }, { force: "3 N" }],
    joint: { pin: { type: "plain_pin", d: "=crank.pin", clearance: "0 mm", lead: "-2 mm" }, hub: { type: "plain_pin", d: "-8 mm", clearance: "-.1 mm" } },
    gear: { sun: { module: "0" } },
  };
  assert.deepEqual(impossible(given, schema).map(({ path, text }) => `${path}: ${text}`).sort(), [
    "drive.motor_torque: Must be above zero", "duty.life: Must be above zero", "gear.sun.module: Must be above zero",
    "joint.hub.clearance: Must not be below zero", "joint.hub.d: Must be above zero", "load.0.force: Must be above zero",
  ]);
  assert.deepEqual(impossible({}, undefined), []);
  const list = problemList({ state: { problems: [], loadcase: { duty: { life: "-5 h" } }, schema, design } });
  assert.deepEqual(list, [{ path: "duty.life", label: "Running time", text: "Must be above zero" }]);
});
