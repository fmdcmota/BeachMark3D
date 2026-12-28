// The search: what it finds, and the value that can be typed behind a name.
//   node --test tests/web/search.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { COMMANDS, mountCommands } from "../../src/beachmark3d/web/static/commands.js";
import { asked, fits, found, placesOf, valuesOf, WHERE } from "../../src/beachmark3d/web/static/search.js";

const design = {
  bodies: [
    { name: "sun", params: [{ name: "width", label: "Face width", value: 10, unit: "mm" }] },
    ...[0, 1, 2].map((n) => ({ name: `planet[${n}]`, params: [{ name: "width", label: "Face width", value: 8, unit: "mm" }] })),
    { name: "bought", editable: false, params: [{ name: "width", value: 5, unit: "mm" }] },
    { name: "constructor", params: [{ name: "thread", value: "M3", unit: "" }] },
  ],
  joints: [{ name: "sun_shaft", kind: "revolute" }],
};
const loadcase = {
  drive: { joint: "sun_shaft", speed: "120 rpm", motor_torque: "0.6 N*m +/- 0.05 N*m" },
  duty: { life: "100 h", ambient: { value: "25 degC", low: "15 degC", high: "35 degC" } },
  load: [{ name: "output torque", body: "sun", moment: "1.2 N*m", direction: [0, 0, 1] }],
  no_external_load: undefined,
};

function program(more = {}) {
  const heard = {};
  const app = {
    state: { design, loadcase, schema: {}, params: {}, tests: [], hidden: new Set(), workspace: "setup", ...more }, solids: new Map(),
    on: (event, run) => (heard[event] ??= []).push(run), emit() {}, say() {}, canUndo: () => false, canRedo: () => false,
  };
  mountCommands(app);
  for (const { id } of COMMANDS) app.provide(id, () => {});
  return app;
}
const rows = (app, text) => found(app, text).flatMap(([, items]) => items);

test("a value at the end is split off, with its unit", () => {
  assert.deepEqual(asked("Face width 12"), { all: ["face", "width", "12"], name: ["face", "width"], value: "12" });
  assert.deepEqual(asked("life = 200 h"), { all: ["life", "=", "200", "h"], name: ["life"], value: "200 h" });
  assert.equal(asked("torque 0.4 N*m").value, "0.4 N*m");
  assert.equal(asked("offset -.5").value, "-.5");
  assert.equal(asked("M3").value, "");
  assert.equal(asked("12").value, "");
  assert.deepEqual(asked("  "), { all: [], name: [], value: "" });
});

test("every word has to fit, and the start of a word counts more", () => {
  assert.equal(fits(["sun", "moon"], "Sun shaft"), 0);
  assert.ok(fits(["sha"], "Sun shaft") > fits(["haf"], "Sun shaft"));
  assert.ok(fits(["fit"], "Fit the view") > fits(["fit"], "Fit the view to the window"));
  assert.ok(fits(["grease"], "Sun shaft", "where grease is given") > 0);
});

test("copies of a part share a size, and a bought part has none to set", () => {
  const values = valuesOf(program());
  assert.deepEqual(values.filter((v) => v.ref).map((v) => [v.name, v.now]), [
    ["Sun, face width", "10"], ["Planet, face width", "8"], ["Constructor, thread", "M3"]]);
});

test("a size takes a new value, in another unit too", () => {
  const app = program();
  const [first] = rows(app, "sun face 12");
  assert.deepEqual(first.change, { part: "sun", param: "width", value: "12 mm" });
  assert.equal(rows(app, "sun face 1.2 cm")[0].change.value, "12 mm");
  assert.ok(rows(app, "sun face 12 kg")[0].change.bad);
});

test("a setting keeps its unit and its spread, and a range is left to its field", () => {
  const app = program();
  assert.deepEqual(rows(app, "running time 200")[0].change, { path: ["duty", "life"], value: "200 h" });
  assert.deepEqual(rows(app, "stall torque 0.8")[0].change, { path: ["drive", "motor_torque"], value: "0.8 N*m +/- 0.05 N*m" });
  assert.deepEqual(rows(app, "output torque moment 2")[0].change, { path: ["load", "0", "moment"], value: "2 N*m" });
  assert.match(rows(app, "room temperature 30")[0].change.bad, /range/);
  assert.ok(!valuesOf(app).some((v) => v.path?.includes("direction")));
});

test("a part with a number in its name is found by it", () => {
  assert.ok(rows(program(), "planet 2").some((r) => r.place?.ref.name === "planet[1]"));
});

test("a command is found by its name and by what it does, those that can be done first", () => {
  const app = program();
  assert.equal(rows(app, "add a load")[0].command.id, "load");
  assert.ok(rows(app, "centre of mass").some((r) => r.command?.id === "mass"));
  const able = rows(app, "save").map((r) => r.command).filter(Boolean).map((c) => app.can(c.id));
  assert.deepEqual(able, [...able].sort((a, b) => b - a));
  assert.deepEqual(rows(app, "xyzzy"), []);
});

test("with nothing typed the open tab is offered", () => {
  const [, [name, items]] = found(program(), "");
  assert.equal(name, "Set up");
  assert.ok(items.some((r) => r.command.id === "drive"));
});

test("failures are found once there is a result", () => {
  const result = { report: { ranking: [{ mode: "sun_shaft.wear", name: "Sun shaft wears", reserve: { median: 0.8 } }] } };
  assert.equal(placesOf({ design, loadcase, result }).at(-1).note, "0.80×");
});

test("the search says where a command is found", () => {
  assert.equal(WHERE.get("drive"), "Set up");
  assert.equal(WHERE.get("recent"), "File");
});

test("with no design open the search finds commands and nothing else", () => {
  const app = { state: { design: null, workspace: "design" }, has: () => true, can: () => true };
  assert.deepEqual(valuesOf(app), []);
  const [, , commands] = found(app, "open").map(([, rows]) => rows).sort((a, b) => a.length - b.length);
  assert.ok(commands.some(({ command }) => command.id === "open"));
  assert.ok(found(app, "").length);
  assert.deepEqual(COMMANDS.find((c) => c.id === "search").needs, ["free"]);
});

test("a word with a hyphen is found as the command writes it", () => {
  assert.ok(fits(["run-up"], "Run-up Run-up and impact") > 0);
});
