// The drawing of a run: that the curves and the words come out of what the program found.
import assert from "node:assert/strict";
import { test } from "node:test";

import { findings, strip } from "../../src/beachmark3d/web/static/dynamics.js";

const found = {
  kind: "impact", time: [0, 0.01, 0.02], speed: [0, 0, 0], speed_unit: "rpm", torque: [0, 0, 0], torque_unit: "N m",
  contact: [0, 270, 0], impact: { at: 0.01 }, says: ["rail takes 14 times its standing load."],
  joints: [{ name: "main_rail", peak: 270, at: 0.01, standing: 20, factor: 13.5, force: [20, 270, 20] }],
  checks: [{ part: "rod", where: "wrist_pin.bush", name: "rod buckles", reserve: 0.5, steady: null }],
  unchecked: 2, notes: ["Typical values only."],
};

test("a strip is drawn over the time, with its largest value written", () => {
  const svg = strip("Speed", "rpm", [0, 1, 2], [["", [0, 5, 10]]]);
  assert.match(svg, /up to 10 rpm/);
  assert.equal(svg.match(/<path /g).length, 1);
});

test("an impact shows the push, the factor on each joint and what fails", () => {
  const html = findings(found);
  assert.match(html, /Rail takes 14 times/);
  assert.match(html, /13\.5\u00d7/);
  assert.match(html, /class="dy-fail"/);
  assert.match(html, /2 checks could not be made\. That is not a pass\./);
  assert.doesNotMatch(html, /Speed of the driven joint/);
  assert.doesNotMatch(html, />Rod<\/button> rod buckles/);
});
