// node --test tests/web/import.test.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import {
  fromParts,
  alike, cylinders, drawings, groundOf, likelyOpen, looseParts, moverOf, nearest, orderRows, sentence, sameAssembly
} from "../../src/beachmark3d/web/static/import.js";
import { createApp, NATIVE_WORDS } from "../../src/beachmark3d/web/static/store.js";

globalThis.FileList = class {};
globalThis.matchMedia = () => ({ matches: true });
globalThis.requestAnimationFrame = (fn) => setTimeout(fn);

let server;
let calls;
globalThis.fetch = async (url, { body }) => {
  const action = url.slice("api/".length);
  calls.push([action, JSON.parse(body)]);
  const answer = await server[action](JSON.parse(body));
  return { json: async () => ({ ok: true, ...answer }) };
};
beforeEach(() => (calls = []));

const proposal = (id, trust, parts, more = {}) => ({ id, trust, parts, kind: "revolute", state: "open", ...more });
const list = [
  proposal("p1", "likely", ["base", "arm[1]"], { like: "p1" }),
  proposal("p2", "check", ["base", "rod"]),
  proposal("p3", "likely", ["base", "arm[2]"], { like: "p1" }),
  proposal("p4", "ask", ["arm[1]", "pin"], { kind: "fixed" }),
  proposal("p5", "likely", ["base", "lid"], { state: "rejected" }),
];
const fixed = (parent, child) => ({ parent, child, kind: "fixed" });
const design = (joints) => ({ joints, bodies: ["base", "arm[1]", "arm[2]", "pin"].map((name) => ({ name })) });

test("what must be asked is listed first, then what is to be checked", () => {
  assert.deepEqual(orderRows(list).map((p) => p.id), ["p4", "p2", "p1", "p3", "p5"]);
});

test("what a newer file left in doubt comes before all", () => {
  assert.equal(orderRows([...list, proposal("p6", "likely", ["base", "pin"], { look: true })])[0].id, "p6");
});

test("accepting the likely ones leaves check and ask alone, and what was decided", () => {
  assert.deepEqual(likelyOpen(list), ["p1", "p3"]);
});

test("copies of a part have joints alike", () => {
  assert.deepEqual(alike(list, list[0]).map((p) => p.id), ["p3"]);
});

test("a newer file of the same assembly is known by its name or its parts", () => {
  const open = { bodies: [{ name: "frame" }, { name: "pin[0]" }, { name: "pin[1]" }], imported: { file: "press v1.STEP" } };
  assert.ok(sameAssembly(open, "press v2.step", [{ name: "other" }]));
  assert.ok(sameAssembly(open, "x.step", [{ name: "pin" }, { name: "new" }]));
  assert.ok(!sameAssembly(open, "winch.step", [{ name: "drum" }, { name: "shaft" }]));
});

test("a part is loose until joints tie it to what stands still", () => {
  assert.equal(groundOf(design([])), null);
  assert.deepEqual(looseParts(design([])), []); // nothing is said before the frame is chosen
  const some = design([fixed("world", "base"), { parent: "base", child: "arm[1]", kind: "revolute" }]);
  assert.equal(groundOf(some), "base");
  assert.deepEqual(looseParts(some), ["arm[2]", "pin"]);
  assert.deepEqual(looseParts(design([fixed("world", "base"), fixed("arm[1]", "base"), fixed("pin", "arm[1]"),
    fixed("arm[2]", "pin")])), []);
});

test("the part that moves is the one away from the frame", () => {
  const some = design([fixed("world", "base")]);
  assert.equal(moverOf(some, "base", ["arm[1]", "base"]), "arm[1]");
  assert.equal(moverOf(some, "base", ["arm[1]", "pin"]), "pin");
  assert.equal(moverOf(some, "base", ["arm[1]", "pin"], "pin", "fixed"), "arm[1]");
  const chain = { ...some, proposals: [proposal("a", "likely", ["arm[1]", "base"]), proposal("b", "likely", ["pin", "arm[1]"])] };
  assert.equal(moverOf(chain, "base", ["pin", "arm[1]"]), "pin"); // further from the frame
  assert.equal(sentence(proposal("x", "ask", ["base", "arm[1]"]), some, "base"), "Arm 2 turns on base");
});

const files = {
  "a.json": JSON.stringify({ bodies: { base: { drawing: "parts/base.mesh" } } }),
  "parts/base.mesh": JSON.stringify({ cylinders: [[10, 0, 0, 0, 0, 1, 4, 0, 6, 1, 1], [30, 0, 0, 0, 0, 1, 2, 0, 6, 0, 1]] }),
};

test("an axis is picked from a round face, where the part stands", () => {
  const meshes = drawings(files, "a.json");
  const placed = { bodies: [{ name: "base", placement: { pos: [0, 0, 100], quat: [0, 0, 0, 1] } }] };
  const found = cylinders(placed, meshes, ["base"]);
  assert.deepEqual(found.map((c) => c.at), [[10, 0, 103], [30, 0, 103]]);
  assert.equal(found[0].text, "Base: hole 8 mm, along Z");
  assert.equal(nearest(found, [32, 0, 101]), 1);
  assert.equal(nearest(found, [6, 0, 101]), 0);
});

test("a STEP file is handed on, and a SolidWorks file is told what to do", async () => {
  server = {};
  const app = createApp();
  const read = [];
  app.importStep = (name, text) => read.push([name, text]);
  await app.openFiles({ "Gripper.STEP": "ISO-10303-21;" });
  assert.deepEqual(read, [["Gripper.STEP", "ISO-10303-21;"]]);
  let said;
  app.on("error", (error) => (said = error.message));
  await app.openFiles({ "gripper.SLDASM": "binary" });
  assert.equal(said, NATIVE_WORDS);
  assert.match(said, /File, Save As, STEP AP214/);
  assert.equal(calls.length, 0);
});

const answer = (files) => ({
  design: {
    name: "a", main: "a.json", bodies: [], meshes: [], motion: null, proposals: list, imported: {},
    joints: JSON.parse(files["a.json"]).joints,
  },
  draft: {},
});

test("a joint enters the setup only when it is decided, and that can be taken back", async () => {
  const json = (joints) => ({ "a.json": JSON.stringify({ joints }) });
  server = {
    open: ({ files }) => answer(files),
    decide: () => ({ files: json([fixed("world", "base")]), loose: [] }),
  };
  const app = createApp();
  await app.openImported(json([]), "a.json");
  assert.deepEqual(app.state.design.joints, []); // proposals are not joints
  assert.ok(!calls.some(([action]) => action === "decide"));
  await app.decide({ p1: { state: "accepted" } }, "Accepted 1 joint", { ground: "base" });
  const [, sent] = calls.find(([action]) => action === "decide");
  assert.deepEqual([sent.ground, sent.answers.p1.state], ["base", "accepted"]);
  assert.equal(app.state.design.joints.length, 1);
  assert.equal(app.undoName(), "Accepted 1 joint");
  app.undo();
  await new Promise((done) => setTimeout(done, 250));
  assert.equal(app.state.design.joints.length, 0);
  assert.equal(app.state.files["a.json"], json([])["a.json"]);
});

test("a design with parts that nothing holds is not tested", async () => {
  server = { open: ({ files }) => answer(files) };
  const app = createApp();
  await app.openImported({ "a.json": '{"joints": []}' }, "a.json");
  app.blocked = () => "Say what stands still first";
  let said;
  app.on("said", (text) => (said = text));
  await app.run();
  assert.equal(said, "Say what stands still first");
  assert.ok(!calls.some(([action]) => action === "run"));
});

test("a joint takes the materials of its parts where none is given for it", () => {
  const made = {
    bodies: [{ name: "base" }, { name: "pin" }],
    joints: [{ name: "pin on base", parent: "base", child: "pin" }],
  };
  const loadcase = {
    part: { base: { material: "PLA" }, pin: { material: "PETG" } },
    joint: { "pin on base": { type: "plain_pin" } },
  };
  assert.deepEqual(fromParts(made, loadcase).map((e) => [e.path[2], e.value]).sort(), [["bush", "PLA"], ["pin", "PETG"]]);
  loadcase.joint["pin on base"] = { type: "plain_pin", pin: "stainless 304", bush: "PLA" };
  assert.deepEqual(fromParts(made, loadcase), []); // what was said stays
});

test("the step a line names is known again only while it is the last", async () => {
  server = { open: ({ files }) => answer(files), decide: () => ({ files: { "a.json": '{"joints": []}' }, loose: [] }) };
  const app = createApp();
  await app.openImported({ "a.json": '{"joints": []}' }, "a.json");
  await app.decide({}, "Accepted 4 likely joints");
  const named = app.lastStep();
  assert.equal(named.label, "Accepted 4 likely joints");
  app.setLoadcase("drive.joint", "arm on base");
  assert.notEqual(app.lastStep(), named); // so the line and its Undo go
});
