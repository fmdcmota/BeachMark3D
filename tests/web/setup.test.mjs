import assert from "node:assert/strict";
import { test } from "node:test";

import {
  display,
  driveSummary,
  dutySummary,
  runsSaid,
  isSpread,
  keepBound,
  spoken,
  switchKind,
  gearSizes,
  getPath,
  joinPath,
  linkProblem,
  loadSummary,
  parseQuantity,
  problemList,
  problemText,
  progress,
  quotePath,
  requiredPaths,
  resolveRef,
  said,
  setPath,
  shownText,
  splitPath,
  storedText,
  unitDims,
} from "../../src/beachmark3d/web/static/setup.js";
import {
  jointReserve, meshReserve, niceStep, partReserves, reserveCell, rowRef, shownSize, sizeName, useName, worstReserves,
} from "../../src/beachmark3d/web/static/tree.js";

test("paths are read and written without changing the original", () => {
  const before = { joint: { pin: { d: "5 mm" } } };
  const after = setPath(before, "joint.pin.length", "8 mm");
  assert.equal(getPath(after, "joint.pin.length"), "8 mm");
  assert.equal(before.joint.pin.length, undefined);
  assert.deepEqual(setPath(after, "joint.pin.d", undefined).joint.pin, { length: "8 mm" });
  assert.deepEqual(setPath({}, "load.0.force", "3 N"), { load: [{ force: "3 N" }] });
  assert.equal(getPath({ joint: { "a b": { d: 1 } } }, 'joint."a b".d'), 1);
});

test("a unit is checked by its dimensions", () => {
  // N*m is kg m2 s-2: length 2, mass 1, time -2.
  assert.deepEqual(unitDims("N*m"), [2, 1, -2, 0, 0]);
  // mm3/N/m is m3 per kg m2 s-2: length 1, mass -1, time 2.
  assert.deepEqual(unitDims("mm3/N/m"), [1, -1, 2, 0, 0]);
  assert.equal(unitDims("furlong"), null);
});

test("quantities take their own unit or the one beside the field", () => {
  assert.deepEqual(parseQuantity("5", "mm"), { kind: "number", number: 5, unit: "mm" });
  assert.deepEqual(parseQuantity("0.8 N*m", "N*m"), { kind: "number", number: 0.8, unit: "N*m" });
  assert.equal(parseQuantity("2 kN", "N").kind, "number");
  assert.equal(parseQuantity("5 mm +/- 0.1", "mm").kind, "number");
  assert.equal(parseQuantity("=rod.thick", "mm").ref, "rod.thick");
  assert.equal(parseQuantity("", "mm").kind, "empty");
  assert.match(parseQuantity("5 N", "mm").message, /like mm/);
  assert.match(parseQuantity("3 Nm", "N*m").message, /N\*m/);
  assert.equal(parseQuantity("1,5", "mm").kind, "bad");
  assert.equal(parseQuantity("wide", "mm").kind, "bad");
});

test("what is typed and what is shown", () => {
  assert.equal(storedText("5", "mm"), "5 mm");
  assert.equal(storedText("2 cm", "mm"), "2 cm");
  assert.equal(storedText("12", ""), "12");
  assert.equal(storedText("  ", "mm"), undefined);
  assert.equal(storedText("=rod.thick", "mm"), "=rod.thick");
  assert.deepEqual(shownText("16 mm", "mm"), { text: "16", suffix: "mm" });
  assert.deepEqual(shownText("2 cm", "mm"), { text: "2 cm", suffix: "" });
});

test("a reference finds the size, dots in the size name included", () => {
  const design = { bodies: [{ name: "wheel", params: [{ name: "gear.teeth", value: 40 }] }] };
  assert.equal(resolveRef(design, "wheel.gear.teeth").value, 40);
  assert.equal(resolveRef(design, "wheel.face"), null);
});

const schema = {
  interfaces: {
    plain_pin: {
      dims: { d: { required: true }, length: { required: true }, h: {} },
      roles: ["pin"],
    },
  },
};

test("progress counts asks and required fields once each", () => {
  const loadcase = {
    drive: { joint: "a", speed: "60 rpm" },
    no_external_load: true,
    joint: { pin: { type: "plain_pin", d: "5 mm" } },
  };
  const asks = [{ path: "duty.life" }, { path: "joint.pin.length" }, { path: "joint.pin.pin" }];
  // Questions: drive.joint, drive.speed, duty.life, pin.d, pin.length, pin.pin. Three are set.
  const out = progress(asks, loadcase, schema);
  assert.equal(out.total, 6);
  assert.equal(out.done, 3);
  assert.deepEqual(out.open.sort(), ["duty.life", "joint.pin.length", "joint.pin.pin"]);
});

test("choices drop the questions they make pointless", () => {
  const asks = [{ path: "drive.speed" }, { path: "load.0.force" }];
  const sweep = { drive: { joint: "a", stroke_time: "1 s" }, no_external_load: true };
  // drive.joint, sweep, stroke_time, duty.life: the speed and the load are not asked.
  assert.equal(progress(asks, sweep, schema).total, 4);
  assert.deepEqual(requiredPaths({}, schema), ["drive.joint", "drive.speed", "duty.life", "load"]);
});

test("a load without a direction and a word for a number are still to be answered", () => {
  const loadcase = {
    drive: { joint: "a", speed: "fast" }, duty: { life: "200 h" },
    load: [{ name: "push", body: "ram", force: "=ram.push" }],
  };
  assert.deepEqual(progress([], loadcase, schema).open, ["drive.speed", "load.0.direction"]);
  loadcase.drive.speed = "-30 rpm";
  loadcase.load[0].direction = "against_motion";
  assert.deepEqual(progress([], loadcase, schema).open, []);
});

test("gear meshes and checked parts ask for what the design does not give", () => {
  const loadcase = { gear: { mesh: { joint_a: "a" } }, part: { rod: { type: "link" } } };
  const required = { required: true };
  const members = { link: { dims: { width: required, edge: {} } } };
  const gears = { dims: { teeth_a: required, teeth_b: required, face_width: required } };
  // Joint a turns a shaft with a 20 tooth gear fixed to it, so teeth_a is known.
  const design = {
    joints: [
      { name: "a", kind: "revolute", parent: "base", child: "shaft" },
      { name: "f", kind: "fixed", parent: "shaft", child: "pinion" },
    ],
    bodies: [{ name: "pinion", params: [], gear: { teeth: 20 } }],
  };
  assert.equal(gearSizes(design, loadcase.gear.mesh, "mesh").teeth_a, 20);
  const paths = requiredPaths(loadcase, { members, gears }, false, design);
  assert.deepEqual(paths.filter((p) => /^(gear|part)/.test(p)), [
    "gear.mesh.joint_a", "gear.mesh.joint_b", "gear.mesh.teeth_b", "gear.mesh.face_width",
    "part.rod.from", "part.rod.to", "part.rod.width",
  ]);
});

test("parts nobody checked are marked, and a stalled motor blames no part", () => {
  const row = { mode: "drive.stall", part: "crank", reserve: { median: 0.5, unlimited: {} } };
  const out = worstReserves({
    places: { "drive.stall": { kind: "drive", joint: "crank_pin", body: "crank" } },
    report: {
      ranking: [row],
      not_assessed: [{ where: "bodies", names: ["base", "ram"] }, { where: "slide" }],
    },
  });
  assert.equal(Object.keys(out.joint).length, 0);
  assert.deepEqual([...out.gaps.keys()].sort(), ["base", "ram", "slide"]);
});

test("a reserve cell says how near each row is to failing", () => {
  const reserves = new Map([["ram", Infinity], ["rod", 0.724], ["pin", 1.2]]);
  const { gaps } = worstReserves({ report: { not_assessed: [
    { where: "rod", title: "Buckling", reason: "no length given" },
    { where: "base", title: "Fatigue", reason: "no <material>" },
  ] } });
  const cell = (name, stale) => reserveCell(name, reserves, gaps, stale);
  assert.match(cell("ram"), />no limit</);
  assert.match(reserveCell("lid", new Map([["lid", 40]]), gaps), />>10\u00d7</);
  assert.doesNotMatch(cell("ram"), /fails|near|partly/);
  assert.match(cell("rod"), /class="fails">0\.72\u00d7</);
  assert.match(cell("rod"), /data-tip="Partly assessed\. Buckling: no length given"/);
  assert.match(cell("pin"), /class="near">1\.2\u00d7</);
  assert.match(cell("base"), /class="unknown">not assessed</);
  assert.match(cell("base"), /Fatigue: no &lt;material&gt;/);
  // Out of date: the number stays, without the colour of a state.
  assert.match(cell("rod", true), /class="quiet">0\.72\u00d7</);
  assert.doesNotMatch(cell("rod", true), /fails|near/);
});

test("a joint's reserve counts for both parts that it joins", () => {
  const joints = [
    { name: "pin", parent: "crank", child: "rod" },
    { name: "base.ground", parent: "world", child: "base" },
  ];
  const worst = { joint: new Map([["pin", 0.8], ["base.ground", 3]]), body: new Map([["rod", 0.5]]) };
  assert.deepEqual([...partReserves(joints, worst)], [["rod", 0.5], ["crank", 0.8], ["base", 3]]);
});

test("a failure is shown on the row of its part, joint or gear pair", () => {
  const places = {
    "rod.yield": { kind: "body", name: "rod", body: "rod" },
    "pin.wear": { kind: "joint", name: "pin", body: "rod" },
    "pair.a": { kind: "mesh", name: "pair", body: "small" },
    "drive.stall": { kind: "drive", name: "main", body: "crank" },
  };
  const at = (name) => rowRef({ kind: "mode", name }, places);
  assert.deepEqual(at("rod.yield"), { kind: "body", name: "rod" });
  assert.deepEqual(at("pin.wear"), { kind: "joint", name: "pin" });
  assert.deepEqual(at("pair.a"), { kind: "mesh", name: "pair" });
  assert.deepEqual(at("drive.stall"), { kind: "joint", name: "main" });
  assert.equal(at("gone"), null);
});

test("names with dots keep their place in a path", () => {
  const path = joinPath(["joint", "press.crank_pin", "d"]);
  assert.equal(path, 'joint."press.crank_pin".d');
  assert.equal(quotePath("joint.press.crank_pin.d"), path);
  assert.equal(quotePath("joint.crank_pin.d"), "joint.crank_pin.d");
  assert.equal(quotePath("load.0.force"), "load.0.force");
  const loadcase = setPath({ joint: {} }, path, "5 mm");
  assert.deepEqual(loadcase, { joint: { "press.crank_pin": { d: "5 mm" } } });
  assert.equal(getPath(loadcase, path), "5 mm");
  // A name from a file may hold anything.
  assert.deepEqual(splitPath(joinPath(["part", 'a"b.c\\', "d"])), ["part", 'a"b.c\\', "d"]);
});

test("a problem leads to the field it names", () => {
  assert.equal(linkProblem("[joint.crank_pin].d: needs a unit"), "joint.crank_pin.d");
  assert.equal(linkProblem("[joint.crank_pin]: type is missing: choose"), "joint.crank_pin.type");
  assert.equal(linkProblem("[drive].speed: must not be zero"), "drive.speed");
  assert.equal(linkProblem("[duty]: life is missing"), "duty.life");
  assert.equal(linkProblem("[[load]] 2 (pull).body: unknown body"), "load.1.body");
  assert.equal(linkProblem("[[load]]: no load given"), "load");
  assert.equal(linkProblem("the file is empty"), null);
});

test("a problem at its field does not repeat the field's name", () => {
  assert.equal(problemText("[joint.crank_pin].d: needs a unit"), "Needs a unit");
  assert.equal(problemText("[[load]] 2 (pull).body: unknown body"), "Unknown body");
  assert.equal(problemText("[drive]: speed is missing"), "Speed is missing");
  assert.equal(problemText("[drive]: give sweep with stroke_time"), "Give sweep with stroke time");
  assert.match(problemText("[[load]]: none, or write no_external_load = true"), /Nothing pushes on it$/);
});

test("each row takes its worst reserve", () => {
  const row = (mode, part, median) => ({ mode, part, reserve: { median, unlimited: {} } });
  const out = worstReserves({
    report: {
      ranking: [row("pin.wear", "rod", 2), row("pin.shear", "crank", 0.5)],
      not_assessed: [{ where: "rail" }],
    },
    places: {
      "pin.wear": { kind: "joint", name: "pin", body: "rod" },
      "pin.shear": { kind: "joint", name: "pin", body: "crank" },
    },
  });
  assert.equal(out.joint.get("pin"), 0.5);
  assert.equal(out.body.get("rod"), 2);
  assert.ok(out.gaps.has("rail"));
  // The mesh "pair" takes the weaker of its two gears.
  const teeth = worstReserves({ report: { ranking: [
    { mode: "pair.a", where: "pair", part: "small", reserve: { median: 3 } },
    { mode: "pair.b", where: "pair", part: "large", reserve: { median: 5 } },
  ] } });
  const mesh = { name: "pair", part_a: "small", part_b: "large" };
  assert.equal(meshReserve(mesh, teeth).get("pair"), 3);
  // (25 - 8) / 200 = 0.085, rounded up to 0.1.
  assert.equal(niceStep(8, 25), 0.1);
});

test("a reserve without limit stays unlimited, and any limit beats it", () => {
  const row = (mode, where, median, unlimited) =>
    ({ mode, where, part: "rod", reserve: { median, unlimited: { median: unlimited } } });
  const out = worstReserves({ report: { ranking: [
    row("a.x", "a", null, true), row("a.y", "a", null, true),
    row("b.x", "b", null, true), row("b.y", "b", 40, false),
  ] } });
  assert.equal(out.joint.get("a"), Infinity);
  assert.equal(out.joint.get("b"), 40);
});

test("a range is typed in words or in two ends, and shown behind the value", () => {
  assert.deepEqual(parseQuantity("25 (15 to 35)", "degC"), { kind: "number", number: 25, unit: "degC", low: 15, high: 35 });
  assert.equal(parseQuantity("25 (15 or 35)", "degC").kind, "bad");
  const stored = storedText("25 (15 to 35)", "degC");
  assert.deepEqual(stored, { value: "25 degC", low: "15 degC", high: "35 degC" });
  const shown = display(stored, "degC");
  assert.deepEqual([shown.rest, shown.spread, shown.full, shown.unit], ["25", "15 to 35", "25 (15 to 35)", "degC"]);
  // A bare spread takes the field's unit too, and a share stays a share.
  assert.equal(storedText("30 +/- 5", "N"), "30 N +/- 5 N");
  assert.equal(storedText("30 +/- 10%", "N"), "30 N +/- 10%");
  const spread = display("30 N +/- 5 N", "N");
  assert.deepEqual([spread.rest, spread.spread, spread.full], ["30", "± 5", "30 +/- 5"]);
});

test("a value that follows the design shows its number at rest", () => {
  const design = { bodies: [{ name: "crank", params: [{ name: "pin_d", value: 5, unit: "mm" }] }] };
  const shown = display("=crank.pin_d", "mm", design);
  assert.deepEqual([shown.rest, shown.full, shown.ref], ["5", "=crank.pin_d", "crank.pin_d"]);
  assert.equal(said("=crank.pin_d", "mm", design), "5 mm");
});

test("a closed group says what is set", () => {
  const design = { joints: [{ name: "main_bearing", kind: "revolute" }] };
  assert.equal(driveSummary({ joint: "main_bearing", speed: "60 rpm", motor_torque: "0.8 N*m" }, design),
    "Main bearing, 60 rpm, 0.8 N·m");
  assert.equal(loadSummary({ load: [{ name: "press force", force: "30 N" }] }), "Press force 30 N");
  assert.equal(loadSummary({ no_external_load: true }), "nothing pushes on it");
});

test("problems are listed by the names and words of the fields", () => {
  const app = { state: {
    loadcase: { load: [{ name: "press force" }], joint: { crank_pin: { type: "plain_pin" } } },
    schema,
    problems: ["[[load]] 1 (press force): body is missing. Valid: a, b",
      "[[load]] 1 (press force).force: cannot read 'abc'", "[joint.crank_pin].d: needs a unit",
      "loadcase.toml was not used: [drive]: speed is missing"],
  } };
  const found = problemList(app);
  assert.deepEqual(found.map((p) => p.path), ["load.0.body", "load.0.force", "joint.crank_pin.d", null]);
  assert.deepEqual(found.map((p) => p.label), ["Press force, part it acts on", "Press force, force", "Crank pin, d", ""]);
  assert.deepEqual(found.slice(0, 2).map((p) => p.text), ["Choose the part it acts on", "'abc' is not a number"]);
});

test("the motor counts on the joint it turns, and on no part", () => {
  const row = (mode, median) => ({ mode, where: "motor", part: "crank", reserve: { median, unlimited: {} } });
  const worst = worstReserves({ report: {
    loads: { drive: { joint: "main_bearing" } },
    ranking: [row("drive.stall", 1.4), { ...row("main_bearing.wear", 12), where: "main_bearing" }],
  } });
  const { reserves, tip } = jointReserve("main_bearing", worst);
  assert.equal(reserves.get("main_bearing"), 1.4);
  assert.equal(tip, "Motor stalls");
  assert.equal(partReserves([{ name: "main_bearing", parent: "world", child: "crank" }], worst).get("crank"), 12);
  assert.equal(jointReserve("crank_pin", worst).tip, "");
});

test("a size is named in a sentence by its part and its label", () => {
  const app = { state: { design: { bodies: [{ name: "rod", params: [
    { name: "thick", label: "Thickness" }, { name: "bore", label: "M3 bore" }, { name: "eye_od", label: "eye_od" },
  ] }] } } };
  assert.equal(sizeName(app, "rod", "thick"), "the rod's thickness");
  assert.equal(sizeName(app, "rod", "bore"), "the rod's M3 bore");
  assert.equal(sizeName(app, "rod", "eye_od"), "the rod's eye od");
});

test("a size shows what the server drew, unless it was typed or has just been taken back", () => {
  assert.equal(shownSize(undefined, 7, 5, false), 7);
  assert.equal(shownSize("9 mm", 7, 5, false), 9);
  assert.equal(shownSize(undefined, 9, 6, true), 6);
  assert.equal(useName("leg[2]"), "leg");
  assert.equal(useName("stand.foot"), "stand.foot");
});

test("a load keeps its force while it is a moment", () => {
  const kept = {};
  const moment = switchKind({ name: "press", force: "30 N" }, "moment", kept);
  assert.equal(moment.moment, undefined);
  assert.deepEqual(switchKind({ ...moment, moment: "2 N*m" }, "force", kept), { name: "press", force: "30 N" });
  assert.equal(switchKind({ force: "30 N" }, "moment", kept).moment, "2 N*m");
});

test("a range on the speed is seen and said in words", () => {
  const speed = { value: "60 rpm", low: "50 rpm", high: "70 rpm" };
  assert.ok(isSpread(speed));
  assert.ok(isSpread("60 rpm +/- 5 rpm"));
  assert.ok(!isSpread("60 rpm"));
  assert.equal(spoken(speed, "rpm"), "60 rpm (50 to 70)");
});

test("a least value on its own is shown and kept", () => {
  const stored = { value: "0.8 N*m", low: "0.6 N*m" };
  assert.equal(display(stored, "N*m").spread, "from 0.6");
  assert.equal(display(stored, "N*m").full, "0.8");
  assert.deepEqual(keepBound(stored, "0.9 N*m"), { value: "0.9 N*m", low: "0.6 N*m" });
  assert.equal(keepBound(stored, undefined), undefined);
  assert.equal(keepBound({ ...stored, high: "1 N*m" }, "0.9 N*m"), "0.9 N*m");
});

test("running time says what runs and rests come to", () => {
  const duty = { life: "200 h", runs_for: "60 s", rests_for: "4 min" };
  assert.equal(dutySummary(duty), "200 h, 60 s on, 4 min off");
  assert.equal(runsSaid(duty), "200 h of running is 12,000 runs, spread over 1,000 h.");
  assert.equal(runsSaid({ life: "200 h" }), "");
  assert.ok(requiredPaths({ duty: { runs_for: "60 s" }, drive: { joint: "a" } }, {}).includes("duty.rests_for"));
});
