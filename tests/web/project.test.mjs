// The ways a project could lose a person's work, each as a person would meet it.
// The page, the file boxes and the program behind them are stood in for.

import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.FileList = class {};
globalThis.addEventListener = () => {};
globalThis.location = { search: "", pathname: "/", hash: "", assign() {} };
globalThis.sessionStorage = { getItem: () => "k", setItem() {} };

const asked = [];
let answers = [];
globalThis.document = { body: { append() {} }, createElement: () => {
  const parts = {};
  const el = { setAttribute() {}, querySelector: () => (parts.x ??= {}), addEventListener: (n, f) => (el.on = f), remove() {},
    click() {}, showModal() { asked.push(el.innerHTML); el.returnValue = answers.shift(); setTimeout(el.on); } };
  return el;
} };
globalThis.URL.createObjectURL = () => "blob:";
globalThis.URL.revokeObjectURL = () => {};

let copies = new Map(); // what is kept of unsaved work, by window
let opened = null;
let given = {};
const posts = {
  about: () => ({ version: "1" }),
  project_save: (p) => ({ data: btoa(JSON.stringify([p.project.loadcase, p.files])) }),
  project_open: () => structuredClone(opened),
  recovery(p) {
    if (p.find) {
      const found = [...copies].find(([id, c]) => id !== p.id && !c.live);
      return found ? { kept: true, ...found[1], id: found[0] } : { kept: false };
    }
    if (p.clear) copies.delete(p.id);
    else if (p.data) copies.set(p.id, { data: p.data, name: p.name, at: p.at, live: true });
    else return { kept: copies.has(p.id) };
    return { kept: true };
  },
  start: () => given,
  kept: () => ({ kept: false }),
};
globalThis.fetch = async (url, o) => ({ json: async () => ({ ok: true, ...posts[url.slice(4)](JSON.parse(o.body)) }) });
let ticks = [];
globalThis.setInterval = (fn) => ticks.push(fn);
const { mountProject } = await import("../../src/beachmark3d/web/static/project.js");

function makeApp() {
  const on = {};
  const cmds = {};
  const app = {
    cmds,
    state: { files: { "main.asm.txt": "A" }, main: "main.asm.txt", meshes: {}, params: {}, loadcase: { v: 1 }, typed: new Set(),
      names: {}, remark: "", views: [], pins: [], tests: [], hidden: new Set(), view: {}, design: { name: "Press", bodies: [] }, busy: null },
    on: (n, f) => (on[n] ??= []).push(f),
    emit: (n, x) => (on[n] ?? []).forEach((f) => f(x)),
    say() {}, show() {},
    provide: (id, x) => (cmds[id] = x.run ?? x),
    unsaved: () => false,
    askUnsaved: async () => "discard",
    async openGiven() {
      if (given.main) await app.openDesign({ "main.asm.txt": "Given" }, { main: given.main });
    },
    openFiles: async () => {},
    keepWork: async () => {},
    async openDesign(files, { main = null, loadcase = null, params = {}, meshes = {} } = {}) {
      if (app.unsaved() && (await app.askUnsaved()) === "cancel") return false;
      Object.assign(app.state, { files, meshes, params, main: main ?? "main.asm.txt", loadcase: loadcase ?? {}, tests: [], names: {},
        remark: "", design: { name: files["main.asm.txt"].split(":")[0], bodies: [] } });
      app.emit("design", { fresh: true });
      return true;
    },
    async adopt(p) {
      if (p.remark === "breaks") throw new Error("no");
      Object.assign(app.state, { tests: p.tests, names: p.names, remark: p.remark, typed: new Set(p.typed) });
    },
  };
  mountProject(app);
  return app;
}

const project = (name, more = {}) => ({ project: { format: 1, main: "main.asm.txt", loadcase: { v: 1 }, tests: [], meshes: {}, ...more },
  files: { "main.asm.txt": name } });
const handleFor = (name, disk) => ({
  name,
  async getFile() {
    return { name, arrayBuffer: async () => new TextEncoder().encode("x").buffer };
  },
  async createWritable() {
    let held;
    return { write: async (b) => (held = new TextDecoder().decode(b)), close: async () => (disk[name] = held) };
  },
});
const closed = async () => {
  throw Object.assign(new Error("closed"), { name: "AbortError" });
};
const wait = (ms = 20) => new Promise((r) => setTimeout(r, ms));
const run = async (all) => {
  for (const t of all) await t();
};
const test_ = { n: 1, at: 1, typed: [], result: {} };

async function withPress() {
  ticks = [];
  copies = new Map();
  asked.length = 0;
  answers = [];
  given = {};
  globalThis.showSaveFilePicker = closed;
  const app = makeApp();
  const disk = {};
  opened = project("Press");
  globalThis.showOpenFilePicker = async () => [handleFor("press.beach", disk)];
  await app.cmds.openproject();
  return { app, disk };
}

test("Discard and then Cancel in the file box changes nothing", async () => {
  const { app } = await withPress();
  app.state.loadcase = { v: 2 };
  await run(ticks);
  answers = ["discard"];
  globalThis.showOpenFilePicker = closed;
  await app.cmds.openproject();
  assert.equal(app.state.loadcase.v, 2);
  assert.equal(app.project.dirty(), true);
  assert.equal(copies.size, 1);
});

for (const [what, broken] of [["is damaged", { tests: [{ n: 1, typed: 5, result: {} }] }], ["fails half way", { remark: "breaks" }]]) {
  test(`a project that ${what} leaves what was there, with its own file`, async () => {
    const { app, disk } = await withPress();
    app.state.loadcase = { v: 2 };
    answers = ["discard"];
    opened = project("Stranger", broken);
    globalThis.showOpenFilePicker = async () => [handleFor("stranger.beach", disk)];
    await app.cmds.openproject();
    assert.equal(app.state.design.name, "Press");
    assert.equal(app.state.loadcase.v, 2);
    assert.equal(app.project.dirty(), true);
    await app.cmds.saveproject();
    assert.match(disk["press.beach"], /"v":2.*Press/);
    assert.equal(disk["stranger.beach"], undefined);
  });
}

test("Save asks where when another design of the same name was opened since", async () => {
  const { app, disk } = await withPress();
  await app.openDesign({ "main.asm.txt": "Press: quite another machine" }, {});
  await app.cmds.saveproject();
  assert.equal(disk["press.beach"], undefined);
});

test("a part added to the design keeps the project's file", async () => {
  const { app, disk } = await withPress();
  await app.openDesign({ ...app.state.files, "lid.part.txt": "x" }, { main: "main.asm.txt", given: ["lid.part.txt"] });
  await app.cmds.saveproject();
  assert.ok(disk["press.beach"]);
});

test("a copy answered with Later outlives other work, New and Save", async () => {
  ticks = [];
  copies = new Map([["before", { data: "x", name: "lost work", at: 1 }]]);
  given = {};
  const app = makeApp();
  app.state.design = null;
  answers = ["cancel"];
  await app.openGiven();
  await wait();
  await app.openDesign({ "main.asm.txt": "Other" }, {});
  app.state.tests = [test_];
  await run(ticks);
  globalThis.showSaveFilePicker = async () => handleFor("other.beach", {});
  await app.cmds.saveproject();
  await app.cmds.newproject();
  await wait();
  assert.equal(copies.get("before")?.name, "lost work");
});

for (const [how, start] of [["a design", { main: "main.asm.txt" }], ["a project", { given: { name: "p.beach" } }]]) {
  test(`recovery is offered when the program is started with ${how}`, async () => {
    ticks = [];
    asked.length = 0;
    copies = new Map([["before", { data: "x", name: "press", at: 1 }]]);
    given = start;
    answers = ["cancel"];
    const app = makeApp();
    app.state.design = null;
    await app.openGiven();
    await wait();
    assert.match(asked.join(), /recover/);
    assert.ok(copies.has("before"));
  });
}

test("recovered work is kept under this window before the old copy goes, and Save asks", async () => {
  ticks = [];
  copies = new Map([["before", { data: "x", name: "press", at: 1 }]]);
  given = {};
  opened = project("Press");
  const app = makeApp();
  app.state.design = null;
  answers = ["recover"];
  await app.openGiven();
  await wait();
  assert.equal(copies.size, 1);
  assert.equal(copies.has("before"), false);
  assert.equal(app.project.dirty(), true);
});

test("saving in one window leaves the other's copy", async () => {
  ticks = [];
  copies = new Map();
  const one = makeApp();
  const first = ticks;
  ticks = [];
  const two = makeApp();
  one.state.tests = [test_];
  await run(first);
  globalThis.showSaveFilePicker = async () => handleFor("two.beach", {});
  await two.cmds.saveproject();
  await wait();
  await run(first);
  assert.equal(copies.size, 1);
});

test("without the save box, nothing counts as saved until the person says the file is there", async () => {
  const { app } = await withPress();
  app.state.loadcase = { v: 2 };
  await run(ticks);
  globalThis.showSaveFilePicker = undefined;
  answers = ["cancel"];
  await app.cmds.saveprojectas();
  await wait();
  assert.equal(app.project.dirty(), true);
  assert.equal(copies.size, 1);
  answers = ["yes"];
  await app.cmds.saveprojectas();
  await wait();
  assert.equal(app.project.dirty(), false);
  assert.equal(copies.size, 0);
});
