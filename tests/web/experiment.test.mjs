import assert from "node:assert/strict";
import { test } from "node:test";

import {
  overtaken,
  beforeAfter, beforeAfterHtml, entryOf, offerButton, outcomeHtml, rangeBars, readingsOf, sheetHtml, withValues,
} from "../../src/beachmark3d/web/static/experiment.js";

const offer = { kind: "friction", a: "PLA", b: "steel", table: { low: 0.11, nominal: 0.4, high: 0.55 } };
const wear = { ...offer, kind: "wear" };
const mu = { low: "0.2", nominal: "0.25", high: "0.3", source: "measured by you" };

test("what is found goes into one [[pair]] and comes out again", () => {
  const one = withValues(undefined, offer, { mu, friction_readings: { keeps: [13] } });
  assert.deepEqual(one, [{ a: "PLA", b: "steel", lubrication: "dry", mu, friction_readings: { keeps: [13] } }]);
  const two = withValues(one, wear, { wear_rate: mu });
  assert.equal(two.length, 1);
  assert.deepEqual([two[0].mu, two[0].wear_rate], [mu, mu]);
  // Taking one out leaves the other; taking the last out leaves no table at all.
  const back = withValues(two, offer, null);
  assert.deepEqual(back, [{ a: "PLA", b: "steel", lubrication: "dry", wear_rate: mu }]);
  assert.equal(withValues(back, wear, null), undefined);
  assert.equal(entryOf({ pair: two }, offer), two[0]);
  // Readings of friction at rest do not outlive the readings they came from.
  const rest = withValues([{ ...one[0], static_friction: mu }], offer, { mu });
  assert.equal(rest[0].static_friction, undefined);
});

test("the readings as they are sent", () => {
  const entries = [["read", "angle"], ["length", "200"], ["starts", ""], ["keeps", " 13 "], ["keeps", ""]];
  assert.deepEqual(readingsOf("friction", entries), { read: "angle", starts: [], keeps: ["13"] });
});

test("only an input that an experiment can find has the button", () => {
  assert.equal(offerButton({ key: "PLA.E" }), "");
  assert.match(offerButton({ key: "x", from: "material table", experiment: offer }), /Find it by experiment/);
  assert.match(offerButton({ key: "x", from: "measured by you", experiment: offer }), /again/);
});

test("the page of each experiment", () => {
  const html = sheetHtml(offer, "k", { has_effect: true }, 0, undefined);
  assert.match(html, /Keeps sliding after a tap/);
  assert.match(html, /it moves the ranking most/);
  assert.match(html, /What spoils it/);
  const kept = { wear_rate: mu, wear_readings: { d: 5, before: [0.2, 0.21], date: "2026-12-01" } };
  const again = sheetHtml(wear, "k", { has_effect: false }, -1, kept);
  assert.match(again, /value="0.2 {2}0.21"/);
  assert.match(again, /value="2026-12-01"/);
  assert.match(again, /Go back to the table's value/);
});

test("a refusal is shown in the place of a result", () => {
  assert.match(outcomeHtml("friction", { ok: false, error: "Give at least three." }), /Give at least three/);
});

test("bars stay inside their scale", () => {
  const html = rangeBars([{ label: "Table", low: 0.04, high: null }, { label: "Yours", low: 0.1, high: 0.3 }], { one: true });
  for (const [, x, w] of html.matchAll(/<rect x="([\d.]+)" y="3" width="([\d.]+)"/g)) {
    assert.ok(Number(x) >= 0 && Number(x) + Number(w) <= 100.01);
  }
  assert.match(html, /0\.040 to no limit/);
});

test("before and after", () => {
  const range = (low, high) => ({ low, high, median: low, unlimited: { low: false, high: false } });
  const report = (survive, low, high, first) => ({
    survive_share: survive,
    modes: [{ mode: "a.wear", inputs: ["PLA on steel.wear_rate"] }, { mode: "b.heat", inputs: ["duty.ambient"] }],
    ranking: [{ mode: "a.wear", name: first, reserve: range(low, high) }, { mode: "b.heat", name: "Heat", reserve: range(1, 2) }],
  });
  const was = { report: report(0.19, 0.04, 6.6, "Wear") };
  const is = { report: report(0, 0.12, 0.27, "Wear") };
  const tests = [
    { n: 1, result: was, loadcase: {} },
    { n: 2, result: is, loadcase: { pair: [{ a: "PLA", b: "steel", wear_rate: mu }] } },
  ];
  const change = beforeAfter(tests, is);
  assert.equal(change.test, 1);
  assert.deepEqual(change.rows.map((r) => r.mode), ["a.wear"]);
  assert.deepEqual(change.fails.map((f) => f.toFixed(2)), ["0.81", "1.00"]);
  assert.match(beforeAfterHtml(change), /0\.040 to 6\.6.*0\.12 to 0\.27/s);
  assert.equal(beforeAfter(tests, was), null);
});

test("the page of an experiment leaves once its results are out of date no more", () => {
  assert.equal(overtaken({ busy: null, stale: true }), false); // the value is given and nothing was tested
  assert.equal(overtaken({ busy: "Drawing the parts", stale: true }), false);
  assert.equal(overtaken({ busy: "Testing", stale: true }), true);
  assert.equal(overtaken({ busy: null, stale: false }), true);
});
