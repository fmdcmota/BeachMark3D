// The status bar: the next sensible step, where nothing is pointed at or chosen.
//   node --test tests/web/status.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
const { nextStep } = await import("../../src/beachmark3d/web/static/status.js");

const app = (state, open = [], progress = null) => ({ state: { design: { bodies: [], joints: [] }, loadcase: {}, schema: {}, ...state }, open: () => open, progress });
const report = {
  changes: [{ mode: "a.wear", parameter: "a.length", change: "increase", from: 8, to: 9, unit: "mm", edits: [{ part: "a", param: "length" }] }],
  ranking: [], not_assessed: [], works: { state: "yes", checks: [] },
};

test("the next step follows the state of the design", () => {
  assert.equal(nextStep(app({ design: null })), null);
  assert.deepEqual(nextStep(app({}, ["drive.speed", "duty.life"])), { words: "Next: speed (N)", id: "nextopen" });
  assert.equal(nextStep(app({})).id, "run");
  assert.equal(nextStep(app({ result: { report }, stale: true })).id, "run");
  assert.equal(nextStep(app({ result: { report } })).id, "changes");
  assert.equal(nextStep(app({ result: { report: { changes: [] } } })).id, undefined);
});

test("while something runs it says so, and offers nothing", () => {
  assert.equal(nextStep(app({ busy: "Drawing the parts" })).words, "Drawing the parts");
  const testing = nextStep(app({ busy: "Testing" }, [], { share: 0.4, left: 20 }));
  assert.equal(testing.words, "Go on looking; changes wait for the next test");
  assert.equal(testing.id, undefined);
});
