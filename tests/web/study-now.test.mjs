// node --test tests/web/study-now.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { besideTest, follow } from "../../src/beachmark3d/web/static/study-now.js";

const side = (key, now, unit) => ({ key, now, unit });
const results = (reserve) => ({ "crank_pin.overheating": { reserve, title: "Crank pin overheats" } });

test("what a study holds as now follows the design", () => {
  const done = { variable: side("load.0.force", 30, "N"), up: side("drive.speed", 60, "rpm"), points: [] };
  assert.equal(follow(done, [side("load.0.force", 15, "N"), side("drive.speed", 45, "rpm")]), true);
  assert.deepEqual([done.variable.now, done.up.now], [15, 45]);
  assert.equal(follow(done, [side("load.0.force", 15, "N"), side("drive.speed", 45, "rpm")]), false);
  const materials = { part: {}, points: [{ material: "PLA", now: true }, { material: "PETG", now: false }] };
  assert.equal(follow(materials, [], "PETG"), true);
  assert.deepEqual(materials.points.map((p) => p.now), [false, true]);
});

test("the figure of the test stands beside one of the study that differs", () => {
  const done = { variable: side("crank.throw", 15, "mm"), points: [{ at: { "crank.throw": 15 }, results: results(0.73) }] };
  const report = { samples: 400, ranking: [{ mode: "crank_pin.overheating", reserve: { median: 0.848 } }] };
  const said = besideTest(done, report);
  assert.match(said, /^At 15 mm, as now, crank pin overheats: 0\.73× here, 0\.85× in the test\./);
  assert.match(said, /median of 400 samples/);
  assert.match(besideTest(done, null), /typical values/);
  report.ranking[0].reserve.median = 0.732;
  assert.equal(besideTest(done, report), "");
  done.variable.now = 14; // a value that was not tried
  assert.equal(besideTest(done, null), "");
});
