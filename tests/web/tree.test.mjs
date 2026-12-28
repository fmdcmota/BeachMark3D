// node --test tests/web/tree.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { alikeName, treeLines } from "../../src/beachmark3d/web/static/tree.js";

const body = (name, more = {}) => ({ name, part: `${name.replace(/\[\d+\]/, "")}.part.txt`, material: "PLA", params: [], shape_gaps: [], ...more });
const joint = (name, parent, child, kind = "revolute") => ({ name, kind, parent, child });
const row = (mode, where, part, median) => ({ mode, name: mode, where, part, reserve: { median, unlimited: {} } });

function gearbox(more = {}) {
  const at = [0, 1, 2];
  return {
    design: {
      name: "Gearbox", main: "main.asm.txt", missing: [],
      bodies: [body("base"), ...at.map((i) => body(`planet[${i}]`))],
      joints: [joint("shaft", "base", "planet[0]"), ...at.map((i) => joint(`pin[${i}]`, "base", `planet[${i}]`)), joint("base.ground", "world", "base", "fixed")],
      meshes: [1, 2, 3].map((n) => ({ name: `sun_${n}`, part_a: "sun", part_b: `planet[${n - 1}]`, internal: false })),
    },
    schema: { interfaces: {}, duty: { ambient: { default: "25 degC" } } },
    loadcase: { drive: { joint: "shaft", speed: "120 rpm" }, duty: { life: "100 h" }, load: [{ name: "pull", body: "base", force: "3 N", direction: "against_motion" }] },
    asks: [], notes: [], problems: [], params: {}, hidden: new Set(), names: {}, tests: [], result: null, stale: false,
    ...more,
  };
}
const tested = {
  places: { "pin[1].wear": { kind: "joint", name: "pin[1]", body: "planet[1]" }, "pin[0].wear": { kind: "joint", name: "pin[0]", body: "planet[0]" } },
  report: { ranking: [row("pin[1].wear", "pin[1]", "planet[1]", 0.8), row("pin[0].wear", "pin[0]", "planet[0]", 1.2)], changes: [],
    not_assessed: [{ where: "pin[2]", title: "Wear", reason: "no size given" }, { where: "shaft", title: "Clearance", reason: "none given" }],
    works: { state: "yes", checks: [{ state: "close" }, { state: "passes" }], not_assessed: [{ where: "shaft", title: "Clearance", reason: "none given" }] } },
};
const linesOf = (state, view, solids) => treeLines({ state, solids }, view);
const find = (lines, id) => lines.find((l) => l.id === id);

test("copies are known by their number, and gear pairs by the one in their name", () => {
  assert.deepEqual(alikeName("body", "planet[1]"), ["planet", "2"]);
  assert.deepEqual(alikeName("mesh", "sun_3"), ["sun", "3"]);
  assert.deepEqual(alikeName("body", "arm_3"), ["arm_3", ""]); // two parts of their own
});

test("the whole job is in one tree, with copies as one line", () => {
  const lines = linesOf(gearbox());
  assert.deepEqual(lines.filter((l) => l.level === 1).map((l) => l.shown), ["Gearbox", "Parts", "Joints", "Gear pairs", "Setup", "Results"]);
  const planets = find(lines, "alike body planet[0]");
  assert.equal(planets.shown, "Planet");
  assert.equal(planets.count, 3);
  assert.deepEqual(planets.refs, ["planet[0]", "planet[1]", "planet[2]"]);
  assert.equal(find(lines, "body planet[1]"), undefined);
  assert.equal(find(lines, "alike mesh sun_1").note, "sun, planet");
  assert.equal(find(lines, "parts").count, 4); // the parts, not the lines
  assert.equal(find(lines, "joint shaft").note, "driven");
  assert.equal(find(lines, "joint base.ground").shown, "Ground");
  const open = linesOf(gearbox(), { opened: new Set(["alike body planet[0]"]) });
  assert.equal(find(open, "body planet[2]").level, 3);
  assert.equal(find(open, "body planet[2]").of, "alike body planet[0]");
});

test("a folded line speaks for the worst in it, and one without a reserve still shows", () => {
  const state = gearbox({ result: tested, tests: [{ n: 4, result: tested }] });
  const pins = find(linesOf(state), "alike joint pin[0]");
  assert.equal(pins.mark.state, "fail");
  assert.equal(pins.name, "pin[1]"); // the one whose reserve it is
  assert.match(pins.cell, /0\.80×/);
  assert.match(pins.cell, /lowest of the 3: Pin 2/);
  const shut = find(linesOf(state, { shut: new Set(["joints"]) }), "joints");
  assert.equal(shut.mark.state, "fail");
  assert.match(shut.cell, /0\.80×/);
  const open = linesOf(state, { opened: new Set(["alike joint pin[0]"]) });
  assert.deepEqual([0, 1, 2].map((i) => find(open, `joint pin[${i}]`).mark?.state), ["near", "fail", "none"]);
  assert.match(find(open, "joint pin[2]").cell, /not assessed/);
  assert.equal(find(open, "results").note, "test 4");
  assert.equal(find(open, "result failures").note, "1 of 2 under 1×");
  assert.equal(find(open, "result works").note, "1 close, 1 not checked");
  assert.match(find(open, "result unassessed").cell, />1</); // not again what is counted a line above
});

test("results that are out of date lose their marks and colours, and say so", () => {
  const lines = linesOf(gearbox({ result: tested, stale: true, tests: [{ n: 1, result: tested }] }));
  assert.equal(find(lines, "alike joint pin[0]").mark, null);
  assert.doesNotMatch(find(lines, "alike joint pin[0]").cell, /fails|near/);
  assert.equal(find(lines, "results").note, "test 1, out of date");
});

test("a file that is missing and a part that is not drawn say so in their line, and only then", () => {
  const state = gearbox();
  state.design.bodies.push(body("lid", { shape_gaps: [{ what: "the profile is open" }] }));
  const solids = new Set(["base", "planet[0]", "planet[1]", "planet[2]"]);
  assert.equal(find(linesOf(state, {}, solids), "body lid").note, "PLA"); // still to be drawn
  const lid = find(linesOf(state, { drawn: true }, solids), "body lid");
  assert.equal(lid.note, "not drawn");
  assert.equal(lid.noteTip, "The profile is open");
  assert.equal(lid.mark.state, "need");
  state.design.missing = [{ file: "base.part.txt", parts: ["base"], joints: ["shaft"] }];
  const lines = linesOf(state, { drawn: true }, new Set());
  assert.equal(find(lines, "body base").note, "base.part.txt is missing");
  assert.equal(find(lines, "joint shaft").note, "needs base.part.txt");
  assert.equal(find(lines, "root").mark.state, "need");
  state.design.missing = []; // the file was added
  assert.equal(find(linesOf(state, { drawn: true }, solids), "body base").note, "PLA");
});

test("a line of the setup says its value, where that comes from, and what is still needed", () => {
  const lines = linesOf(gearbox({ notes: [{ path: "drive.speed", from: "design" }] }));
  assert.equal(find(lines, "setup drive").note, "Shaft, 120 rpm");
  assert.match(find(lines, "setup drive").cell, />=</);
  assert.equal(find(lines, "setup load 0").note, "3 N on the base");
  assert.equal(find(lines, "setup gravity").note, "−Z");
  assert.match(find(lines, "setup gravity").cell, />≈</);
  assert.equal(find(lines, "setup room").note, "25 °C");
  const state = gearbox();
  state.loadcase = { ...state.loadcase, duty: {} };
  const life = find(linesOf(state), "setup life");
  assert.equal(life.mark.state, "need");
  assert.match(life.cell, />needed</);
  assert.match(find(linesOf(state), "setup").cell, /1 needed/);
});

test("the filter looks in every branch, and shows single copies only when not all fit", () => {
  const ids = (filter, more) => linesOf(gearbox(more), { filter, shut: new Set(["parts"]) }).map((l) => l.id);
  assert.deepEqual(ids("planet 2"), ["parts", "body planet[1]", "joints", "joint pin[1]", "gears", "mesh sun_2"]);
  assert.ok(ids("planet").includes("alike body planet[0]"));
  assert.deepEqual(ids("gravity"), ["setup", "setup gravity"]);
  assert.deepEqual(ids("nothing like it"), []);
});

test("nothing is listed before a design is open", () => {
  assert.deepEqual(linesOf({ design: null }), []);
});
