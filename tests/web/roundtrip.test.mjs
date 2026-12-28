// The sheet of changes for SolidWorks, and the look for a newer saving.
import assert from "node:assert/strict";
import { test } from "node:test";

import { ago, noted, settledNewer, standing } from "../../src/beachmark3d/web/static/roundtrip.js";

const report = {
  names: { "b on a.d": "Pin diameter" },
  changes: [{ parameter: "b on a.d", change: "increase", from: 4, to: 6, unit: "mm", why: "wear" }],
};

test("a change is noted once, with its part, size and file", () => {
  const rows = noted(noted([], report, "one"), report, "one");
  assert.equal(rows.length, 1);
  assert.deepEqual([rows[0].name, rows[0].size, rows[0].what, rows[0].from, rows[0].to], ["b on a", "d", "Pin diameter", 4, 6]);
});

test("a length is ticked off only when the newer file gives it", () => {
  const [row] = noted([], report, "one");
  const draft = (d) => ({ joint: { "b on a": { d } } });
  assert.deepEqual(standing(row, "one", draft("6 mm")), { done: false, words: "To do in SolidWorks" });
  assert.equal(standing(row, "two", draft("6.01 mm")).done, true);
  assert.equal(standing(row, "two", draft("4 mm")).words, "As before: 4 mm");
  assert.equal(standing(row, "two", draft("5 mm")).words, "The newer file gives 5 mm, not 6 mm");
  assert.equal(standing(row, "two", {}).done, false);
  assert.equal(standing({ ...row, done: true }, "two", {}).done, true);
});

test("a file is read again only once its saving has stopped changing", () => {
  const watch = { read: 100 };
  assert.equal(settledNewer(watch, { lastModified: 100, size: 9 }), false);
  assert.equal(settledNewer(watch, { lastModified: 200, size: 4 }), false);
  assert.equal(settledNewer(watch, { lastModified: 200, size: 9 }), false);
  assert.equal(settledNewer(watch, { lastModified: 200, size: 9 }), true);
  assert.deepEqual([ago(5000), ago(60000), ago(7200000)], ["just now", "1 minute ago", "2 hours ago"]);
});
