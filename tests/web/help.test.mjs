// The help says what docs/CHECKS.md says, about every check that it lists.
//   node --test tests/web/help.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { checkRows, HEADINGS, KIND_WORDS, matching, neededBy, parseDoc, sectionsFor, subject, toHtml } from "../../src/beachmark3d/web/static/help.js";

const sections = parseDoc(readFileSync(new URL("../../docs/CHECKS.md", import.meta.url), "utf8"));
const rows = checkRows(sections);
const reportedOnly = (row) => !row.ids.length;

test("every check of the table has its working and words for its kind", () => {
  assert.ok(rows.length > 30);
  for (const row of rows.filter((r) => !reportedOnly(r))) {
    for (const suffix of row.suffixes) {
      const part = row.applies.includes("shaft") ? "shaft" : "link";
      const found = sectionsFor(sections, `any.${suffix}`, { part, name: row.failure });
      assert.ok(found.length, `${suffix} has no section`);
    }
    assert.ok(KIND_WORDS[row.kind], `${row.failure}: ${row.kind}`);
  }
});

test("every heading that is named is in the document", () => {
  for (const title of Object.values(HEADINGS)) assert.ok(sections.some((s) => s.title.startsWith(title)), title);
});

test("a check that is not listed is found by where the document names it", () => {
  const made = parseDoc("# A\n## Belts\n\nThe belt slips where `<name>.belt_slip` is below 1.\n");
  assert.equal(sectionsFor(made, "drive_belt.belt_slip")[0].title, "Belts");
  assert.equal(sectionsFor(made, "x.tooth_jump", { name: "belt jumps" }).length, 0);
});

test("a slider that overheats is shown the slider's working", () => {
  assert.equal(sectionsFor(sections, "s.overheating", { joint: "prismatic" })[0].title, "Slider overheating");
  assert.equal(sectionsFor(sections, "p.overheating", { joint: "revolute" })[0].title, "Overheating");
});

test("what a check needs is found from a field", () => {
  const need = neededBy(rows, "joint.crank_pin.clearance");
  assert.ok(need.some((r) => r.suffixes.includes("fit")));
  assert.equal(neededBy(rows, "").length, 0);
});

test("formulas, tables and links come through, and nothing else becomes a tag", () => {
  const html = toHtml("A <b> and `x<y`.\n\n    p = F / (d L)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nSource: https://example.org/a.\n");
  assert.ok(html.includes("A &lt;b&gt; and <code>x&lt;y</code>."));
  assert.ok(html.includes("<pre>p = F / (d L)</pre>"));
  assert.ok(html.includes("<td>2</td>"));
  assert.ok(html.includes('<a href="https://example.org/a" target="_blank" rel="noopener">https://example.org/a</a>.'));
});

test("search takes every word and puts the title first", () => {
  const list = [{ t: "Motor stalls", m: "drive" }, { t: "Drive", m: "a motor that stalls" }, { t: "Wear", m: "" }];
  assert.deepEqual(matching(list, "motor stalls", (x) => [x.t, x.m]).map((x) => x.t), ["Motor stalls", "Drive"]);
});

test("with nothing under the pointer it is about the failure chosen, else the contents", () => {
  assert.deepEqual(subject({ selected: { kind: "mode", name: "pin.pv" } }), { kind: "mode", id: "pin.pv" });
  assert.deepEqual(subject({ selected: null }), { kind: "contents" });
});
