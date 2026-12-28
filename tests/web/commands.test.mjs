// The one table of commands: complete, without clashes, and saying why when something is grey.
//   node --test tests/web/commands.test.mjs
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { BAR, command, COMMANDS, MENUS, MODULES, mountCommands, NEEDS, OLD, WORKSPACES } from "../../src/beachmark3d/web/static/commands.js";
import { names } from "../../src/beachmark3d/web/static/icons.js";
import { largeNames } from "../../src/beachmark3d/web/static/icons-large.js";

const inBar = Object.values(BAR).flat().flatMap(([, , ids]) => ids.split(" "));
const inMenus = Object.values(MENUS).flatMap((ids) => ids.split(" ")).filter((id) => id !== "-").map((id) => id.replace(":", ""));
const page = new URL("../../src/beachmark3d/web/static/", import.meta.url);
const scripts = readdirSync(page).filter((f) => f.endsWith(".js")).map((f) => readFileSync(new URL(f, page), "utf8")).join("\n");

test("every command is there once, with words and an icon", () => {
  assert.equal(new Set(COMMANDS.map((c) => c.id)).size, COMMANDS.length);
  for (const c of COMMANDS) {
    assert.ok(c.word && c.name, c.id);
    assert.ok(names.includes(c.icon), `${c.id} has no icon ${c.icon}`);
    assert.doesNotMatch(`${c.word}${c.name}${c.tip}${c.why}`, /[!\u2014]|\.$/, c.id);
    for (const need of c.needs) assert.ok(NEEDS[need] || MODULES[need], `${c.id} needs ${need}`);
  }
});

test("every command has a place where it is seen", () => {
  const bars = ["search", "undo", "redo", "run", "stop", "samples", "theme", "save"];
  const elsewhere = { wsnext: "the tabs", wsback: "the tabs", area: "F6", areaback: "F6", none: "Escape", clearrecent: "the start page",
    cancelfilm: "over the page while it is made", units: "the status bar", play: "the lower pane", props: "a right click" };
  const placed = new Set([...inBar.map((id) => id.replace(/[+~]/, "")), ...inMenus, ...bars, ...Object.keys(elsewhere)]);
  for (const { id } of COMMANDS) assert.ok(placed.has(id), id);
  for (const id of placed) assert.ok(command(id), id);
  assert.deepEqual(Object.keys(BAR), WORKSPACES.map(([id]) => id));
});

test("a large button has a large icon", () => {
  for (const id of inBar) if ("+~".includes(id[0])) assert.ok(largeNames.includes(command(id.slice(1)).icon), id);
});

test("what is not there yet needs a part that is named, and all else is provided", () => {
  for (const { id, needs } of COMMANDS) {
    const coming = needs.some((n) => MODULES[n]);
    const provided = new RegExp(`provide\\("${id}"`).test(scripts) || ["left", "right", "bottom", "solid", "reserve", "clear", "wire", "forces", "joints", "paths"].includes(id);
    assert.ok(provided || coming, id);
  }
});

// The menus, buttons and keys of version 0.1.0, by what they did.
const OLD_ONES = `open recent example save saveas savedparts html picture film left right grid usual samples theme keys checksdoc about
  undo redo run stop clearrecent kept addfile area areaback fit home solid reserve clear forces joints paths exploded section look
  hide hideothers showall none play filter sizes itsfail uncheck check props axis drivethis changes wholelife copytext cancelfilm`.split(/\s+/);
test("nothing of the menus before is lost", () => {
  for (const id of OLD_ONES) assert.ok(command(id) && !command(id).needs.some((n) => MODULES[n]), id);
});

function fake(state = {}) {
  const heard = {};
  const app = {
    state: { selected: null, params: {}, tests: [], hidden: new Set(), ...state }, solids: new Map(), said: [],
    on: (event, run) => (heard[event] ??= []).push(run), emit: (event) => heard[event]?.forEach((run) => run()),
    say: (words) => app.said.push(words), canUndo: () => false, canRedo: () => false,
  };
  mountCommands(app);
  return app;
}

test("a grey command says why, and does nothing", () => {
  const app = fake({ design: null });
  for (const { id } of COMMANDS) {
    let done = 0;
    assert.equal(app.has(id), false);
    app.provide(id, () => done++);
    const why = app.why(id);
    assert.equal(app.do(id), !why, id);
    assert.equal(done, why ? 0 : 1, id);
    if (why) assert.equal(app.said.pop(), why);
  }
  assert.equal(app.why("save"), "Open a design first");
  assert.equal(app.why("open"), "");
});

test("every need that can be missing has words", () => {
  for (const [name, [, words]] of Object.entries(NEEDS)) assert.ok(name === "free" || /^[A-Z]/.test(words), name);
});

test("after a change the results may be read, but not saved", () => {
  const app = fake({ design: { joints: [] }, result: { report: { ranking: [{}] } }, stale: true });
  for (const id of ["html", "failures", "reserve"]) app.provide(id, () => {});
  app.solids.set("a", 1);
  assert.equal(app.why("html"), OLD);
  assert.equal(app.why("reserve"), OLD);
  assert.equal(app.why("failures"), "");
  app.state.stale = false;
  assert.equal(app.why("html"), "");
});

test("the last to provide a command wins, and one that switches says so", () => {
  const app = fake({ design: {} });
  app.provide("grid", () => assert.fail("the first"));
  let on = false;
  app.provide("grid", { run: () => (on = !on), on: () => on, can: () => "Not here" });
  assert.equal(app.why("grid"), "Not here");
  app.provide("grid", { run: () => (on = !on), on: () => on });
  assert.ok(app.do("grid") && app.isOn("grid") && app.switches("grid"));
  assert.throws(() => app.provide("nothing", () => {}), /no command/);
});
