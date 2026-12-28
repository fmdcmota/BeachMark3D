import assert from "node:assert/strict";
import test from "node:test";

import { added, changed, jobsHtml, paneHtml, renamed, total } from "../../src/beachmark3d/web/static/duty.js";

test("the first press makes two jobs whose shares add up, and later ones take no time", () => {
  const two = added();
  assert.deepEqual(Object.values(two).map((c) => c.share), [0.5, 0.5]);
  const three = added(changed(two, "job 1", ["drive", "speed"], "30 rpm"), "job 1");
  assert.deepEqual(three["job 3"], { share: 0, drive: { speed: "30 rpm" } });
  assert.equal(total(three).wrong, false);
});

test("an emptied field takes its table away, and a taken name is refused", () => {
  let cases = changed(added(), "job 1", ["load", "press force", "force"], "60 N");
  cases = changed(cases, "job 1", ["load", "press force", "force"], "");
  assert.deepEqual(cases["job 1"], { share: 0.5 });
  assert.equal(renamed(cases, "job 1", "job 2"), null);
  assert.deepEqual(Object.keys(renamed(cases, "job 1", "climbing")), ["climbing", "job 2"]);
});

test("shares that do not add up are said", () => {
  assert.match(total({ a: { share: 0.5 }, b: { share: 0.4 } }).text, /90%, not 100%/);
});

test("names from a file are written as text", () => {
  const html = paneHtml({ case: { "<b>": { share: 1 } } });
  assert.ok(!html.includes("<b>"));
  const table = jobsHtml({ jobs: { jobs: [{ name: "<i>", share: 1 }],
    rows: [{ name: "a", rule: "r", job: "<i>", reserves: [0.5], reserve: 0.5 }] } });
  assert.ok(!table.includes("<i>") && table.includes("jb-rules"));
});
