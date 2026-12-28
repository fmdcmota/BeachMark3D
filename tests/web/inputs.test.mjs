// Where the values of a test come from, what is assumed, and what will be left out.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  agree, alike, andMore, documented, inputs, leftOut, matched, origin, plural, tally, usual, valueText, worth,
} from "../../src/beachmark3d/web/static/inputs.js";

const dims = (over = {}) => ({ d: { label: "Diameter", unit: "mm", required: true }, length: { label: "Length", unit: "mm", required: true },
  clearance: { label: "Clearance", unit: "mm" }, print_loss: { label: "Lost", unit: "mm" }, h: { label: "Cooling", unit: "W/m2/K", default: 10 },
  friction: { label: "Friction", unit: "" }, wear_rate: { label: "Wear rate", unit: "mm3/N/m" }, wear_limit: { label: "Worn out at", unit: "mm" }, ...over });
const schema = {
  drive: { static_friction: { unit: "", default: 1.25 }, continuous_share: { unit: "", default: 0.35 }, warm_up: { unit: "min", default: "5 min" } },
  duty: { life: { unit: "h", required: true }, ambient: { unit: "degC", default: "25 degC" } },
  gravity: {},
  interfaces: {
    plain_pin: { joints: ["revolute"], roles: ["pin", "bush"], dims: dims(),
      options: { support: { choices: ["single", "double"] }, pin_fixed_to: { choices: ["parent", "child"] }, clearance_of: { choices: ["drawing", "parts"], default: "drawing" } } },
    slider: { joints: ["prismatic"], roles: ["runner", "rail"], dims: dims(), options: {} },
    screw: { joints: ["fixed"], roles: ["screw", "nut"], dims: { preload: { unit: "N" } }, options: {} },
  },
  gears: { dims: { module: { unit: "mm", required: true }, backlash: { unit: "mm", default: "0 mm" }, wear_limit: { unit: "mm" } }, options: {} },
  members: { link: { label: "Link", dims: { width: { unit: "mm", required: true }, eye_width: { unit: "mm" }, edge: { unit: "mm" } }, options: {} } },
  materials: [{ name: "PLA", family: "polymer", density: 1240 }, { name: "steel", family: "metal", density: 7850 }],
};
const body = (name, more = {}) => ({ name, part: `${name.replace(/\[.*/, "")}.part.txt`, material: "PLA", params: [], ...more });
const design = {
  bodies: [body("base"), body("arm[0]", { params: [{ name: "bore", label: "Bore", value: 6, unit: "mm" }] }), body("arm[1]", { params: [{ name: "bore", label: "Bore", value: 6, unit: "mm" }] }), body("lid")],
  joints: [
    { name: "pin[0]", kind: "revolute", parent: "base", child: "arm[0]" },
    { name: "pin[1]", kind: "revolute", parent: "base", child: "arm[1]" },
    { name: "rail", kind: "prismatic", parent: "base", child: "lid" },
    { name: "lid_mount", kind: "fixed", parent: "base", child: "lid" },
  ],
  meshes: [],
};
const pin = (i) => ({ type: "plain_pin", d: `=arm[${i}].bore`, length: "9 mm", pin: "steel", bush: "PLA", pin_fixed_to: "base" });
const loadcase = {
  drive: { joint: "pin[0]", speed: "60 rpm", motor_torque: "0.8 N*m" },
  duty: { life: "100 h" },
  load: [{ name: "pull", body: "lid", force: "30 N", direction: "against_motion" }],
  joint: { "pin[0]": pin(0), "pin[1]": pin(1) },
};
const state = (over = {}, more = {}) => ({ design, schema, asks: [], notes: [], params: {}, draft: {}, loadcase: { ...loadcase, ...over }, ...more });

test("a value is typed, from the design, assumed or missing", () => {
  const s = state();
  assert.equal(origin(s, 'joint."pin[0]".length').from, "typed");
  assert.deepEqual([origin(s, 'joint."pin[0]".d').from, origin(s, 'joint."pin[0]".d').words], ["design", "From the design: arm 1, bore"]);
  assert.equal(origin(s, "duty.ambient").from, "assumed");
  assert.match(origin(s, "duty.ambient").words, /25 °C, may be 15 to 35/);
  assert.equal(origin(s, "drive.stroke_time", { required: true }).from, "missing");
  assert.equal(origin(s, 'joint."pin[0]".clearance').from, "");
});

test("a material that goes with its part is from the design", () => {
  const s = state();
  assert.equal(origin(s, 'joint."pin[0]".bush').from, "design");
  assert.equal(origin(s, 'joint."pin[0]".pin').from, "typed");
});

test("what was typed over can go back, and says to what", () => {
  const draft = { duty: { life: "50 h" } };
  assert.equal(origin(state({}, { draft }), "duty.life").back.words, "Back to 50 h");
  assert.equal(origin(state({ duty: { life: "100 h", ambient: "40 degC" } }), "duty.ambient").back.words, "Back to 25 °C, assumed");
  assert.equal(origin(state({}, { draft: { duty: { life: "100 h" } } }), "duty.life").back, null);
});

test("a guess that was drafted is an assumption, and what was measured is from the design", () => {
  const draft = { duty: { life: "100 h" }, drive: { speed: "60 rpm" } };
  const notes = [{ path: "duty.life", from: "guess", why: "nothing says how long" }, { path: "drive.speed", from: "measured" }];
  const s = state({}, { draft, notes });
  assert.deepEqual(origin(s, "duty.life"), { from: "assumed", words: "A guess, check it. Nothing says how long" });
  assert.equal(origin(s, "drive.speed").from, "design");
  assert.equal(worth(s)[0].path, "duty.life");
});

test("print loss counts only where a clearance was given and not measured on the parts", () => {
  const path = 'joint."pin[0]".print_loss';
  const played = (more) => state({ joint: { "pin[0]": { ...pin(0), clearance: "0.3 mm", ...more } } });
  assert.equal(usual(state(), path), null);
  assert.match(usual(played(), path).why, /0\.15 mm/);
  assert.equal(usual(played({ clearance_of: "parts" }), path), null);
});

test("every value counts once, and none is counted that has no part in the test", () => {
  const all = inputs(state());
  assert.equal(new Set(all.map((v) => v.path)).size, all.length);
  const count = tally(all);
  assert.equal(count.typed + count.design + count.assumed + count.missing, all.length);
  assert.equal(count.missing, 0);
  // Without a torque nothing about the motor is used.
  assert.ok(all.some((v) => v.path === "drive.warm_up"));
  assert.ok(!inputs(state({ drive: { joint: "pin[0]", speed: "60 rpm" } })).some((v) => v.path === "drive.warm_up"));
  // A size that was changed is a value that was typed.
  assert.ok(inputs(state({}, { params: { lid: { depth: "4 mm" } } })).some((v) => v.path === "lid.depth" && v.from === "typed"));
});

test("what is missing is counted, and an unknown kind of value is not made up", () => {
  const s = state({ drive: { joint: "pin[0]" }, load: undefined });
  const missing = inputs(s).filter((v) => v.from === "missing").map((v) => v.path);
  assert.ok(missing.includes("drive.speed"));
  assert.ok(missing.includes("load"));
  assert.equal(usual(s, "drive.speed"), null);
});

test("alike joints rest on an assumption together", () => {
  const cooling = worth(state()).find((w) => /cooling/.test(w.title));
  assert.equal(cooling.title, "Pins, cooling to the air");
  assert.match(cooling.said, /may be 5 to 25/);
  assert.equal(worth(state()).filter((w) => /friction and wear/.test(w.title)).length, 1);
});

test("what is left out says what would let it be assessed", () => {
  const left = leftOut(state());
  const at = (path) => left.find((l) => l.path === path);
  assert.match(at("output.joint").said, /which joint/);
  assert.equal(at("joint.rail.type").title, "Rail");
  assert.match(at("joint.lid_mount.type").said, /screws or a press fit/);
  assert.match(at('joint."pin[0]".clearance').title, /pins move freely/);
  assert.equal(at("drive.motor_torque"), undefined);
  assert.ok(leftOut(state({ drive: { joint: "pin[0]", speed: "60 rpm" } })).some((l) => l.path === "drive.motor_torque"));
});

test("joints that are made alike are found by their number or by what they join", () => {
  const found = alike(state(), "joint", "pin[0]");
  assert.deepEqual([found.names, found.words], [["pin[0]", "pin[1]"], "both pins"]);
  assert.equal(alike(state(), "joint", "rail"), null);
  const hinges = { ...design, joints: ["hinge_left", "hinge_right"].map((name) => ({ name, kind: "revolute", parent: "base", child: "lid" })) };
  assert.equal(alike({ design: hinges, loadcase: {} }, "joint", "hinge_left").words, "both hinges");
  assert.equal(alike({ design, loadcase: { gear: { sun_1: {}, sun_2: {}, ring_1: {} } } }, "gear", "sun_1").words, "both sun pairs");
});

test("what is given for one alike joint keeps to the parts of the other", () => {
  const s = state();
  assert.equal(matched(s, "joint", "pin[0]", "pin[1]", "=arm[0].bore"), "=arm[1].bore");
  assert.equal(matched(s, "joint", "pin[0]", "pin[1]", "arm[0]"), "arm[1]");
  assert.equal(matched(s, "joint", "pin[0]", "pin[1]", "9 mm"), "9 mm");
  assert.equal(matched(s, "joint", "pin[0]", "pin[1]", "=lid.depth"), "=lid.depth");
  assert.ok(agree(s, "joint", ["pin[0]", "pin[1]"]));
  assert.ok(!agree(state({ joint: { "pin[0]": pin(0), "pin[1]": { ...pin(1), length: "8 mm" } } }), "joint", ["pin[0]", "pin[1]"]));
});

test("values are said as a person would", () => {
  assert.equal(valueText(state(), "load.0.direction"), "against the motion");
  assert.equal(valueText(state(), "gravity.direction"), "\u2212Z");
  assert.equal(valueText(state({ gravity: { direction: [0, -1, 0] } }), "gravity.direction"), "\u2212Y");
  assert.equal(andMore(["a", "b", "c", "d"]), "a, b and 2 more");
  assert.deepEqual(["hinge", "pin_press", "body", "key"].map(plural), ["hinges", "pin presses", "bodies", "keys"]);
});

test("each value that is assumed is the one that the checks are written with", () => {
  const doc = readFileSync(new URL("../../docs/CHECKS.md", import.meta.url), "utf8");
  for (const [id, [value, spread]] of Object.entries(documented)) {
    const key = id.split(".")[1];
    const [low, high] = spread.split(" to ");
    const named = { "duty.ambient": "`[duty] ambient`", "rolling_bearing.friction": "rolling bearing friction" }[id] ?? `\`${key}\``;
    const lines = doc.split("\n").filter((l) => (l.startsWith("|") || !spread) && l.includes(named));
    const has = (line, x) => new RegExp(`(^|[^\\d.])${Number(x).toString().replace(".", "\\.")}0*($|[^\\d])`).test(line);
    assert.ok(lines.some((l) => has(l, value) && (!spread || (has(l, low) && has(l, high)))), `${id}: ${value}, ${spread} is not in docs/CHECKS.md`);
  }
});
