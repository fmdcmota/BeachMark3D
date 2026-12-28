// node --test tests/web/gauge.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { gaugeHtml, place, reserveText, sentence } from "../../src/beachmark3d/web/static/gauge.js";

const spread = (n) => Array.from({ length: n }, (_, i) => 10 ** (((i * 37) % n) / n * 2.5 - 1.2));
const apart = (bricks) => new Set(bricks.map((b) => `${b.x} ${b.y}`)).size === bricks.length;

/** Every brick is inside the drawing, on its own place, and on its side of the 1× line. */
function sound(values, width) {
  const at = place(values, width);
  assert.equal(at.bricks.length, values.length);
  assert.ok(apart(at.bricks), "two bricks in one place");
  at.bricks.forEach((b, i) => {
    assert.ok(b.x >= 0 && b.x + at.size <= width && b.y >= 12, `outside: ${b.x} ${b.y}`);
    if (values[i] < 1) assert.ok(b.x + at.size < at.line, `failing brick right of 1×: ${values[i]}`);
    else assert.ok(b.x > at.line, `holding brick left of 1×: ${values[i]}`);
  });
  return at;
}

test("one result, and 150, at every width of the panel", () => {
  for (const width of [208, 268, 328, 360, 488]) {
    sound([0.89], width);
    sound(spread(150), width);
    sound(Array(150).fill(Infinity), width);
    sound(Array(150).fill(0.999), width);
  }
});

test("reserves of 0, under 0.1, above 10 and unlimited", () => {
  const at = sound([0, 0.04, 10, Infinity, 9.99], 360);
  assert.equal(at.bricks[0].x, at.bricks[1].x);
  assert.notEqual(at.bricks[0].y, at.bricks[1].y);
  assert.ok(at.bricks[2].x > at.scale && at.bricks[3].x > at.scale);
  assert.ok(at.bricks[4].x + at.size <= at.scale + at.pitch);
});

test("two failures at one place stack, and the pointer stands over them", () => {
  const at = sound([0.89, 0.89], 360);
  assert.equal(at.bricks[0].x, at.bricks[1].x);
  assert.equal(at.pointer(0.89, at.bricks[0]).y, at.bricks[1].y - 2);
});

const row = (name, median, more = {}) => ({
  name, mode: name, reserve: { median, unlimited: { median: median === null } }, ...more,
});
const report = (...ranking) => ({
  ranking, survive_share: 0.07, not_assessed: [{}], life_wanted: { value: 100 }, confidence: "clear",
});

test("states: before, testing, result, out of date, broken, compared", () => {
  const found = report(row("Pin overheats", 0.89), row("Rod cracks", null));
  const bare = gaugeHtml({}, 360);
  assert.ok(!bare.includes("g-reading") && !bare.includes("g-brick"));
  assert.match(gaugeHtml({ testing: {} }, 360), /g-mark/);
  assert.match(gaugeHtml({ testing: { share: 0.45 } }, 360), /scaleX\(0\.45\)/);
  const shown = gaugeHtml({ report: found }, 360);
  assert.match(shown, /g-figure fails">0\.89×/);
  assert.match(shown, /93%<\/strong><span>fail within 100 h/);
  assert.match(gaugeHtml({ report: found, stale: true }, 360), /g-figure ">/);
  for (const empty of [report(), report(row("Parts collide", 0, { kind: "clash" }), row("Pin", 2))]) {
    const html = gaugeHtml({ report: empty }, 360);
    assert.ok(!html.includes("g-reading") && !html.includes("g-brick"));
  }
  const compared = gaugeHtml({ report: found, before: { report: report(row("Motor stalls", 1.8)), label: "Test 1" } }, 360);
  assert.match(compared, /class="g-was"/);
  assert.match(compared, /in Test 1/);
  assert.equal(sentence({ report: found }),
    "2 failures on the reserve scale, 1 below 1×, first Pin overheats at 0.89×.");
});

test("words for reserves", () => {
  assert.deepEqual([0, 0.004, 0.05, 12, Infinity].map(reserveText), ["0×", "<0.01×", "0.05×", ">10×", "no limit"]);
});

test("without its figure the gauge still says what was not assessed", () => {
  const report = {
    ranking: [{ mode: "a.wear", name: "A wears", reserve: { median: 2, unlimited: {} } }],
    life_wanted: { value: 200 }, survive_share: 0.9, not_assessed: [{}, {}],
  };
  const html = gaugeHtml({ report, bare: true }, 360);
  assert.match(html, /<strong>2<\/strong>.*not assessed/);
  assert.ok(!html.includes("g-figure"));
});
