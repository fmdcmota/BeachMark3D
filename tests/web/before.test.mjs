// What is missing before the test: the values, and the joints of an import that nobody has settled.
//   node --test tests/web/before.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
const { provideCommands } = await import("../../src/beachmark3d/web/static/actions.js");
const { headline } = await import("../../src/beachmark3d/web/static/before.js");
const { inputs, tally } = await import("../../src/beachmark3d/web/static/inputs.js");
const { nextStep } = await import("../../src/beachmark3d/web/static/status.js");
const { fieldName } = await import("../../src/beachmark3d/web/static/words.js");

/** A design read from a STEP file, with these answers about its two proposed joints. */
function imported(states, asks = []) {
  const proposals = states.map((state, i) => ({ id: `p.${i + 1}`, parts: [["coupler", "pin[1]"], ["base", "crank"]][i], kind: "revolute", state }));
  const given = {};
  const sent = [];
  const app = {
    state: { design: { bodies: [], joints: [], imported: { file: "a.step" }, proposals }, schema: {}, asks, problems: [], view: { samples: 400 },
      loadcase: { drive: { joint: "x", speed: "60 rpm" }, duty: { life: "5 h" }, no_external_load: true } },
    provide: (id, what) => (given[id] = what), layout: {}, on() {},
    emit: (...what) => sent.push(what), do: (id) => sent.push([id]),
  };
  provideCommands(app, {});
  const said = () => headline(app, app.open(), [], tally(inputs(app.state)));
  return { app, given, sent, said };
}

test("a joint that nobody has settled is missing, stands first, and does not bar the test", () => {
  const { app, given, sent, said } = imported(["open", "open"]);
  assert.equal(app.open().length, 2);
  assert.equal(tally(inputs(app.state)).missing, 2);
  assert.equal(fieldName(app.open()[0], app.state.design), "Coupler and pin 2: is this a joint?");
  assert.deepEqual(nextStep(app), { words: "Next: coupler and pin 2: is this a joint? (N)", id: "nextopen" });
  assert.match(given.run.tip(), /^Coupler and pin 2: is this a joint\? And 1 more like it\. Until you say, a test leaves them out$/);
  assert.deepEqual(said().slice(0, 2), ["2 answers are missing", "Say of each whether it is a joint. Until then a test leaves them out."]);

  app.state.loadcase.duty = {};
  app.state.asks = [{ path: "duty.life", question: "How long?" }];
  assert.deepEqual(app.open().slice(2), ["duty.life"]);
  assert.match(said().join(" "), /^3 answers are missing The test needs 1 of them before it can run\./);

  globalThis.document = { querySelector: () => null };
  globalThis.CSS = { escape: (text) => text };
  given.nextopen();
  app.toAnswer("duty.life");
  assert.deepEqual(sent, [["readjoints"], ["ask", { path: "duty.life" }]]);
});

test("once every joint is accepted or refused nothing is missing", () => {
  const { app, given, said } = imported(["accepted", "rejected"]);
  assert.deepEqual(app.open(), []);
  assert.equal(given.run.tip(), undefined);
  assert.deepEqual(said()[0], "Ready to be tested");
});

test("why a test was refused is said even with a joint still open", () => {
  const { app, said } = imported(["open", "accepted"]);
  Object.assign(app.state, { error: "Nothing holds pin 2.", errorIn: "test" });
  assert.deepEqual(said(), ["The test did not run", "Nothing holds pin 2.", "fails"]);
});
