// node --test tests/web/tests.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { changeWords, goBack, reading } from "../../src/beachmark3d/web/static/tests.js";
import { testName } from "../../src/beachmark3d/web/static/compare.js";

const reserve = (median) => ({ low: median / 2, median, high: median * 2, unlimited: { low: false, median: false, high: false } });
const failure = (name, median, over = {}) => ({
  mode: "pin.overheating", rank: 1, kind: "heat", name, where: "pin", part: "arm", title: name, lead_share: 0.9, fail_share: 0.9,
  reserve: reserve(median), life: { low: 1, median: 2, high: 3, never: {}, early: true }, ...over,
});
const report = (works, ranking, survive) => ({
  works: { state: "yes", lead: "", checks: [], not_assessed: [], unseen: "", once: false, verdict: "", change: "", ...works },
  ranking, survive_share: survive, close: false, confidence: "clear", not_assessed: [], life_wanted: { value: 100 }, changes: [],
  first_after: { median: 2, never: {} }, disclaimer: "Estimate.", gravity: {}, samples: 400, names: {},
});

test("a test is said in one line: what fails first, and its reserve", () => {
  const said = reading(report({}, [failure("Planet_pin[2] overheats", 0.89)], 0.08));
  assert.deepEqual(said, { answer: "Planet pin 3 overheats", tone: "fails", reserve: 0.89 });
});

test("one that likely lasts is no pass: it has no colour, and no praise", () => {
  const said = reading(report({}, [failure("Pin overheats", 3)], 0.98));
  assert.match(said.answer, /^No failure likely/);
  assert.equal(said.tone, "");
});

test("a reserve never stands for a test that does not work, however high it is", () => {
  const stall = { id: "drive.stall", state: "fails", say: "the motor has 0.5 of 1 N·m", title: "Motor strength", reserve: reserve(0.5) };
  const works = { state: "no", lead: "drive.stall", checks: [stall], once: true, verdict: "It won't move: the motor has 0.5 of 1 N·m" };
  assert.deepEqual(reading(report(works, [failure("Pin overheats", 5)], 0.99)), { answer: "Won't move", tone: "fails", reserve: null });
});

test("where it only just works, the reserve is that of what fails first, as the results show it", () => {
  const close = { id: "drive.stall", state: "close", say: "the motor has 1.2 times what it needs", title: "Motor strength", reserve: reserve(1.2) };
  const said = reading(report({ state: "barely", lead: "drive.stall", checks: [close] }, [failure("Pin overheats", 0.74)], 0.04));
  assert.deepEqual([said.tone, said.reserve], ["near", 0.74]);
});

test("what cannot be said has no reserve and no colour, and parts that collide have none", () => {
  const gap = { title: "Motor", reason: "no torque is given", needs: [], minor: false };
  const said = reading(report({ state: "unknown", not_assessed: [gap] }, [failure("Pin overheats", 3)], 0.98));
  assert.deepEqual(said, { answer: "Can't say whether it works", tone: "", reserve: null });
  const clash = { id: "arm.clash", state: "fails", say: "arm hits rod", title: "Clash", reserve: reserve(0) };
  const works = { state: "no", lead: "arm.clash", checks: [clash], verdict: "It won't move: arm hits rod" };
  assert.equal(reading(report(works, [], null)).reserve, null);
});

test("the change that led to a test, in the units of the page", () => {
  assert.equal(changeWords(["Output torque, moment 1.5 → 1.2 N*m"]), "Output torque 1.5 → 1.2 N·m");
  assert.equal(changeWords(["Load 1, moment about z → about x"]), "Load 1, moment about z → about x");
  assert.equal(changeWords(["Speed 60 → 90 rpm", "Arm, width 5 → 8 mm", "x"]), "Speed 60 → 90 rpm and 2 more");
  assert.equal(changeWords([]), "");
});

test("a test goes by its name where it has one, and going back says so", () => {
  assert.deepEqual([testName({ n: 3 }), testName({ n: 3, name: "Long pins" })], ["Test 3", "Long pins"]);
  const said = [];
  const app = { state: { tests: [{ n: 1, name: "Long pins" }], stale: false }, backTo: (n) => n === 1, say: (text) => said.push(text) };
  goBack(app, 1);
  goBack(app, 9);
  assert.deepEqual(said, ["Back to Long pins. Undo returns"]);
});
