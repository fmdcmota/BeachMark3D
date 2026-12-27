// node --test tests/web/store.test.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { getPath, setPath } from "../../src/beachmark3d/web/static/setup.js";
import { createApp } from "../../src/beachmark3d/web/static/store.js";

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

test("the saved report is the test on the screen, or none", async () => {
  const app = await start();
  await app.run();
  calls.length = 0;
  app.state.view.samples = 1500;
  app.exportHtml();
  assert.deepEqual(saved, ["Thing.html"]);
  assert.equal(calls.length, 0);
  app.setLoadcase("joint.pin.d", "9 mm");
  app.exportHtml();
  assert.equal(saved.length, 1);
  assert.match(app.state.error, /out of date/);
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
