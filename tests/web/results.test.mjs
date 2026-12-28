import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  lineStrip, logPosition, logValue, offScale, reserveAt, reserveBar, sampleCycle, spansOver, stripRange, timeTicks, whenOver,
} from "../../src/beachmark3d/web/static/charts.js";
import { duration, fmt, percent, prose, quantity, times, unit } from "../../src/beachmark3d/web/static/text.js";
import {
  askPath, changedSince, checksHtml, deciding, editedSizes, fieldPath, firstTime, foremost, headline, inputName,
  modeName, moment,
  merged, isAbout, newOverlaps, places, rowFacts, unassessed, settle, testedBeyondSetup, timeText, collisionText, changeText,
  alikeGroups, otherReserve, appliedHtml, changesHtml, detailHtml, holds, offers, onRow, plain, unlooked,
} from "../../src/beachmark3d/web/static/results.js";
import { gaugeHtml } from "../../src/beachmark3d/web/static/gauge.js";
import { messagesOf } from "../../src/beachmark3d/web/static/messages.js";
import { treeLines } from "../../src/beachmark3d/web/static/tree.js";
import { compare, readings, sameChecks } from "../../src/beachmark3d/web/static/compare.js";
import {
  damageAt, defaultSpeed, lifeBar, lifeMarks, lifeRows, motionSeries, plots, selectedHeat, selectedLoad, stateText,
} from "../../src/beachmark3d/web/static/timeline.js";

const root = fileURLToPath(new URL("../..", import.meta.url));
const near = (a, b, tolerance = 1e-3) => assert.ok(Math.abs(a - b) <= tolerance, `${a} != ${b}`);

// Real reports of the three examples, made once by the command line tool.
let folder;
const reports = {};

before(() => {
  folder = mkdtempSync(join(tmpdir(), "beachmark-"));
  const venv = [".venv/Scripts/python.exe", ".venv/bin/python"].map((p) => join(root, p));
  const python = process.env.PYTHON ?? venv.find(existsSync) ?? "python";
  for (const name of ["slider_crank", "geared_winch", "hinged_lid"]) {
    const file = join(folder, `${name}.json`);
    execFileSync(
      python,
      ["-m", "beachmark3d.cli", "run", `examples/${name}/main.asm.txt`,
        `examples/${name}/loadcase.toml`, "--samples", "400", "--json", file],
      { cwd: root, env: { ...process.env, PYTHONPATH: join(root, "src") }, stdio: "ignore" },
    );
    reports[name] = JSON.parse(readFileSync(file, "utf8"));
  }
});
after(() => rmSync(folder, { recursive: true, force: true }));

test("headline of a mechanism that is likely to fail", () => {
  const h = foremost(reports.slider_crank);
  assert.equal(h.tone, "bad");
  assert.equal(h.hot, "Crank pin overheats");
  assert.match(h.title, /^Crank pin overheats first, typically after about [\d.]+ min$/);
  assert.match(h.share, /^Something fails within 200 h in \d+% of samples\.$/);
  assert.match(h.missing, /^\d+ things could not be assessed\. (Either|Any of them) could fail earlier\.$/);
  assert.equal(h.disclaimer, "Estimate for comparing designs, not a certification.");
  // On screen: two lines that read as one sentence, then the facts.
  assert.equal(h.lead, "Crank pin overheats first");
  assert.match(h.then, /^typically after about [\d.]+ min$/);
  assert.match(h.facts.map((f) => `${f.strong ?? ""} ${f.text}`.trim()).join("; "),
    /^\d+% fail within 200 h; \d+ not assessed; Next Crank pin bush wears$/);
});

test("headline of mechanisms that are likely to last is never a plain pass", () => {
  for (const [name, life] of [["geared_winch", "50 h"], ["hinged_lid", "200 h"]]) {
    const h = foremost(reports[name]);
    assert.equal(h.title, `No failure likely within ${life}`);
    assert.match(h.then, /\d not assessed$/);
    assert.match(h.detail, /^Nearest its limit: .+, which /);
    // Things were left unchecked, so it must not read as all clear.
    assert.notEqual(h.tone, "ok");
    assert.match(h.missing, /could not be assessed/);
  }
});

const row = (mode, over = {}) => ({
  rank: 1, mode, where: mode.split(".")[0], part: "rod", kind: "wear", title: "wears",
  name: "A wears", lead_share: 0.3, fail_share: 0.5,
  reserve: { low: 0.5, median: 0.8, high: 2, unlimited: {} },
  life: { low: 1, median: 100, high: 300, never: {} },
  ...over,
});
const made = (ranking, survive, confidence = "leaning") => ({
  close: ranking[0]?.lead_share < 0.45, ranking, survive_share: survive, confidence, not_assessed: [], disclaimer: "d",
  life_wanted: { value: 200 },
});

test("a share that still fails is said on the second line", () => {
  const calm = { ...made([row("a.bush_wear")], 0.82), not_assessed: [{}, {}] };
  assert.equal(foremost(calm).then, "18% still fail, 2 not assessed");
  assert.equal(foremost({ ...calm, survive_share: 0.96 }).then, "2 not assessed");
});

test("the leading failure has one time, that of the samples where it comes first", () => {
  const report = settle(JSON.parse(JSON.stringify(reports.slider_crank)));
  const [top, second] = report.ranking;
  const first = report.first_after.median;
  assert.equal(top.life.median, first);
  assert.ok(top.life.overall > first);
  assert.equal(second.life.overall, undefined);
  // The axis and the share of limit used agree with it.
  near(damageAt(top, first, 200), 1);
  near(lifeBar(top, 600).median, logPosition(first, 1 / 3600, 600));
  assert.equal(duration(first), foremost(report).then.replace(/^.*about /, ""));
  // Where most samples hold, the typical one goes by its reserve, like the other rows.
  const rare = { ...top, fail_share: 0.26, reserve: { median: 1.5 } };
  near(damageAt(rare, 200, 200), 1 / 1.5);
  // Asked again, nothing changes.
  assert.equal(settle(report).ranking[0].life.median, first);
});

test("headline says when it is open", () => {
  const two = [
    row("crank_pin.overheating", { name: "Crank pin overheats" }),
    row("crank_pin.bush_wear", { name: "Crank pin bush wears past its limit" }),
  ];
  // The place that both share is said once.
  assert.equal(foremost(made(two, 0.1)).title, "Crank pin overheats or bush wears first");
  // 50% survive: neither side reaches 65%.
  assert.match(foremost(made(two, 0.5)).title, /^No clear answer\. Most often first: crank pin overheats/);
  assert.match(foremost(made(two, 0.6)).title, /^No clear answer\. Nearest its limit: crank pin/);
  const open = foremost({ ...made(two, 0.5), first_after: { median: 0.05, never: {} } });
  assert.equal(open.lead, "No clear answer");
  assert.equal(open.then, "most often first: crank pin overheats or bush wears");
  assert.equal(foremost(made([], 0)).title, "Nothing could be assessed");
  assert.equal(foremost(made([two[0]], 1, "nominal values only")).share,
    "With typical values, nothing fails within 200 h.");
});

test("the time of the answer is that of the samples in which it comes first", () => {
  const top = row("a.bush_wear", { lead_share: 0.9 });
  const after = { low: 0.01, median: 0.057, high: 1, never: {} };
  const h = foremost({ ...made([top], 0.1), first_after: after });
  assert.equal(h.title, "A wears first, typically after about 3.4 min");
  assert.equal(foremost(made([top], 0.1)).title, "A wears first");
  assert.equal(firstTime(after, true), "after about 3.4 min");
  assert.equal(firstTime({ ...after, median: 0 }, false), "on the first cycle");
  assert.equal(firstTime(null, false), "");
});

test("a reserve that is not a factor on the load is not called one", () => {
  const says = (mode) => foremost(made([row(mode, { reserve: { median: 1.6, unlimited: {} } })], 1)).detail;
  assert.match(says("a.bush_wear"), /could take about 1\.6 times the load\.$/);
  assert.match(says("a.drives_back"), /has about 1\.6 times the friction it needs to hold\.$/);
  assert.match(says("a.hub_split"), /has a strength about 1\.6 times the stress from pressing it on\.$/);
  assert.match(says("a.shaft_yield"), /has a strength about 1\.6 times the stress from pressing it on\.$/);
});

test("inputs are named in words and lead to their field in the setup", () => {
  const report = { names: { "rod.eye_width": "Rod, width across the pin hole boss" } };
  assert.equal(inputName(report, "rod.eye_width"), "Rod, width across the pin hole boss");
  const loadcase = { load: [{ name: "lid", moment: "1 N*m" }], gear: { mesh: {} }, drive: { joint: "rail" } };
  const design = { joints: [{ name: "rail", kind: "prismatic" }], bodies: [{ name: "rod" }] };
  const at = (key) => fieldPath(key, loadcase, design);
  assert.equal(at("load.lid"), "load.0.moment");
  assert.equal(at("drive.effort"), "drive.motor_force");
  assert.equal(at("rail.length"), "joint.rail.length");
  assert.equal(at("mesh.module"), "gear.mesh.module");
  assert.equal(at("rod.eye_width"), "part.rod.eye_width");
  assert.equal(at("joint.motor"), "joint.motor");
  // Materials and weights have no field.
  assert.equal(at("PLA.max_temp"), null);
  assert.equal(at("rod.mass"), null);
});

test("the reserve bar says its range in words and marks what is off the axis", () => {
  const bar = reserveBar({ low: 0.37, median: 0.85, high: 3.4, unlimited: {} }, "bad");
  assert.match(bar, /aria-label="Reserve 0\.85, 5 to 95 range 0\.37 to 3\.4\. Below 1 fails\."/);
  assert.match(bar, /class="rb-one" x1="50\.00%"/);
  // The band takes the heat colours of where it stands: red below 1, not so far above.
  assert.match(bar, /<stop offset="0\.00%" stop-color="rgb\(222, 45, 38\)"\/>/);
  assert.match(reserveBar({ low: 2, median: 40, high: 60, unlimited: {} }, "ok"), /<path class="rb-mark"/);
});

test("damage grows with time for wear and fatigue", () => {
  // Median life 100 h: a quarter used at 25 h, past the limit at 150 h.
  near(damageAt(row("a.bush_wear"), 25), 0.25);
  near(damageAt(row("a.bush_wear"), 150), 1.5);
  near(damageAt(row("a.fatigue", { kind: "fatigue", life: { median: null, never: { median: true } } }), 1e4), 0);
  near(damageAt(row("a.fatigue", { kind: "fatigue", life: { median: 0, high: 0, never: {} } }), 0), 1);
});

test("heat follows the warming curve and loads are there from the start", () => {
  const hot = row("a.overheating", { kind: "heat" });
  near(damageAt(hot, 0), 0);
  // At 10 min: (1 - e^-3) / 0.8 = 0.950213 / 0.8 = 1.187766.
  near(damageAt(hot, 1 / 6), 1.187766, 1e-5);
  // A reserve of 0.8 found for a run of 1 / 6 h is reached at the end of that run.
  near(damageAt(hot, 1 / 6, 1 / 6), 1.25);
  // Pressure times speed warms the bush up in the same way.
  near(damageAt(row("a.pv", { kind: "heat" }), 0, 200), 0);
  near(damageAt(row("drive.stall", { kind: "function" }), 0), 1.25);
  near(damageAt(row("a.shear", { kind: "overload", reserve: { unlimited: { median: true } } }), 9), 0);
  assert.equal(stateText(0.62), "62%");
  assert.equal(stateText(0.001), "<1%");
  assert.equal(stateText(1), "100%");
  assert.equal(stateText(1.25), "over 100%");
});

test("friendly durations", () => {
  assert.equal(duration(0), "first cycle");
  assert.equal(duration(30 / 3600), "30 s");
  assert.equal(duration(0.105334), "6.3 min"); // 0.105334 h x 60 = 6.32 min
  assert.equal(duration(2.5), "2.5 h");
  assert.equal(duration(156.638), "157 h");
  assert.equal(duration(1214.14), "1,210 h");
  assert.equal(duration(4797770), "over 100,000 h");
  assert.equal(duration(null), "never");
  const life = (median, never = false, high = 9) => ({ median, high, never: { low: never, median: never } });
  assert.equal(timeText(life(null, true), 200), "not at this load");
  assert.equal(timeText(life(500), 200), "beyond 200 h");
  // The middle sample outlives the wanted time, but the weakest ones do not.
  const weak = { ...life(null, true), early: true, low: 0.1, never: { low: false, median: true } };
  assert.equal(timeText(weak, 200), "beyond 200 h, 6 min at worst");
  assert.equal(timeText(life(0, false, 0), 200), "first cycle");
  assert.equal(percent(0.001), "<1%");
  assert.equal(percent(0.999), ">99%");
  // 2 in 400 is not none, and 398 in 400 is not all.
  assert.equal(percent(2 / 400), "1%");
  assert.equal(percent(398 / 400), ">99%");
});

test("units and reserves are printed as a person writes them", () => {
  assert.equal(unit("N*m"), "N·m");
  assert.equal(unit("mm3/N/m"), "mm³/(N·m)");
  assert.equal(unit("W/m^2"), "W/m²");
  assert.equal(quantity(30, "N"), "30 N");
  assert.equal(quantity(20, "deg"), "20°");
  assert.equal(quantity(0.0005, "mm3/N/m"), "5×10⁻⁴ mm³/(N·m)");
  assert.equal(fmt(1.25e8), "1.25×10⁸");
  assert.equal(prose("Includes 0.014 N*m at 5 degC and 20 deg, 3 um wide."), "Includes 0.014 N·m at 5 °C and 20°, 3 µm wide.");
  assert.equal(prose("2 constructor turns of 4 mm"), "2 constructor turns of 4 mm");
  assert.equal(times(0.783), "0.78×");
  assert.equal(times(42), ">10×");
});

test("log axis ticks and scales", () => {
  // Four decades from 0.01 to 100: 1 is halfway.
  near(logPosition(1, 0.01, 100), 0.5);
  near(logValue(0.5, 0.01, 100), 1);
  near(reserveAt(1), 0.5);
  assert.equal(reserveAt(0), 0);
  assert.equal(reserveAt(600), 1);
  const ticks = timeTicks(1 / 3600, 600);
  assert.deepEqual(ticks.map((t) => t.label),
    ["1 s", "10 s", "1 min", "10 min", "1 h", "10 h", "100 h"]);
  near(ticks[0].at, 0);
  // 1 h is 3600 s on an axis of 2,160,000 s: ln 3600 / ln 2160000 = 0.5615.
  near(ticks[4].at, 0.5615);
  // Ticks closer than the gap lose their label but stay.
  const sparse = timeTicks(1 / 3600, 600, 0.2);
  assert.equal(sparse.length, 7);
  assert.equal(sparse[1].label, "");
});

test("failures expected on the axis are those that are likely and come before its end", () => {
  const report = made([
    row("a.bush_wear", { rank: 1, life: { low: 1, median: 100, high: 300, never: {} } }),
    row("b.bush_wear", { rank: 2, fail_share: 0.01 }),
    row("c.bush_wear", { rank: 3, life: { low: 1, median: 5000, high: 9000, never: {} } }),
    row("d.overheating", { rank: 4, life: { low: 1, median: null, high: null, never: { median: true } } }),
  ], 0.2);
  assert.deepEqual(lifeMarks(report).map((r) => r.rank), [1]);
});

test("the life view shows the first of the list of failures, and the selected one", () => {
  const ranking = [..."abcdefg"].map((where, i) => row(`${where}.bush_wear`, { rank: i + 1, where, part: where }));
  const ranks = (selected, rows = ranking) => lifeRows(made(rows, 0.2), selected).map((r) => r.rank);
  assert.deepEqual(ranks(null), [1, 2, 3, 4, 5]);
  assert.deepEqual(ranks({ kind: "mode", name: "g.bush_wear" }), [1, 2, 3, 4, 5, 7]);
  assert.deepEqual(ranks({ kind: "mode", name: "b.bush_wear" }), [1, 2, 3, 4, 5]);
  // Alike ones share a line, as in the list, and one of them that is selected has its own as well.
  const pins = [1, 2, 3].map((n) => row(`pin[${n}].bush_wear`, { rank: n, where: `pin[${n}]`, part: `planet[${n}]` }));
  const rest = ranking.slice(3);
  assert.deepEqual(ranks(null, [...pins, ...rest]), [1, 4, 5, 6, 7]);
  assert.deepEqual(ranks({ kind: "mode", name: "pin[3].bush_wear" }, [...pins, ...rest]), [1, 4, 5, 6, 7, 3]);
});

test("a life bar runs from the 5 to the 95 percent life, and is left out when nothing comes", () => {
  const bar = lifeBar(row("a.bush_wear", { life: { low: 1 / 3600, median: 1, high: null, never: { high: true } } }), 1);
  assert.deepEqual(bar, { low: 0, high: 1, median: 1 });
  assert.equal(lifeBar(row("a.bush_wear", { life: { low: null, never: { low: true } } }), 1), null);
  assert.equal(lifeBar(row("a.bush_wear", { life: { low: 5, median: 9, high: 12, never: {} } }), 1), null);
});

test("playback speed suits the period", () => {
  assert.equal(defaultSpeed(2), 1);
  assert.equal(defaultSpeed(0.5), 0.25); // 0.5 / 0.25 = 2 s a cycle
  assert.equal(defaultSpeed(0.05), 0.1);
  assert.equal(defaultSpeed(24), 2); // 24 / 2 = 12 s a cycle
});

test("cycle series, chart range and the selected load", () => {
  // Four steps sit at 0.125, 0.375, ... so 0.25 is halfway between the first two.
  near(sampleCycle([0, 4, 8, 4], 0.25), 2);
  near(sampleCycle([0, 4, 8, 4], 0), 2); // between the last and the first
  // A shaft at 45, 135, 225 and 315 degrees is at 0 where the cycle closes, not at 180.
  near(sampleCycle([45, 135, 225, 315], 0, 360), 0);
  near(sampleCycle([45, 135, 225, 315], 0.9999, 360), 360, 0.1);
  const turning = motionSeries({ drive: { joint: "main_bearing", unit: "deg", value: [45, 135, 225, 315] }, turns: 1 });
  assert.equal(turning.label, "Angle of main bearing");
  assert.equal(turning.ramp, 360);
  assert.equal(motionSeries({ drive: { joint: "lid", unit: "deg", value: [10, 80, 80, 10] }, turns: 1 }).ramp, 0);
  assert.match(lineStrip({ ...turning, period: 1 }), /aria-label="Position in the cycle\. Angle of main bearing through one cycle"/);
  assert.match(lineStrip({ values: [1, 3], limit: 2, unit: "N", label: "Motor force", period: 1 }), /peak 3 N, available 2 N, more than is available/);
  assert.equal(stripRange([0, 1], 2).lo, 0);
  assert.ok(stripRange([-1, 1], 2).lo < -2);
  const html = lineStrip({ values: [-0.1, 0.4], limit: 0.8, unit: "N*m", label: "Motor torque", period: 3 });
  assert.match(html, /peak 0\.4 N·m, available 0\.8 N·m/);
  assert.match(html, />0\.8 N·m available</);
  assert.match(html, />-0\.5<.*>0<.*>0\.5</); // round steps, below zero too
  assert.match(html, />3 s</);
  const result = {
    loads: { joints: { pin: { force: [[3, 4, 0]] } }, meshes: {} },
    places: { "pin.bush_wear": { kind: "joint", name: "pin" } },
  };
  assert.deepEqual(selectedLoad(result, { kind: "mode", name: "pin.bush_wear" }).values, [5]);
  assert.equal(selectedLoad(result, { kind: "body", name: "rod" }), null);
});

test("where a curve is over its limit is said by the clock of the cycle", () => {
  // Steps of 0.25 around 0.125: it crosses 2 halfway from 0 to 4, at 0.25 and at 0.75.
  const spans = spansOver([0, 4, 4, 0], 2);
  assert.equal(spans.length, 1);
  near(spans[0][0], 0.25);
  near(spans[0][1], 0.75);
  assert.equal(whenOver(spans, 2), "from 0.5 to 1.5 s");
  assert.equal(whenOver(spansOver([4, 0, 4, 0], 2), 2), "for 50% of the cycle");
  assert.equal(whenOver(spansOver([4, -4, 4], 2), 1), "for 67% of the cycle"); // it is under where it changes sign
  assert.equal(whenOver(spansOver([4, 4], 2), 1), "all the time");
  assert.deepEqual([spansOver([1, 1], 2), whenOver([], 1)], [[], ""]);
  assert.match(lineStrip({ values: [0, 4, 4, 0], limit: 2, unit: "N", label: "Motor force", period: 2 }), />peak 4, too much from 0\.5 to 1\.5 s</);
});

test("a limit far over the curve is told in words and does not press the curve flat", () => {
  assert.deepEqual([offScale([1, 2], 7), offScale([1, 2], 9), offScale([1, 2], undefined)], [false, true, false]);
  const html = lineStrip({ values: [1, 2], limit: 200, unit: "N", label: "Force at pin", says: "is its limit", period: 1 });
  assert.match(html, />200 N is its limit, off the scale</);
  assert.doesNotMatch(html, /class="tm-limit"/);
  assert.ok(Number(/data-hi="([\d.]+)"/.exec(html)[1]) < 4);
});

test("friction heat has the course of force times speed, the average of the test, and its limit", () => {
  const value = (v, unit) => ({ value: v, unit });
  const figures = {
    "friction power": value(0.2, "W"), "temperature rise": value(40, "degC"),
    "temperature reached": value(65, "degC"), "highest service temperature": value(50, "degC"),
  };
  const result = {
    report: { modes: [{ mode: "pin.overheating", figures }], ranking: [] },
    loads: { effort: [1], available: 2, unit: "N*m", joints: { pin: { force: [[1, 0, 0], [3, 0, 0]], radial: [1, 3] } }, meshes: {} },
    motion: { joints: { pin: { rate: [-10, 10] } } },
    places: { "pin.overheating": { kind: "joint", name: "pin" }, "pin.bush_wear": { kind: "joint", name: "pin" }, "drive.stall": { kind: "drive", name: "pin" } },
  };
  const heat = selectedHeat(result, { kind: "joint", name: "pin" });
  near(heat.values[0], 0.1);
  near(heat.values[1], 0.3);
  near(heat.average, 0.2);
  near(heat.limit, 0.125); // 25 of the 40 degrees are to spare
  assert.equal(heat.says, "brings it to 50 °C");
  const names = (name) => plots(result, name && { kind: "mode", name }).map(([n]) => n);
  assert.deepEqual(names("pin.overheating"), ["heat", "load", "motor"]);
  assert.deepEqual(names("pin.bush_wear"), ["load", "heat", "motor"]);
  assert.deepEqual([names("drive.stall"), names(null)], [["motor"], ["motor"]]);
  // Nothing is made up where the test found no temperature, or nothing turns.
  assert.equal(selectedHeat({ ...result, report: { modes: [], ranking: [] } }, { kind: "joint", name: "pin" }), null);
  assert.equal(selectedHeat({ ...result, motion: { joints: { pin: { rate: [0, 0] } } } }, { kind: "joint", name: "pin" }), null);
  const html = lineStrip({ ...heat, period: 1 });
  assert.match(html, /0\.2 W on average, brings it to 50 °C 0\.125 W, more than it can take/);
  assert.match(html, /class="tm-mean fails"/);
});

test("what changed since the last run", () => {
  const a = row("a.bush_wear", { reserve: { median: 1, unlimited: {} } });
  const b = row("b.bush_wear", { reserve: { median: 2, unlimited: {} } });
  const later = { ranking: [
    { ...b, reserve: { median: 2.05, unlimited: {} } }, // 2.5%: not listed
    { ...a, reserve: { median: 1.6, unlimited: {} } },
  ] };
  const diff = changedSince({ ranking: [a, b] }, later);
  assert.equal(diff.first.changed, true);
  assert.deepEqual([...diff.moved], [["a.bush_wear", { was: 1, now: 1.6 }]]);
  assert.deepEqual(diff.gone, []);
});

test("the server sends the reserves of a tried change as numbers", () => {
  const tried = reports.slider_crank.changes.filter((c) => c.reserve);
  assert.ok(tried.length);
  for (const c of tried) {
    assert.ok(c.reserve.to > c.reserve.from);
    assert.match(c.result, /^With typical values the reserve goes from /);
  }
});

test("a size is named in words", () => {
  const app = { state: { design: { bodies: [{ name: "rod", params: [{ name: "thick", label: "Thickness" }] }] } } };
  assert.equal(editedSizes(app, [{ part: "rod", param: "thick" }]), "Sets the rod's thickness");
  assert.equal(editedSizes(app, [{ path: ["joint", "a", "d"] }]), "");
});

test("suggestions that set one input to nearly the same value are one, and the larger step wins", () => {
  const change = (parameter, to, mode) => ({ parameter, change: "increase", from: 8, to, unit: "mm", mode });
  const groups = merged([change("pin.length", 17, "a"), change("pin.length", 19, "b"), change("pin.length", 40, "c"),
    change("pin.d", 19, "d")]);
  assert.deepEqual(groups.map((g) => [g.apply.to, g.all.length]), [[19, 2], [40, 1], [19, 1]]);
  assert.equal(changeText({ names: { "pin.length": "Crank pin, length" } }, change("pin.length", 19)),
    "Crank pin length 8 → 19 mm");
  assert.equal(collisionText([["crank", "rod"]]), "Crank and rod would run into each other");
});

test("the two figures that decide a failure", () => {
  const wear = { "depth per cycle": { value: 1, unit: "um" }, "wear limit": { value: 0.3, unit: "mm" } };
  const found = deciding(wear, row("a.bush_wear"), 200);
  assert.equal(found.label, "Depth worn in 200 h");
  near(found.value, 0.375); // 0.3 mm over a reserve of 0.8
  const hot = {
    "temperature reached": { value: 59, unit: "degC" },
    "highest service temperature": { value: 50, unit: "degC" },
  };
  assert.equal(deciding(hot, row("a.overheating"), 200).value, 59);
  assert.equal(deciding({ PV: { value: 1, unit: "" } }, row("a.pv"), 200), null);
});

test("only parts that run into each other since a change are reported", () => {
  const pair = (a, b) => ({ a, b });
  assert.deepEqual(newOverlaps([pair("rod", "crank"), pair("rod", "ram")], [pair("crank", "rod")]),
    [pair("rod", "ram")]);
  assert.deepEqual(newOverlaps([pair("rod", "ram")], null), []);
});

test("give texts that name a field", () => {
  assert.equal(askPath("crank \"pin\" 2.eye_width"), 'crank "pin" 2.eye_width');
  assert.equal(askPath("rod.eye_width"), "rod.eye_width");
  assert.equal(askPath("[joint.motor] with its type and sizes"), "joint.motor");
  assert.equal(askPath("flank strength against cycles for this plastic"), null);
});

test("a row gives how often it leads and how often it fails", () => {
  assert.deepEqual(rowFacts({ lead_share: 0.6, fail_share: 0.58 }), ["60%", "58%"]);
});

test("what was not assessed names each place once, and is counted in full", () => {
  assert.equal(places(["Sun 1", "Sun 2", "Ring 1", "Sun 2", "Carrier hub"]), "Sun 1, 2; ring 1; carrier hub");
  assert.equal(places(["Planet 1 teeth", "Planet 2 teeth"]), "Planet 1, 2 teeth");
  const gap = { where: "bodies", title: "whether parts hit" };
  const other = { where: "pin", title: "wear" };
  assert.deepEqual(unassessed({ not_assessed: [gap, other], works: { not_assessed: [gap] } }), [gap, other]);
});

test("the time of the first failure stands before the next one", () => {
  const two = [row("a.bush_wear", { name: "A wears" }), row("b.bush_wear", { name: "B wears", where: "b" })];
  const h = foremost({ ...made(two, 0.5), close: false, first_after: { median: 0.05, never: {} } });
  assert.deepEqual(h.facts.map((f) => f.text), ["Typically after about 3 min", "fail within 200 h", "B wears"]);
});

test("the answer warns when another way down would change it", () => {
  const report = reports.slider_crank;
  const gravity = (changes_answer) => ({ ...report, gravity: { ...report.gravity, changes_answer } });
  assert.match(foremost(gravity(true)).down, /way is down/);
  assert.equal(foremost(gravity(false)).down, "");
});

test("what was tested adds only what the setup panel leaves out", () => {
  const load = { name: "weight on_foot", schedule: [[0, 1], [0.26, 0]], pull_of: null };
  const report = {
    gravity: { note: "weight acts along -z of the design" },
    test: { drive: { mode: "continuous" }, loads: [load, { name: "steady", schedule: null, pull_of: null }] },
  };
  assert.deepEqual(testedBeyondSetup(report), [
    "Weight acts along -z of the design",
    "Weight on foot: times 1 at 0%, 0 at 26% of the cycle",
  ]);
  report.test = { drive: { mode: "sweep" }, loads: [] };
  assert.equal(testedBeyondSetup(report).length, 2);
});

const works = (state, over = {}) => ({
  ...made([row("arm.wear")], 0.1),
  ranking_note: "",
  works: {
    state, verdict: "It won't move: a.", change: "Change first: b.", once: false, lead: "drive.jam",
    checks: [{ id: "drive.jam", say: "it needs 2 N at 43 deg, mostly for friction" }], not_assessed: [], ...over,
  },
});

test("headline leads with whether it works, and what fails first comes second", () => {
  const h = headline(works("no"));
  assert.deepEqual([h.tone, h.title, h.change], ["bad", "Won't move", "Change first: b."]);
  // Where in the motion is left to the list.
  assert.equal(h.reason, "It needs 2 N, mostly for friction");
  assert.equal(h.then, "");
  assert.equal(headline(works("no", { once: true })).then, "A wears first");
  assert.equal(headline(works("barely", { verdict: "It works, by this estimate, but only just: x." })).title, "Only just works");
  assert.equal(headline(works("barely", { verdict: "It may not move: x." })).title, "May not move");
  // Where it works, the headline is what fails first, and nothing is ever green.
  const yes = headline(works("yes"));
  assert.deepEqual([yes.title, yes.tone], ["A wears first", "bad"]);
});

test("the panel says so where nobody could look for parts that run into each other", () => {
  const unseen = headline(works("yes", { unseen: "the app could not check" })).unseen;
  assert.equal(unseen, "Only if no parts run into each other, which the app could not check.");
  assert.equal(headline(works("yes", { unseen: "" })).unseen, "");
});

test("the change the report names first stays first, and one that can be applied follows", () => {
  const advice = { mode: "drive.jam", parameter: "post.friction", change: "decrease", to: null };
  const stronger = { mode: "drive.jam", parameter: "drive.motor_torque", change: "increase", from: 0.18, to: 0.65, unit: "N*m", edits: [{}] };
  const both = headline({ ...works("no"), changes: [advice, stronger] });
  assert.deepEqual([both.change, both.fix], ["Change first: b.", 1]);
  assert.match(both.or, /^Or .*0\.65/);
  const only = headline({ ...works("no"), changes: [stronger] });
  assert.deepEqual([only.or, only.fix], ["", 0]);
  assert.match(only.change, /^Change first: .*0\.65/);
});

test("where it cannot be said, the second line is what to give", () => {
  const gap = { minor: false, reason: "no load is given; more", needs: ["drive.motor_torque"] };
  const h = headline(works("unknown", { not_assessed: [gap] }));
  assert.deepEqual([h.title, h.reason, h.ask], ["Can't say whether it works", "No load is given", "drive.motor_torque"]);
});

test("a joint that nobody settled leads the answer, with the way to it", () => {
  const gap = { minor: false, title: "whether every joint is there", needs: ["proposal.p7"],
    reason: "1 joint is undecided, so the test is without it: crank on pin b (turning)" };
  const report = works("unknown", { checks: [], not_assessed: [gap] });
  const h = headline(report);
  assert.equal(h.reason, "1 joint is undecided, so the test is without it: crank on pin b (turning)");
  assert.equal(h.ask, "proposal.p7");
  const app = { state: { design: { proposals: [{ id: "p7", parts: ["pin_b", "crank"] }] }, loadcase: {}, schema: {} } };
  assert.match(checksHtml(report, null, new Set(), app), /data-ask="proposal\.p7"[^>]*>Pin b and crank: is this a joint\?</);
});

test("each check is a line, and what was not checked follows", () => {
  const check = {
    id: "drive.jam", title: "Friction lock", state: "fails", say: "friction locks it at 72 deg",
    reserve: { median: 0, unlimited: {} },
  };
  const gap = { title: "whether the pins turn freely", reason: "no clearance is given" };
  const passed = { ...check, id: "motion.range", state: "passes", say: "it can make its whole motion" };
  const html = checksHtml(works("no", { checks: [check, passed], not_assessed: [gap] }), { kind: "mode", name: "drive.jam" });
  assert.match(html, /1 check passed[^]*data-check="motion.range"[^]*1 not checked/);
  assert.match(html, /data-check="drive.jam"/);
  assert.match(html, /aria-pressed="true"/);
  assert.match(html, /aria-label="Fails"[^]*Friction lock[^]*0×[^]*Friction locks it at 72°/);
  assert.match(html, /aria-label="Not checked"[^]*Whether the pins turn freely/);
  assert.equal(checksHtml(works("yes", { checks: [] }), null), "");
});

test("parts that hit say where once their line is picked", () => {
  const id = "rod|frame.moving.clash";
  const check = { id, title: "Rod hits frame", state: "fails", say: "rod hits frame at 72 deg",
    said: "Rod hits frame at 72 deg, near x 1, y 2, z 3 mm. Move one.", reserve: { median: 0, unlimited: {} } };
  const report = works("no", { checks: [check] });
  assert.doesNotMatch(checksHtml(report, null), /near x|0×/);
  assert.match(checksHtml(report, { kind: "mode", name: id }), /near x 1/);
});

test("the moment of a check is where the drive is nearest to it", () => {
  const motion = { period: 4, times: [0, 1, 2, 3], drive: { joint: "crank", value: [0, 90, 180, 270] } };
  assert.equal(moment(motion, { value: 100, unit: "deg", joint: "crank" }), 0.25);
  assert.equal(moment(motion, { value: 355, unit: "deg", joint: "crank" }), 0);
  assert.equal(moment(motion, { value: 100, unit: "deg", joint: "other" }), null);
  assert.equal(moment(motion, null), null);
});

test("two tests: what failed more often is said to be worse, and what moved is named", () => {
  const of = (survive, fail_share, median) => ({
    ...made([row("a.bush_wear", { name: "A wears", fail_share, reserve: { median, unlimited: {} } })], survive),
    samples: 400,
  });
  const found = compare(of(0.82, 0.11, 3.9), of(0.7, 0.21, 2.6), "Test 1");
  assert.deepEqual(found.rows.map((r) => [r.label, r.was, r.now, r.word]), [
    ["Fail within 200 h", "18%", "30%", "worse"],
    ["Nearest its limit", "A wears", "the same", ""],
    ["Its reserve", "3.9×", "2.6×", ""],
  ]);
  assert.deepEqual(found.moved.map((m) => m.text), ["11% → 21% fail, 3.9× → 2.6×"]);
  assert.equal(compare(of(0.8, 0.1, 2), of(0.79, 0.1, 2), "Test 1").rows[0].word, "about the same");
});

test("the failures of a part are those of its joints too", () => {
  const design = { joints: [{ name: "knee", parent: "thigh", child: "shin" }] };
  const places = { "knee.wear": { kind: "joint", name: "knee" } };
  const found = row("knee.wear", { where: "knee", part: "thigh" });
  assert.ok(isAbout(found, { kind: "body", name: "shin" }, design, places));
  assert.ok(isAbout(found, { kind: "joint", name: "knee" }, design, places));
  assert.ok(!isAbout(found, { kind: "body", name: "foot" }, design, places));
});

test("an answer that lacks a part, or a search, says so in its first line", () => {
  const said = (verdict) => headline(works("no", { verdict })).title;
  assert.equal(said("It won't move, with a part missing: a."), "Won't move, with a part missing");
  assert.equal(said("It won't work, with clashes not checked: a."), "Won't work, with clashes not checked");
  assert.equal(said("It won't move: a."), "Won't move");
});

const tested = (ranking, survive, not_assessed = [], state = "no") =>
  ({ ...made(ranking, survive), samples: 400, not_assessed, works: { state, not_assessed: [] } });

test("a check that dropped out is not called an improvement", () => {
  const heats = row("drive.heat", { name: "Motor overheats", fail_share: 0.85 });
  const wears = row("a.bush_wear", { name: "A wears", fail_share: 0.02, reserve: { median: 3, unlimited: {} } });
  const gap = { where: "drive", title: "heat", reason: "no stall torque", needs: [] };
  const was = tested([heats, wears], 0.15);
  for (const now of [tested([wears], 0.98, [gap], "yes"), tested([wears], 0.98)]) {
    const words = compare(was, now, "Test 1").rows.map((r) => r.word).filter(Boolean);
    assert.deepEqual([...new Set(words)], ["not the same checks"]);
  }
  assert.equal(compare(tested([wears], 0.98, [], "yes"), was, "Test 1").rows[0].word, "worse");
  assert.deepEqual([sameChecks(was, was), sameChecks(was, tested([wears], 0.98))], [true, false]);
});

test("readings of one's own make a machine better known, not better or worse", () => {
  const mu = { nominal: "0.2" };
  const pair = (more) => ({ loadcase: { pair: [{ a: "PLA", b: "steel", ...more }] } });
  const [none, one, two] = [{ loadcase: {} }, pair({ mu }), pair({ mu, wear_rate: mu })];
  assert.equal(readings(one, pair({ mu }), []), null);
  assert.equal(readings(none, one, ["found"]).word, "known better");
  assert.equal(readings(two, one, ["found"]).word, "known less");
  assert.equal(readings(one, pair({ mu: { nominal: "0.3" } }), ["found"]).word, "other readings");
  const was = tested([row("a.bush_wear", { fail_share: 0.72 })], 0.28, [], "yes");
  const now = tested([row("a.bush_wear", { fail_share: 1 })], 0, [], "no");
  assert.ok(compare(was, now, "Test 1").rows.some((r) => r.word === "worse" && r.tone === "fails"));
  for (const [a, b] of [[was, now], [now, was]]) {
    const { rows, note } = compare(a, b, "Test 1", readings(none, one, ["found"]));
    assert.deepEqual([...new Set(rows.map((r) => r.word).filter(Boolean))], ["known better"]);
    assert.ok(rows.every((r) => r.tone !== "fails"));
    assert.match(note, /The machine is the same in both/);
  }
  // With something else changed as well, neither word can be said of the change.
  const both = compare(was, now, "Test 1", readings(none, one, ["found", "Speed 60 → 90 rpm"]));
  assert.ok(both.rows.every((r) => !r.word));
  assert.match(both.note, /Your own readings differ/);
});

test("the same failure at numbered copies is one line, unless their reserves lie apart", () => {
  const at = (n, reserve, over = {}) => row(`pin[${n}].overheating`, {
    where: `pin[${n}]`, part: `planet[${n}]`, reserve: { median: reserve, unlimited: { median: reserve === null } }, ...over });
  const wear = row("pin[0].bush_wear", { where: "pin[0]", part: "planet[0]" });
  const hub = row("hub.overheating", { where: "hub", part: "carrier" });
  const names = (rows) => alikeGroups(rows).map((g) => g.map((r) => r.mode));
  assert.deepEqual(names([at(2, 0.89), wear, at(1, 0.93), hub, at(0, 0.94)]), [
    ["pin[2].overheating", "pin[1].overheating", "pin[0].overheating"], ["pin[0].bush_wear"], ["hub.overheating"],
  ]);
  assert.equal(names([at(2, 0.89), at(1, 1.4)]).length, 2);
  assert.equal(names([at(2, null), at(1, null)]).length, 1);
  // Nothing is lost: every failure is in one group.
  for (const report of Object.values(reports)) {
    assert.deepEqual(alikeGroups(report.ranking).flat().map((r) => r.mode).sort(), report.ranking.map((r) => r.mode).sort());
  }
});

test("a failure that is opened offers its own changes, and none that cannot be applied has the button", () => {
  const { ranking, changes } = reports.slider_crank;
  const change = changes.find((c) => c.to !== null && ranking.some((r) => r.mode === c.mode));
  // The page adds to a change what it sets, where it can be set.
  const report = { ...reports.slider_crank, changes: changes.map((c) => (c === change ? { ...c, edits: [{ path: ["duty", "life"], value: "1 h" }] } : c)) };
  const failure = ranking.find((r) => r.mode === change.mode);
  const state = { loadcase: {}, busy: null, stale: false };
  const html = detailHtml({ state }, report, failure, null, new Set());
  assert.match(html, /What to change/);
  assert.equal((html.match(/data-fix=/g) ?? []).length, offers(report).filter((g) => g.apply.edits && g.all.some((c) => c.mode === failure.mode)).length);
  assert.doesNotMatch(html, /aria-disabled/);
  // Of an earlier setup, or while a test runs, nothing can be applied.
  for (const more of [{ stale: true }, { busy: "Testing" }]) {
    assert.match(detailHtml({ state: { ...state, ...more } }, report, failure, null, new Set()), /data-fix="\d+"[^>]*aria-disabled="true"/);
  }
});

test("both counts of what was not assessed leave out what is listed as not checked", () => {
  const gap = (where) => ({ where, title: "t", reason: "r", needs: [] });
  const now = tested([], null, [gap("a"), gap("b")]);
  now.works.not_assessed = [gap("a")];
  const found = compare(tested([], null), now, "Test 1").rows.find((r) => r.label === "Not assessed");
  assert.deepEqual([found.was, found.now], ["0", String(unassessed(now).length)]);
});

test("the reserve of the test compared with is named after that test", () => {
  const report = reports.hinged_lid;
  const html = detailHtml({ state: {} }, report, report.ranking[0], { was: 0.76, label: "Test 1" }, new Set());
  assert.match(html, /Reserve in Test 1/);
  assert.doesNotMatch(html, /test before/);
});

test("the line of an applied change keeps its place while a test runs", () => {
  assert.match(appliedHtml("Motor torque 11 → 22", "Testing"), /class="since hidden"/);
  assert.match(appliedHtml("Motor torque 11 → 22", null), /class="since"/);
  assert.equal(appliedHtml("", null), "");
});

test("a comparison breaks between words only, and keeps a figure with its unit", () => {
  const css = readFileSync(join(root, "src/beachmark3d/web/static/results.css"), "utf8");
  assert.match(css, /\.compare td \{[^}]*overflow-wrap: break-word/);
  assert.match(css, /\.compare tr:not\(\.names\) td \{[^}]*white-space: nowrap/);
});

test("a machine that fails too soon is not said to work, and a long name is cut to what a row holds", () => {
  const row = (median, unlimited = false) => ({ name: "crank pin bush is past its pressure \u00d7 speed rating", reserve: { median, unlimited: { median: unlimited } } });
  assert.ok(holds({ ranking: [row(1.2), row(0, true)] }));
  assert.ok(!holds({ ranking: [row(1.2), row(0.85)] }));
  assert.equal(onRow(row(1)), "crank pin bush over its rating");
});

test("every place counts the same as not assessed, and the same suggested changes", () => {
  for (const [name, raw] of Object.entries(reports)) {
    const report = settle(raw);
    const count = raw.not_assessed.length; // what the written report lists
    assert.ok(count, name);
    const result = { report, places: {} };
    const design = { name, main: "main.asm.txt", bodies: [], joints: [], meshes: [], missing: [], gaps: [] };
    const state = { design, loadcase: {}, schema: { interfaces: {} }, asks: [], notes: [], problems: [], params: {}, hidden: new Set(),
      names: {}, typed: new Set(), tests: [{ n: 1, result }], result, stale: false };
    const told = foremost(report);
    assert.match([told.then, ...told.facts.map((f) => `${f.strong} ${f.text}`)].join(), new RegExp(`\\b${count} not assessed`), name);
    assert.match(gaugeHtml({ report }, 360), new RegExp(`<strong[^>]*>${count}</strong>[^/]*not assessed`), name);
    const said = messagesOf({ state }).filter((m) => m.kind === "unassessed").reduce((n, m) => n + m.many, 0);
    assert.equal(said, count, name);
    const lines = treeLines({ state });
    const line = (id) => lines.find((l) => l.id === `result ${id}`).cell ?? "";
    assert.match(line("unassessed"), new RegExp(`>${count}<`), name);
    const changes = offers(report).length;
    assert.match(line("changes"), changes ? new RegExp(`>${changes}<`) : /^/, name);
  }
});

test("a change that nobody has looked at for collisions is not offered like one that is clear", () => {
  const app = { state: { design: { bodies: [] }, busy: null, stale: false } };
  const of = (collides) => {
    const report = structuredClone(settle(reports.slider_crank));
    const change = { mode: report.ranking[0].mode, parameter: "crank_pin.length", change: "increase", from: 8, to: 19, unit: "mm", why: "spreads it", result: "",
      edits: [{ part: "crank", param: "pin_length", value: "19 mm" }], ...(collides && { collides }) };
    report.changes = [change];
    return [unlooked(change), changesHtml(app, report)];
  };
  const [waiting, before] = of(null);
  assert.equal(waiting, true);
  assert.match(before, />Apply unchecked</);
  assert.match(before, /Nobody has looked yet whether parts would run into each other/);
  const [, clear] = of([]);
  assert.match(clear, />Apply</);
  assert.doesNotMatch(clear, /Nobody has looked/);
  const [, hits] = of([["base", "rod"]]);
  assert.match(hits, />Apply anyway</);
  assert.match(hits, /Base and rod would run into each other/);
  assert.equal(unlooked({ edits: [{ path: ["drive", "speed"] }] }), false); // moves no part
  assert.equal(unlooked({ edits: null }), false);
});

test("a note names a setup table as the app does, not as the file writes it", () => {
  assert.equal(plain("which was assumed: give [gravity] if that is not down"), "which was assumed: set Gravity if that is not down");
  assert.equal(plain("Give [gravity] if -z is not down. Needs a [[load]]"), "Set Gravity if -z is not down. Needs a load");
});

test("a clash found in an earlier test stands until the change is looked at again", () => {
  const app = { state: { design: { bodies: [] }, busy: null, stale: false } };
  const report = structuredClone(settle(reports.slider_crank));
  report.changes = [{ mode: report.ranking[0].mode, parameter: "crank_pin.length", change: "increase", from: 8, to: 19, unit: "mm", why: "spreads it", result: "",
    edits: [{ part: "crank", param: "pin_length", value: "19 mm" }], earlier: [["base", "rod"]] }];
  const html = changesHtml(app, report);
  assert.match(html, /In an earlier test: Base and rod would run into each other/);
  assert.match(html, />Apply anyway</);
});

test("a lower reserve further down the list is explained beside the answer", () => {
  const row = (name, median) => ({ name, reserve: { median } });
  assert.match(otherReserve({ ranking: [row("Pin overheats", 0.85), row("Bush wears", 0.78)] }), /0\.85× .*0\.78×/);
  assert.equal(otherReserve({ ranking: [row("Pin overheats", 0.78), row("Bush wears", 0.85)] }), "");
});
