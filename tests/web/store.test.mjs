// node --test tests/web/store.test.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { getPath, setPath } from "../../src/beachmark3d/web/static/setup.js";
import { createApp, filled } from "../../src/beachmark3d/web/static/store.js";

globalThis.FileList = class {};
globalThis.matchMedia = () => ({ matches: true });
globalThis.requestAnimationFrame = (fn) => setTimeout(fn);

let server; // action -> (payload) => answer, or a promise of one
let calls;
let saved;
globalThis.fetch = async (url, { body }) => {
  const action = url.slice("api/".length);
  const payload = JSON.parse(body);
  calls.push([action, payload]);
  const answer = await server[action](payload);
  return { json: async () => ({ ok: true, ...answer }) };
};
globalThis.document = { createElement: () => ({ click() { saved.push(this.download); } }) };
URL.createObjectURL = () => "blob:";
URL.revokeObjectURL = () => {};

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const box = (x) => ({
  op: "extrude", height: 10, frame: I,
  region: { op: "polygon", points: [[0, 0], [x, 0], [x, 10], [0, 10]] },
});
const wait = (ms = 0) => new Promise((r) => setTimeout(r, ms));
const later = () => {
  let done;
  let failed;
  const promise = new Promise((yes, no) => ([done, failed] = [yes, no]));
  return { promise, done, failed };
};

/** A design of one part whose width is a size, with the draft measured from it. */
function opened(payload, name = "arm") {
  const own = Object.hasOwn(payload.params, name) ? payload.params[name] : {};
  const width = parseFloat(own.width ?? "5");
  return {
    design: {
      name: "Thing", main: "main.asm.txt", joints: [], meshes: [], motion: null,
      bodies: [{ name, part: `${name}.part.txt`, shape: box(width), shape_complete: true, mass_g: null,
        params: [{ name: "width", value: width, unit: "mm" }] }],
    },
    draft: { joint: { pin: { type: "plain_pin", d: `${width} mm`, length: "8 mm" } } },
    draft_notes: [{ path: "joint.pin.d", from: "measured" }, { path: "joint.pin.length", from: "measured" }],
    asks: [], schema: {}, problems: [],
  };
}

const answer = () => ({
  report: { design: "Thing", changes: [] }, edits: [], html: "<!doctype html>as run", motion: null,
});

beforeEach(() => {
  calls = [];
  saved = [];
  server = { open: (p) => opened(p), run: answer, move: () => ({ motion: null }) };
});

async function start(name) {
  const app = createApp();
  if (name) server.open = (p) => opened(p, name);
  await app.openDesign({ "main.asm.txt": "x" }, { main: "main.asm.txt" });
  return app;
}
const d = (app) => app.state.loadcase.joint.pin.d;
const sent = (action) => calls.filter(([a]) => a === action).map(([, p]) => p);

test("a drafted size follows the part, a typed one stays", async () => {
  const app = await start();
  app.setLoadcase("joint.pin.length", "12 mm");
  app.setParam("arm", "width", "8 mm");
  await wait(200);
  assert.equal(d(app), "8 mm");
  assert.equal(app.state.loadcase.joint.pin.length, "12 mm");
  app.setLoadcase("joint.pin.d", "6 mm");
  app.setParam("arm", "width", "9 mm");
  await wait(200);
  assert.equal(d(app), "6 mm");
});

test("an applied value stays and is marked as no longer measured", async () => {
  const app = await start();
  await app.applyChange({ edits: [{ path: ["joint", "pin", "d"], value: "7 mm" }] });
  assert.equal(d(app), "7 mm");
  assert.ok(app.state.typed.has("joint.pin.d"));
  assert.ok(!app.state.typed.has("joint.pin.length"));
  app.setParam("arm", "width", "8 mm");
  await wait(200);
  assert.equal(d(app), "7 mm");
});

test("a test waits for the part to be read again, and does not start if that fails", async () => {
  const app = await start();
  const slow = later();
  server.open = async (p) => (await slow.promise, opened(p));
  app.setParam("arm", "width", "20 mm");
  await wait(150); // the part is now being read
  const run = app.run();
  await wait(20);
  assert.equal(sent("run").length, 0);
  slow.done();
  await run;
  assert.equal(Math.round(sent("run")[0].masses.arm.volume_mm3), 2000);
  assert.equal(sent("run")[0].loadcase.joint.pin.d, "20 mm");

  server.open = () => ({ ok: false, error: "no" });
  app.setParam("arm", "width", "30 mm");
  await wait(150);
  await app.run();
  await app.run();
  assert.equal(sent("run").length, 1);
  assert.equal(app.state.error, "no");
  assert.ok(app.state.stale);
});

test("the saved report is the test on the screen, or none", async () => {
  const app = await start();
  await app.run();
  calls.length = 0;
  app.state.view.samples = 1500;
  app.exportHtml();
  assert.deepEqual(saved, ["Thing, test 1 report.html"]);
  assert.equal(calls.length, 0);
  app.setLoadcase("joint.pin.d", "9 mm");
  app.exportHtml();
  assert.equal(saved.length, 1);
  assert.match(app.state.error, /out of date/);
});

test("the results are saved as data, with what the page found about each change", async () => {
  const app = await start();
  await app.run();
  saved.length = 0;
  let written;
  const { createObjectURL } = URL;
  URL.createObjectURL = (blob) => ((written = blob), "blob:");
  app.state.result.report.changes = [
    { parameter: "pin.length", edits: [{ part: "arm" }], collides: [["arm", "base"]] },
    { parameter: "pin.d", edits: [] },
  ];
  await app.exportJson();
  URL.createObjectURL = createObjectURL;
  assert.deepEqual(saved, ["Thing, test 1 results.json"]);
  const { changes } = JSON.parse(await written.text());
  assert.deepEqual(changes, [
    { parameter: "pin.length", runs_into: [["arm", "base"]] },
    { parameter: "pin.d", runs_into: null }, // nobody looked, which is not the same as none
  ]);
});

test("only the action that is under way clears its own state", async () => {
  const app = await start();
  const first = later();
  const second = later();
  server.run = () => first.promise;
  const one = app.run();
  await wait(20);
  await app.openDesign({ "main.asm.txt": "y" }, { main: "main.asm.txt" });
  assert.equal(app.state.busy, null);
  server.run = () => second.promise;
  const two = app.run();
  await wait(20);
  first.done(answer());
  await one;
  assert.equal(app.state.busy, "Testing");
  assert.equal(app.state.result, null);
  // A file that cannot be read says nothing about the test still running.
  server.open = () => ({ ok: false, error: "bad file" });
  await app.openFiles({ "other.asm.txt": "z" });
  assert.equal(app.state.busy, "Testing");
  second.done(answer());
  await two;
  assert.equal(app.state.busy, null);
});

test("a part may be called what an object already has", async () => {
  for (const name of ["constructor", "__proto__", "toString"]) {
    server = { open: (p) => opened(p, name), run: answer };
    const app = await start(name);
    assert.ok(app.solids.has(name), name);
    app.setParam(name, "width", "8 mm");
    await wait(200);
    assert.equal(sent("open").at(-1).params && Object.hasOwn(sent("open").at(-1).params, name), true, name);
    assert.equal(Math.round(app.solids.get(name).volume), 800, name);
    app.setParam(name, "width", undefined);
    assert.equal(Object.keys(app.state.params).length, 0, name);
  }
  assert.equal(getPath({ joint: {} }, "joint.constructor.d"), undefined);
  assert.equal(setPath({ joint: {} }, "joint.constructor.d", "1 mm").joint.constructor.d, "1 mm");
  const app = await start();
  app.setLoadcase("joint.constructor.d", "1 mm");
  assert.equal(app.state.loadcase.joint.constructor.d, "1 mm");
  assert.equal(Object.d, undefined);
});

const stl = `solid a
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1 0 0
vertex 0 1 0
endloop
endfacet
endsolid a
`;

test("a good STL is drawn although another one fits no part", async () => {
  const app = await start();
  await app.run();
  await app.openFiles({ "arm.stl": new File([stl], "arm.stl"), "nobody.stl": new File([stl], "nobody.stl") });
  assert.match(app.state.error, /nobody/);
  assert.doesNotMatch(app.state.error, /arm/);
  assert.deepEqual(Object.keys(app.state.meshes), ["arm"]);
  assert.ok(app.state.stale);
  assert.equal(app.solids.get("arm").watertight, false);
});

test("an STL over a part can be taken back, and the steps before it stay", async () => {
  const app = await start();
  app.setLoadcase("joint.pin.d", "6 mm");
  let said;
  app.on("said", (words) => (said = words));
  await app.openFiles({ "arm.stl": new File([stl], "arm.stl") });
  assert.match(said, /Arm now drawn from the STL file/);
  app.undo();
  await wait(50);
  assert.deepEqual(Object.keys(app.state.meshes), []);
  assert.equal(Math.round(app.solids.get("arm").volume), 500);
  assert.equal(d(app), "6 mm");
  app.undo();
  assert.equal(d(app), "5 mm");
});

test("an STL that does not look like its part is asked about first", async () => {
  const app = await start();
  const asked = [];
  let said;
  app.on("said", (words) => (said = words));
  app.askSwap = async (list) => (asked.push(list), asked.length > 1);
  await app.openFiles({ "arm.stl": new File([stl], "arm.stl") });
  assert.equal(asked[0][0].name, "arm");
  assert.equal(asked[0][0].why.length, 2); // not closed, and far smaller
  assert.equal(said, "Arm stays as drawn");
  assert.deepEqual(Object.keys(app.state.meshes), []);
  assert.equal(app.undoName(), null); // nothing was done
  await app.openFiles({ "arm.stl": new File([stl], "arm.stl") });
  assert.deepEqual(Object.keys(app.state.meshes), ["arm"]);
});

test("an STL with no shape in it does not take the part away", async () => {
  const app = await start();
  await app.openFiles({ "arm.stl": new File(["solid a\nendsolid a\n"], "arm.stl") });
  assert.match(app.state.error, /holds no shape/);
  assert.deepEqual(Object.keys(app.state.meshes), []);
  assert.equal(Math.round(app.solids.get("arm").volume), 500);
});

test("a part that a new size leaves undrawn is named, and not tested", async () => {
  const app = await start();
  app.setParam("arm", "width", "0 mm");
  await app.run();
  assert.equal(sent("run").length, 0);
  assert.match(app.state.error, /arm/);
  assert.equal(app.state.refused.part, "arm");
  app.setParam("arm", "width", "4 mm");
  await app.run();
  assert.equal(sent("run").length, 1);
  assert.equal(app.state.refused, null);
});

test("problems of an earlier test go when the design is read again", async () => {
  const app = await start();
  app.state.problems = ["[joint.pin].d: too big"];
  app.setParam("arm", "width", "8 mm");
  await wait(200);
  assert.deepEqual(app.state.problems, []);
});

test("undo brings back the values and the test that belongs to them", async () => {
  const app = createApp();
  await app.openDesign({}, {});
  assert.equal(app.canUndo(), false);
  app.setLoadcase("joint.pin.length", "9 mm");
  await app.run();
  const first = app.state.result;
  app.setLoadcase("joint.pin.length", "12 mm");
  app.setLoadcase("joint.pin.length", "13 mm"); // typed on: one step
  app.setParam("arm", "width", "7 mm");
  await wait(200);
  assert.equal(app.state.stale, true);

  app.undo();
  await wait(200);
  assert.deepEqual(app.state.params, {});
  assert.equal(app.state.design.bodies[0].params[0].value, 5);
  assert.equal(app.state.loadcase.joint.pin.length, "13 mm");
  app.undo();
  assert.equal(app.state.loadcase.joint.pin.length, "9 mm");
  assert.equal(app.state.result, first);
  assert.equal(app.state.stale, false);
  app.redo();
  assert.equal(app.state.loadcase.joint.pin.length, "13 mm");
  assert.equal(app.state.stale, true);
  app.setLoadcase("duty.life", "5 h");
  assert.equal(app.canRedo(), false);
});

test("stop drops the test under way and keeps the results of before", async () => {
  const app = await start();
  await app.run();
  const first = app.state.result;
  const slow = later();
  server.run = () => slow.promise;
  app.setLoadcase("joint.pin.length", "9 mm");
  const run = app.run();
  await wait(20);
  app.stop();
  await wait();
  assert.equal(app.state.busy, null); // this server cannot be told, so nothing is waited for
  slow.done(answer());
  await run;
  assert.equal(app.state.result, first);
  assert.equal(app.state.stale, true);
  server.run = answer;
  await app.run();
  assert.notEqual(app.state.result, first);
});

test("a server that can stop is waited for, and what it still answers is dropped", async () => {
  const app = await start();
  const slow = later();
  const said = [];
  app.on("said", (text) => said.push(text));
  server.run = () => slow.promise;
  server.stop = () => ({});
  const run = app.run();
  await wait(20);
  app.stop();
  await wait();
  assert.equal(app.state.busy, "Testing");
  assert.equal(app.stopping(), true);
  assert.equal(sent("stop")[0].job, sent("run")[0].job);
  slow.done(answer());
  await run;
  assert.deepEqual([app.state.busy, app.state.result, app.state.tests, said], [null, null, [], ["Test stopped"]]);
});

test("the tests are kept with what each was of, and one can be gone back to", async () => {
  const app = await start();
  app.setLoadcase("drive.speed", "60 rpm");
  await app.run();
  app.setLoadcase("drive.speed", "90 rpm");
  app.setParam("arm", "width", "8 mm");
  await wait(200);
  await app.run();
  const [first, second] = app.state.tests;
  assert.deepEqual(second.changed, ["Arm, width 5 → 8 mm", "Speed 60 → 90 rpm"]);
  assert.equal(app.state.against, 1);
  app.backTo(1);
  assert.equal(app.state.result, first.result);
  assert.deepEqual([app.state.loadcase.drive.speed, app.state.params, app.state.stale], ["60 rpm", {}, false]);
  assert.equal(app.state.against, 2);
  app.undo();
  assert.equal(app.state.result, second.result);
  assert.equal(app.state.loadcase.drive.speed, "90 rpm");
});

test("at most forty tests are kept, and another design starts with none until the first comes back", async () => {
  const app = await start();
  for (let i = 0; i < 42; i++) await app.run();
  assert.equal(app.state.tests.length, 40);
  assert.deepEqual([app.state.tests[0].n, app.state.tests.at(-1).n], [3, 42]);
  const kept = app.state.tests;
  app.show(["arm"], false);
  const named = (name) => (server.open = (p) => ({ ...opened(p), design: { ...opened(p).design, name } }));
  named("Other");
  await app.openDesign({ "main.asm.txt": "x" }, { main: "main.asm.txt" });
  assert.deepEqual([app.state.tests, app.state.against, app.state.hidden.size], [[], null, 0]);
  named("Thing");
  await app.openDesign({ "main.asm.txt": "x" }, { main: "main.asm.txt" });
  assert.deepEqual([app.state.tests, app.state.against, app.state.result], [kept, 42, null]);
  await app.run();
  assert.equal(app.state.tests.at(-1).n, 43);
});

test("a test can be given a name of its own, which an empty one takes away", async () => {
  const app = await start();
  await app.run();
  let told = 0;
  app.on("changes", () => told++);
  app.nameTest(1, "  Long pins ");
  assert.deepEqual([app.state.tests[0].name, told], ["Long pins", 1]);
  app.nameTest(1, " ");
  assert.equal(app.state.tests[0].name, "");
  app.nameTest(7, "No such test");
  assert.equal(told, 2);
});

test("loads that come and go are named, and several edits are one step", async () => {
  const app = await start();
  const load = { name: "Drag", force: "3 N" };
  app.change([{ path: ["load"], value: [load] }, { path: ["duty", "life"], value: "5 h" }], "Two things");
  assert.deepEqual(app.state.loadcase.duty, { life: "5 h" });
  assert.equal(sent("run").length, 0);
  assert.deepEqual(app.changesBetween({ loadcase: {}, params: {} }, app.state), ["Load 'Drag' added", "Running time set to 5 h"]);
  app.undo();
  assert.equal(app.state.loadcase.duty, undefined);
  assert.equal(app.state.loadcase.load, undefined);
});

test("each step of undo says what it does, and several go at once", async () => {
  const app = await start();
  const said = [];
  app.on("said", (text) => said.push(text));
  app.setLoadcase("duty.life", "5 h");
  app.setLoadcase("duty.life", "9 h");
  app.change([{ path: ["load"], value: [{ name: "Drag" }] }], "Load added by hand");
  app.setLoadcase("load.0", undefined);
  assert.deepEqual(app.undoNames(), ["Load 'Drag' removed", "Load added by hand", "Running time set to 9 h"]);
  app.undo(2);
  assert.equal(app.state.loadcase.duty.life, "9 h");
  assert.equal(app.redoName(), "Load added by hand");
  app.redo();
  assert.equal(app.redoName(), "Load 'Drag' removed");
  assert.deepEqual(said, ["Undone: Load added by hand", "Redone: Load added by hand"]);
});

test("the report is filled with what was typed, as text and not as markup", () => {
  const html = "<title>Thing: what breaks first</title><h1>Thing</h1><!--date--><!--changed--><!--picture--><!--notes-->";
  const page = filled(html, {
    title: "A <b> leg", day: new Date(2026, 11, 28), changed: ["Rod, length 5 → 8 mm"], compared: null,
    picture: null, notes: "try <script> & see",
  });
  assert.ok(page.includes("28 December 2026") && page.includes("Rod, length 5 → 8 mm"));
  assert.ok(page.includes("<h1>A &#60;b&#62; leg</h1>") && page.includes("try &#60;script&#62; &#38; see"));
  assert.ok(!page.includes("<!--") && !page.includes("<script"));
});

test("parts are hidden and shown once each, whoever asks", async () => {
  const app = await start();
  const seen = [];
  app.on("visibility", ({ body, visible }) => seen.push([body, visible]));
  app.show(["arm", "rod"], false);
  app.show(["arm"], false);
  app.show(["arm"], true);
  assert.deepEqual(seen, [["arm", false], ["rod", false], ["arm", true]]);
  assert.deepEqual([...app.state.hidden], ["rod"]);
});

test("the sizes that a setup file changes are put on top of the design as drawn", async () => {
  server.open = (p) => ({ ...opened(p), ...(p.sizes ? { sizes: { arm: { width: "8 mm" } } } : {}) });
  const app = createApp();
  const widths = [];
  app.on("design", () => widths.push(app.state.design.bodies[0].params[0].value));
  await app.openDesign({ "main.asm.txt": "x" }, { main: "main.asm.txt" });
  assert.deepEqual(widths, [5, 8]);
  assert.deepEqual(app.state.params, { arm: { width: "8 mm" } });
  assert.equal(Math.round(app.solids.get("arm").volume), 800);
});

test("a suggested change says which parts it would push into each other", async () => {
  // Two bars side by side, 2 mm apart: a wider first one runs into the second.
  const two = (p) => {
    const first = opened(p);
    const second = { name: "stop", part: "stop.part.txt", shape: { ...box(5), frame: [1, 0, 0, 7, 0, 1, 0, 0, 0, 0, 1, 0] },
      shape_complete: true, mass_g: null, params: [] };
    first.design.bodies[0].placement = second.placement = { pos: [0, 0, 0], quat: [0, 0, 0, 1] };
    first.design.bodies.push(second);
    return first;
  };
  const wider = (width) => ({ edits: [{ part: "arm", param: "width", value: width }] });
  server.open = two;
  server.run = () => ({ ...answer(), report: { design: "Thing", changes: [wider("6 mm"), wider("9 mm")] },
    edits: [wider("6 mm"), wider("9 mm")] });
  const app = await start();
  let told = 0;
  app.on("changes", () => (told += 1));
  await app.run();
  while (told < 2) await wait(50);
  const [near, far] = app.state.result.report.changes;
  assert.deepEqual(near.collides, []);
  assert.deepEqual(far.collides, [["arm", "stop"]]);
  assert.deepEqual(app.state.params, {});
  assert.equal(app.solids.get("arm").volume < 501, true);
});

test("an added setup takes the place of the open one, and one that cannot be read changes nothing", async () => {
  const app = await start();
  await app.openFiles({ "loadcase.toml": "[drive]\n" });
  app.setLoadcase("joint.pin.length", "12 mm");
  server.open = (p) => ({ ...opened(p), problems: ["heavy.toml was not used: not valid TOML"] });
  await app.openFiles({ "heavy.toml": "[drive]\n" });
  assert.equal(app.state.loadcase.joint.pin.length, "12 mm");
  assert.ok("loadcase.toml" in app.state.files);
  assert.match(app.state.error, /heavy\.toml/);
  server.open = (p) => opened(p);
  await app.openFiles({ "loadcase (1).toml": "[drive]\n" });
  assert.deepEqual(Object.keys(app.state.files).filter((n) => n.endsWith(".toml")), ["loadcase (1).toml"]);
});

test("a suggestion of the setup does not forget a size that is still to be read", async () => {
  const app = await start();
  await app.run();
  app.setParam("arm", "width", "9 mm");
  app.change([{ path: ["joint", "pin", "length"], value: "11 mm" }], "A suggestion");
  await app.run();
  assert.equal(app.state.design.bodies[0].params[0].value, 9);
  assert.equal(Math.round(sent("run").at(-1).masses.arm.volume_mm3), 900);
});

test("one listener that fails does not stop the others", async () => {
  const app = createApp();
  const heard = [];
  const { error } = console;
  console.error = () => {};
  app.on("x", () => {
    throw new Error("no");
  });
  app.on("x", () => heard.push(1));
  app.emit("x");
  console.error = error;
  assert.deepEqual(heard, [1]);
});

test("a setup is unsaved from the first change until it is saved", async () => {
  const app = await start();
  assert.equal(app.unsaved(), false);
  app.setLoadcase("joint.pin.length", "12 mm");
  assert.equal(app.unsaved(), true);
  app.undo();
  assert.equal(app.unsaved(), false);
  app.setLoadcase("joint.pin.length", "12 mm");
  server.toml = () => ({ text: "x" });
  globalThis.showSaveFilePicker = async () => {
    throw Object.assign(new Error("closed"), { name: "AbortError" });
  };
  await app.exportToml();
  assert.equal(app.unsaved(), true);
  delete globalThis.showSaveFilePicker;
  await app.exportToml();
  assert.equal(app.unsaved(), false);
});

test("another design replaces an unsaved setup only when told to", async () => {
  const app = await start();
  app.setLoadcase("drive.speed", "99 rpm");
  server.toml = () => ({ text: "[drive]" });
  let choice = "cancel";
  app.askUnsaved = async () => choice;
  const other = () => app.openDesign({ "other.asm.txt": "y" }, { main: "other.asm.txt" });
  assert.equal(await other(), false);
  assert.equal(app.state.loadcase.drive.speed, "99 rpm");
  choice = "save";
  assert.equal(await other(), true);
  assert.deepEqual(saved, ["Thing setup.toml"]);
});

test("a part file that cannot be read leaves the open design as it was", async () => {
  const app = await start();
  server.open = (p) => {
    const answer = opened(p);
    answer.design.gaps = [{ where: "arm", reason: "arm.part.txt:3: the closing '}' is missing" }];
    return answer;
  };
  await app.openFiles({ "arm.part.txt": "half" });
  assert.equal(app.state.error, "arm.part.txt could not be read: line 3, the closing '}' is missing. The design is as it was.");
  assert.equal(app.state.files["arm.part.txt"], undefined);
});

test("a part whose mass is given is still measured, for where the mass sits", async () => {
  server.open = (p) => {
    const answer = opened(p);
    answer.design.bodies[0].mass_g = 9;
    return answer;
  };
  const app = createApp();
  await app.openDesign({ "main.asm.txt": "x" }, { main: "main.asm.txt" });
  await app.run();
  const [, { masses }] = calls.find(([action]) => action === "run");
  assert.deepEqual(masses.arm.com.map(Math.round), [3, 5, 5]);
});

test("a film is made with the clock paused and the app told to hold still", async () => {
  const app = await start();
  app.clock.set({ playing: true });
  const told = [];
  app.on("filming", (on) => told.push(on));
  await app.exportFilm(async () => {
    assert.equal(app.clock.playing, false);
    assert.equal(app.state.filming, true);
    return new Blob([], { type: "video/webm" });
  });
  assert.deepEqual(told, [true, false]);
  assert.equal(app.clock.playing, true);
});

test("a test begins without waiting for the search for clashes, and is sent what it finds", async () => {
  const app = await start();
  const search = later();
  const slow = later();
  app.clashes = () => search.promise;
  server.run = () => slow.promise;
  server.clashes = () => ({});
  const run = app.run();
  await wait(20);
  assert.equal(sent("run")[0].clashes_later, true);
  search.done({ found: [], untested: [], meshed: 0 });
  await wait();
  assert.deepEqual(sent("clashes")[0], { job: sent("run")[0].job, clashes: { found: [], untested: [], meshed: 0 } });
  slow.done(answer());
  await run;
});

test("a design with files missing asks once before it is tested without them", async () => {
  server.open = (p) => {
    const out = opened(p);
    out.design.missing = [{ file: "rod.part.txt", parts: ["rod"], joints: ["pin"] }];
    return out;
  };
  const app = createApp();
  await app.openDesign({ "main.asm.txt": "x" }, { main: "main.asm.txt" });
  let asked = 0;
  let go = false;
  app.askMissing = async () => ((asked += 1), go);
  await app.run();
  assert.equal(sent("run").length, 0);
  go = true;
  await app.run();
  await app.run();
  assert.deepEqual([asked, sent("run").length], [2, 2]);
});

test("a result is current for one design and setup, whatever way they are reached", async () => {
  const app = await start();
  app.setLoadcase("duty.life", "5 h");
  await app.run();
  app.setLoadcase("duty.life", "9 h");
  assert.equal(app.state.stale, true);
  app.setLoadcase("duty.life", "5 h");
  assert.equal(app.state.stale, false);
});

test("a test of other files is out of date when gone back to, and the file is named", async () => {
  const app = createApp();
  const open = (arm) => app.openDesign({ "main.asm.txt": "x", "arm.part.txt": arm }, { main: "main.asm.txt", keep: true });
  await open("130 g");
  await app.run();
  await open("2600 g");
  await app.run();
  assert.deepEqual(app.state.tests[1].changed, ["arm.part.txt"]);
  assert.equal(app.backTo(1), true);
  assert.equal(app.state.result, app.state.tests[0].result);
  assert.equal(app.state.stale, true);
});

test("an applied change is told over its own test only, and then its undo takes it back", async () => {
  const app = await start();
  const change = { edits: [{ path: ["joint", "pin", "length"], value: "11 mm" }] };
  await app.run();
  await app.applyChange(change, "Longer");
  assert.equal(app.applied(), "Longer");
  app.undo();
  assert.equal(app.applied(), "");
  app.redo();
  assert.equal(app.applied(), "Longer");
  app.setLoadcase("duty.life", "9 h");
  await app.run();
  assert.equal(app.applied(), "");
  app.backTo(2);
  assert.equal(app.applied(), "");
  // Stopped: the change stays, and no test has it.
  server.run = () => ({ ok: false, stopped: true, error: "the test was stopped" });
  server.stop = () => ({});
  app.undo();
  const run = app.applyChange({ edits: [{ path: ["joint", "pin", "length"], value: "12 mm" }] }, "Longer still");
  app.stop();
  await run;
  server.run = answer;
  app.undo();
  await app.run();
  assert.equal(app.applied(), "");
});

test("a change suggested for another setup is not applied", async () => {
  const app = await start();
  await app.run();
  app.setLoadcase("joint.pin.length", "44 mm");
  await app.applyChange({ edits: [{ path: ["joint", "pin", "length"], value: "22 mm" }] }, "Longer");
  assert.equal(app.state.loadcase.joint.pin.length, "44 mm");
  assert.equal(sent("run").length, 1);
});

test("undo to the setup that was tested brings its result, though the test ended later", async () => {
  const app = await start();
  const slow = later();
  server.run = () => slow.promise;
  const run = app.run();
  await wait(20);
  app.setLoadcase("duty.life", "9 h");
  slow.done(answer());
  await run;
  const result = app.state.result;
  assert.equal(app.state.stale, true);
  app.undo();
  assert.equal(app.state.result, result);
  assert.equal(app.state.stale, false);
});

test("nothing is said to have gone back while a test runs", async () => {
  const app = await start();
  await app.run();
  const slow = later();
  server.run = () => slow.promise;
  const run = app.run();
  await wait(20);
  assert.equal(app.backTo(1), false);
  slow.done(answer());
  await run;
});

test("a test that the program gave up is not said to have been stopped", async () => {
  const app = await start();
  const said = [];
  app.on("said", (text) => said.push(text));
  server.run = () => ({ ok: false, stopped: true, error: "the test was stopped" });
  await app.run();
  assert.equal(app.state.error, "It was given up because the window did not answer.");
  assert.deepEqual([app.state.again, said], [true, []]);
});

test("opening another design ends the test of the one before", async () => {
  const app = await start();
  const slow = later();
  server.run = () => slow.promise;
  server.stop = () => ({});
  const run = app.run();
  await wait(20);
  await app.openDesign({ "main.asm.txt": "y" }, { main: "main.asm.txt" });
  assert.equal(sent("stop")[0]?.job, sent("run")[0].job);
  slow.done(answer());
  await run;
  assert.equal(app.state.result, null);
});

test("a chosen motor is one step of undo, and typing over it drops its name", async () => {
  server = {
    open: (payload) => opened(payload),
    move: () => ({ motion: null }),
  };
  const app = createApp();
  await app.openFiles({ "main.asm.txt": "x" });
  app.setLoadcase("drive", { joint: "pin", speed: "60 rpm", motor_torque: "0.8 N*m", motor_travel: "90 deg" });
  app.chooseMotor({ name: "M", set: { motor: "M", motor_source: "https://x read", motor_torque: "2 N*m" } });
  assert.deepEqual(app.state.loadcase.drive,
    { joint: "pin", speed: "60 rpm", motor: "M", motor_source: "https://x read", motor_torque: "2 N*m" });
  app.setLoadcase("drive.speed", "30 rpm");
  assert.equal(app.state.loadcase.drive.motor, "M");
  app.setLoadcase("drive.motor_torque", "1 N*m");
  assert.deepEqual(app.state.loadcase.drive, { joint: "pin", speed: "30 rpm", motor_torque: "1 N*m" });
  app.undo(2);
  assert.equal(app.state.loadcase.drive.motor, "M");
  app.undo();
  assert.equal(app.state.loadcase.drive.motor_torque, "0.8 N*m");
  assert.equal(app.state.loadcase.drive.motor, undefined);
});

test("alike joints change in one step, and quick changes of one field stay one step", async () => {
  const app = await start();
  const both = (d, length) => app.change([{ path: ["joint", "pin", "d"], value: d }, { path: ["joint", "pin", "length"], value: length }], "Both", "joint.pin.d");
  both("6 mm", "9 mm");
  both("7 mm", "10 mm");
  assert.deepEqual(app.state.loadcase.joint.pin, { type: "plain_pin", d: "7 mm", length: "10 mm" });
  app.undo();
  assert.deepEqual(app.state.loadcase.joint.pin, { type: "plain_pin", d: "5 mm", length: "8 mm" });
});

test("a typed value goes back to what the design says, as one step", async () => {
  const app = await start();
  app.change([{ path: ["joint", "pin", "d"], value: "6 mm" }], "One");
  app.change([{ path: ["joint", "pin", "length"], value: "9 mm" }], "Two");
  app.takeBack(["joint.pin.d"], "Back");
  assert.deepEqual(app.state.loadcase.joint.pin, { type: "plain_pin", d: "5 mm", length: "9 mm" });
  assert.deepEqual([...app.state.typed], ["joint.pin.length"]);
  app.undo();
  assert.equal(app.state.loadcase.joint.pin.d, "6 mm");
  assert.ok(app.state.typed.has("joint.pin.d"));
});

test("an answer that an undo has overtaken is not shown", async () => {
  const app = await start();
  const slow = later();
  server.open = async (p) => {
    if (p.params.arm) await slow.promise;
    return opened(p);
  };
  app.setParam("arm", "width", "14 mm");
  await wait(150); // the read of 14 mm is under way
  app.undo();
  const widths = [];
  app.on("design", () => widths.push(app.state.design.bodies[0].params[0].value));
  slow.done();
  await wait(300);
  assert.deepEqual(widths, [5]);
  assert.equal(app.state.design.bodies[0].params[0].value, 5);
  assert.equal(app.state.loadcase.joint.pin.d, "5 mm");
  assert.equal(Math.round(app.solids.get("arm").volume), 500);
});

test("the saved report says which parts a change would push into each other, or that nobody looked", () => {
  const html = "<!--clashes--><td><!--clash 0-->Goes to 1.6</td><td><!--clash 1-->Goes to 2</td><td><!--clash 2-->Goes to 3</td><td><!--clash 3-->Goes to 4</td>";
  const size = { edits: [{ part: "rod", param: "width", value: "9 mm" }], unit: "mm" };
  const page = filled(html, {
    title: null, day: new Date(), changed: [], compared: null, picture: null, notes: "",
    changes: [{ ...size, collides: [["base", "rod"], ["crank", "ram"]] }, size, { ...size, collides: [] }, { unit: "rpm" }],
  });
  assert.equal(page, "<td><strong>Base and rod, crank and ram would run into each other.</strong> Goes to 1.6</td>" +
    "<td><strong>Nobody looked whether parts would run into each other.</strong> Goes to 2</td><td>Goes to 3</td><td>Goes to 4</td>");
});

test("a question names a copy as the rest of the app does", async () => {
  server.open = (p) => ({ ...opened(p), asks: [{ path: "joint.pin.pin", question: "What is the pin (shaft[0]) made of?" }] });
  const app = await start();
  assert.equal(app.state.asks[0].question, "What is the pin (shaft 1) made of?");
});

test("files that are no design are told apart from what can be opened", async () => {
  const app = createApp();
  await app.openFiles([{ name: "notes.txt", text: async () => "hello" }]);
  assert.match(app.state.error, /STEP file or a zip, or an \.asm\.txt file/);
});

test("an updated STEP file is one change, whatever files the program wrote from it", async () => {
  const app = await start();
  const step = (sha1, lever, joints = [], file = "gripper.step") => ({ params: {}, loadcase: {}, files: {
    "gripper.json": JSON.stringify({ imported: { file, sha1 }, joints }), "parts/lever.mesh": lever } });
  assert.deepEqual(app.changesBetween(step("a", "1"), step("b", "2")), ["Updated from gripper.step"]);
  assert.deepEqual(app.changesBetween(step("a", "1"), step("a", "1", ["pin"])), ["Parts or joints from gripper.step changed"]);
  assert.deepEqual(app.changesBetween(step("a", "1"), step("a", "1", [], "gripper v2.step")), ["Updated from gripper v2.step"]);
  assert.deepEqual(app.changesBetween(step("a", "1"), step("a", "1")), []);
  const own = { files: { "main.asm.txt": "a" }, params: {}, loadcase: {} };
  assert.deepEqual(app.changesBetween(own, { ...own, files: { "main.asm.txt": "b" } }), ["main.asm.txt"]);
});
