import test from "node:test";
import assert from "node:assert/strict";
import { chosen, html, sub, text } from "../../src/beachmark3d/web/static/working.js";

const sheet = {
  mode: "a.bush_wear", name: "Bush wears", question: "Does the <bush> wear?", reserve: 0.72,
  inputs: [{ symbol: "k", words: "wear rate", key: "x.wear_rate", value: "7e-5", range: "1e-5 to 1e-3", from: "material table" }],
  steps: [{ symbol: "h_a", words: "depth", formula: "k * 2", symbols: "k × 2", numbers: "7e-5 × 2", result: "1.4e-4" }],
  leaves_out: ["Running in."], source: "https://example.org/checks",
};

test("symbols take subscripts and names are escaped", () => {
  assert.equal(sub("σ_a"), "σ<sub>a</sub>");
  const page = html(sheet, () => "joint.x.wear_rate");
  assert.match(page, /&#60;bush&#62;|&lt;bush&gt;/);
  assert.match(page, /data-field="joint.x.wear_rate"/);
  assert.match(page, /it fails within the wanted life/);
});

test("the text holds every step", () => {
  assert.match(text(sheet), /h_a = 7e-5 × 2 = 1.4e-4/);
});

test("the one asked for, else the first failure with a working", () => {
  const report = { working: { b: {}, c: {} }, ranking: [{ mode: "a" }, { mode: "c" }] };
  assert.equal(chosen(report, "b"), "b");
  assert.equal(chosen(report, "a"), "c");
  assert.equal(chosen({}, "a"), null);
});
