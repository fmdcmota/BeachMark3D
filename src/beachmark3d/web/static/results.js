// The right side after a test. The answer, its reserve and the scale stay on top; below them, one
// page at a time: the failures, whether it works, what was not assessed, what to change, two tests
// side by side, and what it all rests on.

import { reserveBar, RESERVE_MAX } from "./charts.js";
import { compare, readings, testName, unassessed } from "./compare.js";
import { jobsHtml } from "./duty.js";
import { beforeAfter, beforeAfterHtml, isMeasured, offerButton, openExperiment } from "./experiment.js";
import { morph } from "./dom.js";
import { gaugeHtml } from "./gauge.js";
import { failureIcon, icon } from "./icons.js";
import { missingAlert, testWords, withoutMissing } from "./notices.js";
import * as setup from "./setup.js";
import * as tests from "./tests.js";
import { targetHtml } from "./targets.js";
import * as tree from "./tree.js";
import { cap, duration, esc, fmt, nice, percent, prose, quantity, times } from "./text.js";
import { fieldName, isJointQuestion } from "./words.js";
import { riskLevel, stateClass } from "./theme.js";

const { joinPath, quotePath } = setup;

/** The pages: [name, words on the tab, shorter words for a narrow pane]. */
const PAGES = [
  ["failures", "Failures"], ["works", "Does it work?", "Works?"], ["unassessed", "Not assessed"],
  ["changes", "Changes"], ["compare", "Compare"], ["rests", "Inputs"],
];

/** A failure as it is called everywhere: "Crank pin overheats", "Rod cracks from fatigue". */
export const modeName = (row) => row.name;

/** Names as a person says them: the joint that holds a part to the ground is just "ground". */
// Notes are worded for the setup file too; in the app its tables are named as the app names them.
const inApp = (text) => text.replace(/\b([Gg])ive \[gravity\]/g, (_, g) => `${g === "G" ? "S" : "s"}et Gravity`).replace(/\[\[load\]\]/g, "load");
export const plain = (text) => nice(inApp(String(text)).replace(/[\w-]+\.ground\b/g, "ground"));

/**
 * One failure has one time. The answer and the saved report give the leading failure the median
 * of the samples in which it comes first, so its row takes that time too, for every panel; the
 * median over all samples is kept as `life.overall`.
 */
export function settle(report) {
  const after = report?.first_after;
  const [top] = report?.ranking ?? [];
  if (!top || !after || after.never?.median || after.median === null || "overall" in top.life) return report;
  const never = top.life.never;
  top.life = {
    ...top.life,
    median: after.median,
    never: { ...never, median: false },
    overall: never.median ? null : top.life.median,
  };
  return report;
}

/** The running time of one failure, for its row in the table. */
export function timeText(life, wantedHours) {
  if (life.high === 0 || life.median === 0) return "first cycle";
  if (life.never?.low) return "not at this load";
  if (life.never?.median || life.median > wantedHours) {
    const beyond = `beyond ${duration(wantedHours)}`;
    if (!life.early) return beyond;
    return `${beyond}, ${life.low === 0 ? "first cycle" : duration(life.low)} at worst`;
  }
  if (life.median === null) return "not known";
  return `about ${duration(life.median)}`;
}

/** When the first failure comes, from the samples in which it does come first. */
export function firstTime(after, nominal) {
  if (after?.median === 0) return "on the first cycle";
  if (!after || after.never?.median || after.median === null) return "";
  return `${nominal ? "" : "typically "}after about ${duration(after.median)}`;
}

/** What a reserve means, in words. Some are not a factor on the load. */
function margin(row) {
  const { reserve, mode } = row;
  if (reserve.unlimited?.median) return "has no limit from load";
  const many =
    reserve.median > RESERVE_MAX ? `more than ${RESERVE_MAX}` : `about ${reserve.median.toFixed(1)}`;
  if (mode.endsWith(".drives_back")) return `has ${many} times the friction it needs to hold`;
  if (mode.endsWith(".hub_split") || mode.endsWith(".shaft_yield")) {
    return `has a strength ${many} times the stress from pressing it on`;
  }
  return `could take ${many} times the load`;
}

function missingLine(count) {
  if (!count) return "";
  if (count === 1) return "1 thing could not be assessed. It could fail earlier.";
  return `${count} things could not be assessed. ${count === 2 ? "Either" : "Any of them"} could fail earlier.`;
}

const lower = (text) => (/^.[A-Z0-9]/.test(text) ? text : text.charAt(0).toLowerCase() + text.slice(1));
const brief = (row) => nice(modeName(row)).replace(/ past its limit$/, "");

/** As short as a row has room for. The whole name is its tip. */
export const onRow = (row) => brief(row).replace(/ is past its pressure × speed rating$/, " over its rating");

/** Two failures in one breath: the place is not repeated when they share it. */
function either(a, b) {
  const place = `${cap(nice(a.where))} `;
  const first = brief(a);
  const second = brief(b);
  const shared = a.where === b.where && first.startsWith(place) && second.startsWith(place);
  return `${first} or ${shared ? second.slice(place.length) : lower(second)}`;
}

const DOWN = "Which way is down was not given, and it changes this answer.";

/**
 * What fails first, in plain words. Follows the branches of the ranking, and claims no more.
 * `title` is the one sentence, and `hot` the part of it that names what fails. On screen it is
 * said in two lines, `lead` and `then`, over a few `facts`.
 */
export function foremost(report) {
  const [top, second] = report.ranking;
  const left = unassessed(report).length;
  const out = {
    missing: missingLine(left),
    disclaimer: report.disclaimer,
    hot: "",
    detail: "",
    share: "",
    then: "",
    facts: [],
    down: report.gravity?.changes_answer ? DOWN : "",
  };
  const open_ = left ? { strong: String(left), text: "not assessed", goto: "unassessed" } : null;
  if (open_) out.facts.push(open_);
  if (!top) {
    const title = "Nothing could be assessed";
    const then = left ? `${left} not assessed` : "";
    return { ...out, tone: "unknown", title, lead: title, then, facts: [] };
  }
  const wanted = report.life_wanted.value;
  const survive = report.survive_share;
  const nominal = report.confidence === "nominal values only";
  const life = duration(wanted);
  const some = survive > 0.5 ? "nothing" : "something";
  out.share = nominal
    ? `With typical values, ${some} fails within ${life}.`
    : `Something fails within ${life} in ${percent(1 - survive)} of samples.`;
  const failShare = nominal
    ? { text: `${cap(some)} fails within ${life}` }
    : { strong: percent(1 - survive), text: `fail within ${life}` };
  out.facts.unshift(failShare, ...(nominal ? [{ text: "Typical values only, no spread" }] : []));
  const failing = survive <= 0.5;
  const open = !nominal && Math.max(survive, 1 - survive) < 0.65;
  if (!failing && !open) {
    const calm = left ? "neutral" : "ok";
    // The second line says what the first leaves out: who still fails, and what was not looked at.
    const still = !nominal && 1 - survive >= 0.1 ? `${percent(1 - survive)} still fail` : "";
    const not = left ? `${left} not assessed` : "";
    const then = [still, not].filter(Boolean).join(", ") || (nominal ? "typical values only" : "");
    const title = `No failure likely within ${life}`;
    return {
      ...out,
      tone: riskLevel(top.reserve.median) === "ok" ? calm : "warn",
      title,
      lead: title,
      then: then || `${percent(1 - survive)} fail`,
      detail: `Nearest its limit: ${lower(modeName(top))}, which ${margin(top)}.`,
      facts: still || !not || nominal ? [] : [failShare],
    };
  }
  const close = second !== undefined && report.close;
  const first = close ? either(top, second) : brief(top);
  const hot = open ? lower(first) : first;
  const time = close ? "" : firstTime(report.first_after, nominal);
  const then = time ? `, ${time}` : "";
  let title = `${hot} first${then}`;
  let lines = { lead: `${hot} first`, then: time || (close ? "too close to call" : "") };
  if (open) {
    const most = failing ? "most often first" : "nearest its limit";
    title = `No clear answer. ${cap(most)}: ${hot}${failing ? then : ""}`;
    lines = { lead: "No clear answer", then: `${most}: ${hot}` };
    if (failing && time) out.facts.unshift({ text: cap(time) });
  }
  if (second && !close) out.facts.push({ strong: "Next", text: brief(second) });
  return { ...out, ...lines, tone: open ? "warn" : "bad", title, hot };
}

/** Why, as the second line says it. Where in the motion it happens is told by the list. */
const clause = (check) =>
  cap(plain(prose(check.say)).replace(/ at -?[\d.]+(?: mm|°)(?=,)/g, ""));

/**
 * The change to make first. Where that one is only advice, `or` is the first that can be applied,
 * so the panel and the written report always name the same change first.
 */
function firstChange(report) {
  const { works } = report;
  const none = { change: "", or: "", fix: null };
  if (works.state === "unknown") return none;
  const mine = (report.changes ?? []).filter((c) => c.mode === works.lead);
  const apply = mine.find((c) => c.edits && !(c.collides ?? c.earlier)?.length);
  if (!apply) return { ...none, change: prose(works.change) };
  const text = lower(changeText(report, apply));
  const fix = report.changes.indexOf(apply);
  if (apply === mine[0]) return { ...none, change: `Change first: ${text}.`, fix };
  return { change: prose(works.change), or: `Or ${text}.`, fix };
}

/** Why the lowest reserve of the list may not be the one beside the answer. */
export function otherReserve({ ranking }) {
  const [top] = ranking;
  if (!top || !(median(top) < 1)) return "";
  const low = ranking.reduce((a, b) => (median(b) < median(a) ? b : a));
  const [shown, least] = [median(top), median(low)].map((r) => r.toFixed(2));
  if (shown === least) return "";
  return `${shown}× is the middle reserve of what fails first in most samples; ` +
    `${lower(nice(low.name))} has a lower one, ${least}×, but mostly comes later.`;
}

/**
 * The top of the panel. It leads with what fails first where the machine works, else with whether
 * it works: `title`, under it `reason` and `change` (`fix` is the change that can be applied, `ask`
 * the field to fill in), and in `then` what fails first.
 */
export function headline(report) {
  const found = foremost(report);
  const { works } = report;
  const ranked = report.ranking.length > 0;
  const lead = works.checks.find((c) => c.id === works.lead);
  const out = {
    state: works.state, tone: found.tone, title: found.lead, reason: "", change: "", or: "", fix: null, ask: null,
    then: ranked ? found.title : "", disclaimer: [otherReserve(report), found.disclaimer].filter(Boolean).join(" "), down: found.down,
    unseen: [
      works.takes?.length ? `Only if the motor ${works.takes.join(" and ")}, which was not checked.` : "",
      works.unseen ? `Only if no parts run into each other, which ${works.unseen}.` : "",
    ].filter(Boolean).join(" "),
  };
  if (works.state === "yes") {
    if (!ranked) return { ...out, tone: "neutral", title: "Works, by this estimate", reason: report.ranking_note };
    // Who still fails and what was not looked at stand beside the figure already.
    const reason = found.detail ? `Nearest its limit: ${lower(nice(report.ranking[0].name))}` : found.then;
    return { ...out, reason, then: "" };
  }
  if (works.state === "unknown") {
    const gap = works.not_assessed.find((g) => !g.minor);
    const ask = gap ? askPath(gap.needs[0] ?? "") : null;
    const why = gap ? cap(plain(prose(gap.reason)).split(/; |(?<=[a-z0-9])\. /)[0]) : "Nothing that could stop it was checked";
    return { ...out, tone: "unknown", title: "Can't say whether it works", reason: why, ask };
  }
  const not = /^It (may not|probably won't|won't) (move|work)/.exec(works.verdict);
  const brief = works.verdict.includes("but not for long") ? "Works, but not for long" : "Only just works";
  const title = !not ? brief : cap(`${not[1]} ${not[2]}`);
  const assumed = works.verdict.includes("if friction at rest is as assumed") ? ", if friction at rest is as assumed" : "";
  return {
    ...out, ...firstChange(report), tone: works.state === "no" ? "bad" : "warn",
    // What leaves the answer incomplete stays in the first line of one that says it does not work.
    title: title + (/, with (a part missing|clashes not checked)/.exec(works.verdict)?.[0] ?? ""),
    reason: lead ? clause(lead) + assumed : "",
    then: works.state === "no" && !works.once ? "" : out.then,
  };
}

const median = (row) => (row.reserve.unlimited?.median ? Infinity : row.reserve.median);

/** Whether no failure is typically past its limit within the life that was asked for. A machine
 *  that moves and starts as it should, but wears out or overheats too soon, is not said to work. */
export const holds = (report) => !report.ranking.some((row) => median(row) < 1);

/** What differs between two reports: the first failure, and reserves that moved over 5%. */
export function changedSince(before, now) {
  const old = new Map(before.ranking.map((r) => [r.mode, r]));
  const moved = new Map();
  for (const row of now.ranking) {
    const was = old.get(row.mode);
    if (!was) continue;
    const a = median(was);
    const b = median(row);
    if (a !== b && !(Math.abs(b - a) <= 0.05 * Math.abs(a))) moved.set(row.mode, { was: a, now: b });
  }
  const first = { was: before.ranking[0] ?? null, now: now.ranking[0] ?? null };
  first.changed = first.was?.mode !== first.now?.mode;
  const present = new Set(now.ranking.map((r) => r.mode));
  const shares = new Map(before.ranking.map((r) => [r.mode, r.fail_share]));
  return { first, moved, shares, gone: before.ranking.filter((r) => !present.has(r.mode)) };
}

/** The load case field a "give" text points at, or null when it names none. */
export function askPath(need) {
  const found =
    /^\[?([a-z][\w-]*(?:\.[\w-]+)+)\]?(?=$|\s)/i.exec(need) ??
    // A name from a design may hold spaces and quotes.
    /^((?:[^.[\]]+\.)+[a-z_]\w*)$/i.exec(need);
  return found ? found[1] : null;
}

/**
 * The setup field that holds an input or a needed value, or null when the setup has none,
 * as for the properties of a material.
 */
export function fieldPath(key, loadcase = {}, design = {}) {
  if (key.startsWith("load.")) {
    const loads = loadcase.load ?? [];
    const i = loads.findIndex((l) => `load.${l.name}` === key);
    return i < 0 ? null : `load.${i}.${"moment" in loads[i] ? "moment" : "force"}`;
  }
  if (key === "drive.effort") {
    const joint = design.joints?.find((j) => j.name === loadcase.drive?.joint);
    return `drive.motor_${joint?.kind === "prismatic" ? "force" : "torque"}`;
  }
  if (/^(joint|gear|part|contact|drive|duty|proposal)\./.test(key)) return quotePath(key);
  const dot = key.lastIndexOf(".");
  const [where, name] = [key.slice(0, dot), key.slice(dot + 1)];
  if (dot < 0 || name === "mass") return null;
  const table =
    (loadcase.gear?.[where] && "gear") ||
    ((loadcase.joint?.[where] || design.joints?.some((j) => j.name === where)) && "joint") ||
    ((loadcase.part?.[where] || design.bodies?.some((b) => b.name === where)) && "part");
  return table ? joinPath([table, where, name]) : null;
}

/** An input or a size by the name that the setup gives it: "PLA on PLA, wear rate". */
export const inputName = (report, key) => report.names?.[key] ?? cap(nice(key).replaceAll(".", ", "));

const link = (attr, value, text) =>
  `<button type="button" class="link" data-${attr}="${esc(value)}" data-key="${esc(`${attr}-${value}`)}">` +
  `${esc(text)}</button>`;

/** Text with its web addresses as links that are named after the source. */
function sourced(text) {
  return String(text)
    .split(/(https?:\/\/[^\s,;)]+[^\s,;).])/)
    .map((piece, i) => {
      if (!(i % 2)) return esc(prose(piece.replace(/\bdegC\b/g, "°C")));
      const paper = /PMC\d+/.exec(piece);
      const name = paper ? `PubMed Central ${paper[0]}` : piece.split("/")[2].replace(/^www\./, "");
      return `<a class="link" href="${esc(piece)}" target="_blank" rel="noreferrer">${esc(name)}</a>`;
    })
    .join("");
}

const fold = (key, open, summary, body) =>
  `<details class="more" data-key="${esc(key)}" data-details="${esc(key)}"${open.has(key) ? " open" : ""}>` +
  `<summary data-key="sum">${icon("chevron", 12)}${esc(summary)}</summary>${body}</details>`;

const group = (key, open, mark, title, body) =>
  `<details class="group" data-key="${key}" data-details="${key}"${open.has(key) ? " open" : ""}>` +
  `<summary data-key="sum">${icon(mark)}${esc(title)}</summary><div class="inner">${body}</div></details>`;

/** What a tab shows. The tab is its name, so it carries no heading of its own. */
const page = (key, body, note = "") =>
  `<section class="part ${key}" data-key="${key}">${note ? `<p class="quiet small note">${esc(note)}</p>` : ""}${body}</section>`;

const section = (key, title, body, note = "") =>
  `<section class="part" data-key="${key}" aria-label="${esc(title)}">` +
  `<h3 tabindex="-1">${esc(title)}</h3>${note ? `<p class="quiet small note">${esc(note)}</p>` : ""}` +
  `${body}</section>`;

/** A number and its unit stay on one line. */
const tied = (text) => esc(text).replace(/(\d) (h|min|s|N·m|N|mm)(?![\w·])/g, "$1&nbsp;$2");

/** The second line of the answer. While a test runs it says so in the same place. */
function second(line, testing, cls) {
  const said = line ? `<p class="${cls}">${line}</p>` : "";
  if (!testing) return said;
  return `<div class="second">${said.replace(`class="${cls}"`, `class="${cls} hidden"`)}<p class="${cls}">${esc(testing)}</p></div>`;
}

/** `gauge` is what gaugeHtml takes, and its width. */
function answerHtml(app, report, testing, gauge) {
  const h = headline(report);
  const tone = { bad: "fails", warn: "near" }[h.tone];
  const top = report.ranking[0];
  const mark = h.state === "yes"
    ? (tone && top ? failureIcon(top.mode) : "")
    : h.state === "unknown" ? "question" : failureIcon(report.works.lead);
  const { checks, not_assessed: gaps } = report.works;
  const close = checks.filter((c) => c.state === "close").length;
  const said = h.state === "yes" && top
    ? `${holds(report) ? "Works" : "It runs at first"}, by this estimate${close ? `, ${link("goto", "works", `${close} check${close > 1 ? "s" : ""} close`)}` : ""}` +
      `${gaps.length ? `, <span class="nowrap">${link("goto", "unchecked", `${gaps.length} not checked`)}.</span>` : "."} `
    : "";
  const fix = h.fix === null ? null : report.changes[h.fix];
  const change = h.change
    ? (h.or ? `<p class="advice">${tied(h.change)}</p>` : "") +
      `<div class="change" data-key="change"><p>${tied(h.or || h.change)}</p>` +
      (fix ? applyHtml(app, fix, h.fix, changeText(report, fix), "apply") : "") +
      `</div>${fix ? against(fix) : ""}`
    : "";
  const reason = h.ask ? `${tied(h.reason)}. ${link("ask", h.ask, isJointQuestion(h.ask) ? "Decide" : "Give it")}` : tied(h.reason);
  const later = h.state === "no" && report.works.once;
  const under = h.then && h.state !== "yes"
    ? `<div class="under${later ? " later" : ""}" data-key="under"><h3>${later ? "Once it moves, what fails first" : "What fails first"}</h3>` +
      `<p>${tied(h.then)}</p></div>`
    : "";
  return (
    `<section class="answer" data-key="answer" aria-label="Answer" tabindex="-1">` +
    `<div class="verdict">${mark ? `<span class="${tone ?? "quiet"}">${icon(mark, 22)}</span>` : ""}` +
    `<div><h2>${tied(h.title)}</h2>${second(reason, testing, "reason")}${change}</div></div>` +
    (h.unseen ? `<p class="down" data-key="unseen">${icon("warning")}<span>${esc(h.unseen)}</span></p>` : "") +
    (h.down ? `<p class="down">${icon("warning")}<span>${esc(h.down)} ${link("ask", "gravity.direction", "Set which way is down")}</span></p>` : "") +
    under +
    targetHtml(report) +
    `<div class="gauge${app.state.stale || app.state.busy ? " stale" : ""}" data-key="gauge">` +
    `${gaugeHtml({ ...gauge.input, bare: h.state === "no" }, gauge.width)}</div>` +
    `<p class="fine quiet small" data-key="disclaimer">${said}` +
    `${esc(said ? h.disclaimer.replace(/^Estimate for/, "For") : h.disclaimer)}</p></section>`
  );
}

/** A test inside a sentence: a name that a person gave stands in quotation marks. */
const told = (test) => (test.name ? `“${test.name}”` : testName(test));

const reserveWord = (value) => (Number.isFinite(value) ? times(value) : "no limit");

const RETEST = "Run the test again first";

/** The change that was applied, with the way back. While a test runs it keeps its place. */
export const appliedHtml = (applied, busy) =>
  applied
    ? `<div class="since${busy ? " hidden" : ""}" data-key="since"><p>${esc(applied)}. <button type="button" class="link" data-undo data-key="undo">Undo</button></p></div>`
    : "";

/** The two tests side by side. The later one is the one shown, or `chosen`; the other is the one
 *  asked for, else the last of the rest. Null where there is only one. */
function paired({ tests, against, result }, chosen) {
  const shown = tests.find((t) => t.result === result);
  const now = tests.find((t) => t.n === chosen) ?? shown;
  if (!now) return null;
  const others = tests.filter((t) => t !== now);
  const was = others.find((t) => t.n === against) ?? others.at(-1);
  return was ? { was, now, shown } : null;
}

function compareHtml(app, pair, open) {
  if (!pair) {
    return page("compare", `<p class="none">There is one test so far. Change something and test again, and the two stand here side by side.</p>`);
  }
  const { was, now, shown } = pair;
  const label = testName(was);
  const report = reportOf(now.result);
  const changed = app.changesBetween?.(was, now) ?? now.changed ?? [];
  const found = compare(reportOf(was.result), report, label, readings(was, now, changed));
  const option = (t, picked) =>
    `<option value="${t.n}"${t === picked ? " selected" : ""}>` +
    `${esc(`${testName(t)}, ${tests.changeWords(t.changed) || "as opened"}`)}</option>`;
  const pick = (id, words, picked, other) =>
    `<div><label for="${id}">${words}</label><select class="select" id="${id}" data-key="${id}">` +
    `${app.state.tests.filter((t) => t !== other).map((t) => option(t, picked)).join("")}</select>` +
    (picked === shown ? `<span class="quiet small">Shown now</span>`
      : `<button type="button" class="link small" data-back="${picked.n}" data-key="back${id}"${app.state.busy ? ' aria-disabled="true"' : ""}>Go back to it</button>`) +
    `</div>`;
  const what = !changed.length
    ? `<p class="quiet">Nothing was changed.</p>`
    : `<h4>What was changed</h4><ul class="bare changed">${changed.slice(0, 4).map((t) => `<li>${tied(tests.changeWords([t]))}</li>`).join("")}</ul>` +
      (changed.length > 4 ? fold("changed", open, `and ${changed.length - 4} more`, list(changed.slice(4).map((t) => tests.changeWords([t])))) : "");
  const cell = (text, cls = "") => `<td class="${cls}">${tied(text)}</td>`;
  const row = (r) =>
    `<tr data-key="${esc(r.label)}"${r.names ? ' class="names"' : ""}><th scope="row">${tied(r.label)}</th>` +
    (r.wide
      ? `<td colspan="2">${esc(r.was)}<span class="quiet">, the same</span></td>`
      : cell(r.was) + cell(r.now)) +
    `${cell(r.word, r.word.startsWith("not ") ? "other" : r.tone)}</tr>`;
  const known = new Set(shown ? reportOf(shown.result).ranking.map((r) => r.mode) : []);
  const moved = found.moved.map((m) =>
    `<li data-key="${esc(m.name)}">${known.has(m.mode) ? link("mode", m.mode, m.name) : esc(m.name)}` +
    `<span class="quiet small num">${tied(m.text)}</span></li>`);
  const yours = app.state.busy || app.state.stale ? "" : beforeAfterHtml(beforeAfter(app.state.tests, now.result));
  return yours + page("compare",
    `<div class="pair">${pick("against", "Compare", was, now)}${pick("against-now", "with", now, was)}</div>` +
    what +
    `<table class="num"><thead><tr><td></td><th scope="col">${esc(label)}</th>` +
    `<th scope="col">${esc(testName(now))}</th><td></td></tr></thead>` +
    `<tbody>${found.rows.map(row).join("")}</tbody></table>` +
    (found.note ? `<p class="quiet small">${esc(found.note)}.</p>` : "") +
    (moved.length ? `<h4>Moved most</h4><ul class="moved">${moved.join("")}</ul>` : ""));
}

/** An input's value with its unit, its spread, and whether it was assumed. */
function valueHtml(input) {
  const ranged = input.low !== null || input.high !== null;
  const range = ranged
    ? ` <span class="quiet">(${esc(quantity(input.low ?? input.value))} to ` +
      `${esc(quantity(input.high ?? input.value))})</span>`
    : "";
  const guess = input.assumed ? ' <span class="quiet">assumed</span>' : "";
  return `${esc(quantity(input.value, input.unit))}${range}${guess}`;
}

function nameHtml(app, report, key) {
  const path = fieldPath(key, app.state.loadcase, app.state.design);
  return path ? link("ask", path, inputName(report, key)) : esc(inputName(report, key));
}

const pairs = (rows) =>
  `<dl class="pairs">${rows.map(([a, b]) => `<dt>${a}</dt><dd class="num">${b}</dd>`).join("")}</dl>`;

const list = (items) => `<ul class="bare">${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;

/** The figure that is reached and the one it must stay under, and what to call the two. */
const DECIDING = [
  ["temperature reached", "highest service temperature", "Temperature reached"],
  ["peak demand", "available", "Needed from the motor"],
  ["peak stress", "yield strength", "Peak stress, against yield"],
  ["bending stress", "strength", "Bending stress, against strength"],
  ["peak contact pressure", "strength", "Contact pressure, against strength"],
  ["peak contact pressure", "strength used", "Contact pressure, against strength"],
  ["peak compression", "critical load", "Compression, against buckling load"],
  ["edge pressure", "allowed pressure", "Edge pressure, against allowed"],
  ["load per screw", "strip load", "Load per screw, against stripping"],
];

/** The two figures that decide a failure, or null. Wear is told as the depth after the wanted life. */
export function deciding(figures, row, hours) {
  for (const [reached, limit, label] of DECIDING) {
    if (figures[reached] && figures[limit]) {
      return { label, value: figures[reached].value, limit: figures[limit], used: [reached, limit] };
    }
  }
  const allowed = figures["wear limit"] ? "wear limit" : "wear allowed";
  const { median: reserve, unlimited } = row.reserve;
  if (!figures[allowed] || !(reserve > 0) || unlimited.median) return null;
  return {
    label: `Depth worn in ${duration(hours)}`,
    value: figures[allowed].value / reserve,
    limit: figures[allowed],
    used: [allowed],
  };
}

function barHtml(pair, row) {
  const top = Math.max(pair.value, pair.limit.value) * 1.08 || 1;
  const at = (v) => `${Math.max(0, (100 * v) / top).toFixed(1)}%`;
  const state = stateClass(row.reserve.median);
  return (
    `<div class="against" data-key="against"><p><span>${esc(pair.label)}</span> ` +
    `<span class="num"><strong class="${state}">${esc(quantity(pair.value, pair.limit.unit))}</strong>` +
    ` of ${esc(quantity(pair.limit.value, pair.limit.unit))}</span></p>` +
    `<div class="meter ${riskLevel(row.reserve.median)}" aria-hidden="true">` +
    `<span style="width:${at(pair.value)}"></span><i style="left:${at(pair.limit.value)}"></i></div></div>`
  );
}

/** What a reserve means, as one sentence. */
function sentence(row, hours) {
  const { reserve, mode } = row;
  if (reserve.unlimited?.median) return "No load makes it fail.";
  if (/\.(drives_back|hub_split|shaft_yield)$/.test(mode)) return `It ${margin(row)}.`;
  const many = reserve.median > RESERVE_MAX ? `more than ${RESERVE_MAX}` : Number(reserve.median.toPrecision(2));
  return reserve.median < 1
    ? `It lasts ${duration(hours)} only if the loads are ${many} times as large.`
    : `The loads could be ${many} times as large before it fails within ${duration(hours)}.`;
}

/** When it fails. For the leading failure the median over all samples stands beside it. */
function timeRows(row, wanted) {
  const { life } = row;
  const time = tied(timeText(life, wanted));
  if (!("overall" in life)) return [["Time to fail", time]];
  const all = life.overall;
  const rows = [["Time when it comes first", time]];
  if (all > 0 && all <= wanted && duration(all) !== duration(life.median)) {
    rows.push(["Half of all samples fail by", tied(duration(all))]);
  }
  return rows;
}

/** Inputs in columns, so that figures stand under figures. A hollow dot marks an assumed one. */
function inputRows(app, report, used) {
  const range = (i) =>
    i.low === null && i.high === null ? "" : `${quantity(i.low ?? i.value)} to ${quantity(i.high ?? i.value)}`;
  const dot = '<i class="assumed" role="img" aria-label="Assumed:"></i>';
  return (
    `<ul class="inputs">${used
      .map((i) =>
        `<li data-key="${esc(i.key)}"><span>${i.assumed ? dot : ""}${nameHtml(app, report, i.key)}</span>` +
        `<span class="num">${tied(quantity(i.value, i.unit))}</span>` +
        `<span class="quiet small num">${esc(range(i))}</span>${offerButton(i)}</li>`)
      .join("")}</ul>` +
    (used.some((i) => i.assumed) ? `<p class="quiet small"><i class="assumed"></i>assumed, as nothing was given</p>` : "")
  );
}

/** `was` is the reserve in the test compared with, {was, label}, or nothing. */
export function detailHtml(app, report, row, was, open) {
  const mode = report.modes.find((m) => m.mode === row.mode);
  const inputs = new Map(report.inputs.map((i) => [i.key, i]));
  const used = (mode?.inputs ?? [])
    .map((key) => inputs.get(key))
    .filter(Boolean)
    .sort((a, b) => b.shift - a.shift || b.assumed - a.assumed);
  const bound = (k) => (row.reserve.unlimited[k] ? "no limit" : times(row.reserve[k]));
  const wanted = report.life_wanted.value;
  const adds = row.part !== row.where && row.mode !== "drive.stall";
  const figures = mode?.figures ?? {};
  const pair = deciding(figures, row, wanted);
  const rows = [
    ...timeRows(row, wanted),
    [`Fails within ${tied(duration(wanted))}`, `${percent(row.fail_share)} of samples`],
    ["Reserve, 5 to 95% range", `${esc(bound("low"))} to ${esc(bound("high"))}`],
    ...(was ? [[`Reserve in ${esc(was.label)}`, esc(reserveWord(was.was))]] : []),
    ...(adds ? [["Gives way", esc(`${cap(nice(row.part))} at ${nice(row.where)}`)]] : []),
    ...Object.entries(figures)
      .filter(([name]) => !pair?.used.includes(name))
      .map(([name, v]) => [esc(cap(name)), esc(quantity(v.value, v.unit))]),
  ];
  const changes = offers(report).filter((g) => g.all.some((c) => c.mode === row.mode));
  return (
    `<p class="how">${tied(sentence(row, wanted))}</p>` +
    (pair ? barHtml(pair, row) : "") +
    pairs(rows) +
    (changes.length
      ? `<h4>What to change</h4><ul class="entries">${changes.map((g) => offerHtml(app, report, g, row.mode)).join("")}</ul>`
      : "") +
    (used.length ? `<h4>What it rests on</h4>${inputRows(app, report, used)}` : "") +
    (report.working?.[row.mode]
      ? `<p><button type="button" class="btn" data-working="${esc(row.mode)}">Show the working</button></p>` : "") +
    (mode ? fold("method", open, "How it is calculated", `<p>${esc(cap(prose(mode.method)))}</p>`) : "") +
    (mode?.limits.length
      ? fold("mode-limits", open, "Limits of this check", list(mode.limits.map(prose)))
      : "")
  );
}

/** How often it comes first and how often it fails, of all samples. */
export const rowFacts = (row) => [percent(row.lead_share), percent(row.fail_share)];

const leads = (report) => (report.survive_share <= 0.5 ? "first" : "nearest");

/** The kinds of failure, in the order they are offered: [kind, icon, word]. */
const KINDS = [
  ["function", "stall", "Motion"], ["clash", "crush", "Clashes"], ["heat", "overheat", "Heat"],
  ["wear", "wear", "Wear"], ["fatigue", "crack", "Cracks"], ["overload", "bend", "Overload"],
];

/**
 * The rows with those alike put together, each group led by its first: the same failure at numbered
 * copies of one thing, such as three planet pins, with reserves within half as much again.
 */
export function alikeGroups(rows) {
  const groups = [];
  const unnumbered = (name) => String(name).replace(/\d+/g, "#");
  for (const row of rows) {
    const key = [row.mode.split(".").pop(), unnumbered(row.where), unnumbered(row.part)].join("\n");
    const r = median(row);
    const group = groups.find((g) => {
      const first = median(g.rows[0]);
      return g.key === key && (first === r || Math.max(first, r) <= 1.5 * Math.min(first, r));
    });
    if (group) group.rows.push(row);
    else groups.push({ key, rows: [row] });
  }
  return groups.map((g) => g.rows);
}

/** `alike` are the other rows of its group, and `within` says that it is one of them. */
function rowHtml(app, report, row, diff, view, { alike = [], unfolded = false, within = false } = {}) {
  const before = diff?.shares.get(row.mode);
  const other = before !== undefined && Math.abs(before - row.fail_share) >= 0.02;
  const reserve = row.reserve.unlimited.median ? null : row.reserve.median;
  const was = diff?.moved.get(row.mode);
  const chosen = app.state.selected;
  const shown = chosen?.kind === "mode" && chosen.name === row.mode;
  const name = onRow(row);
  const [first, fails] = rowFacts(row);
  const life = duration(report.life_wanted.value);
  const tip = `${leads(report) === "first" ? "Fails first" : "Nearest its limit"} in ${first} of samples, fails within ${life} in ${fails}` +
    `${other ? `, ${percent(before)} in ${diff.label}` : ""}`;
  return (
    `<li class="mode${within ? " within" : ""}${alike.length ? " leads" : ""}" data-key="${esc(row.mode)}" data-mode="${esc(row.mode)}"` +
    `${alike.length && !unfolded ? ` data-alike="${esc(alike.map((r) => r.mode).join(" "))}"` : ""}>` +
    `<button type="button" class="line" aria-expanded="${shown}" data-key="line">` +
    `<span class="rank num">${row.rank}</span>` +
    `<span class="sign">${icon(failureIcon(row.mode))}</span>` +
    `<span class="name"><span class="clip" title="${esc(brief(row))}">${esc(name)}</span>${
      alike.length ? `<span class="more-of num"><span class="sr">and </span>+${alike.length}<span class="sr"> alike</span></span>` : ""}</span>` +
    `<span class="lead num" title="${esc(tip)}"><span class="sr">${leads(report)} in </span>${esc(first)}</span>` +
    `<span class="often num${other ? " shifted" : ""}" title="${esc(tip)}"><span class="sr">fails in </span>${esc(fails)}</span>` +
    reserveBar(row.reserve, riskLevel(reserve), was?.was) +
    `<span class="reserve num ${stateClass(reserve)}">${esc(reserveWord(reserve ?? Infinity))}</span></button>` +
    (alike.length
      ? `<button type="button" class="twist" tabindex="-1" data-twist="${esc(row.mode)}" data-key="twist" aria-expanded="${unfolded}" ` +
        `aria-label="${esc(`${alike.length} more alike`)}" data-tip="${esc(`${unfolded ? "Fold" : "Show"} the ${alike.length} alike`)}">${icon("chevron", 12)}</button>`
      : "") +
    (shown ? `<div class="detail" data-key="detail">${detailHtml(app, report, row, was && { ...was, label: diff.label }, view.open)}</div>` : "") +
    `</li>`
  );
}

const MARKS = {
  fails: ["close", "fails", "Fails"],
  close: ["warning", "near", "Only just"],
  passes: ["check", "quiet", "Passes"],
};

/** The links for what a gap asks to be given. `name` words the link for a field. */
function needs(app, report, list) {
  return list.map((need) => {
    const path = askPath(need);
    if (!path) return esc(cap(need));
    const joint = /^joint\.([^.]+)$/.exec(path);
    const text = joint ? `Type and sizes of the ${nice(joint[1])} joint`
      : fieldName(path, app?.state.design, app?.state.schema, app?.state.loadcase);
    return link("ask", fieldPath(path, app?.state.loadcase, app?.state.design) ?? path, report.names?.[need] ?? text);
  });
}

/** Whether it works, on the rows of the failures: what fails or is close, then the rest folded. */
export function checksHtml(report, selected, open = new Set(), app = null, said = "") {
  const { checks, not_assessed: gaps } = report.works;
  const line = (mark, tone, said, name, reserve, why) =>
    `<span class="sign ${tone}" role="img" aria-label="${said}" title="${said}">${icon(mark)}</span>` +
    `<span class="name">${esc(name)}</span><span class="reserve num ${tone}">${reserve}</span>` +
    (why ? `<span class="why quiet small">${why}</span>` : "");
  const words = (text) => tied(cap(plain(prose(text))));
  const row = (c) => {
    const [mark, tone, said] = MARKS[c.state];
    const shown = selected?.kind === "mode" && selected.name === c.id;
    // Parts that hit have nothing to spare or to lack; where they do is told when picked.
    // Nor is there a figure where nothing limits it.
    const none = c.id.endsWith(".clash") || c.reserve.unlimited.median;
    const reserve = none ? "" : esc(reserveWord(c.reserve.median));
    return (
      `<li data-key="${esc(c.id)}"><button type="button" class="aspect${shown ? " selected" : ""}" ` +
      `aria-pressed="${shown}" data-check="${esc(c.id)}" data-key="line">` +
      `${line(mark, tone, said, plain(c.title), reserve, shown && c.said ? words(c.said) : words(c.say) === said ? "" : words(c.say))}</button></li>`
    );
  };
  const gap = (n) => {
    const give = n.needs?.length ? needs(app, report, n.needs) : [];
    // What to give is named by the link.
    const why = give.length ? n.reason.replace(/(\. |; )[Gg]ive .*$/s, "") : n.reason;
    return (
      `<li data-key="${esc(`gap ${n.title}`)}"><div class="aspect">` +
      line("question", "quiet", "Not checked", cap(plain(n.title)), "",
        `${words(why)}${!give.length ? "" : isJointQuestion(n.needs[0]) ? `. ${give.join(" ")}` : `. Give ${give.join(", ")}`}`) +
      `</div></li>`
    );
  };
  const rows = (items) => `<ul class="aspects">${items.join("")}</ul>`;
  const folded = (key, items, summary) =>
    items.length ? fold(key, open, summary, rows(items)).replace('class="more"', 'class="more rest"') : "";
  const poor = checks.filter((c) => c.state !== "passes");
  const good = checks.filter((c) => c.state === "passes");
  const body =
    (poor.length ? rows(poor.map(row)) : "") +
    folded("passed", good.map(row), `${good.length} check${good.length > 1 ? "s" : ""} passed`) +
    folded("unchecked", gaps.map(gap), `${gaps.length} not checked`);
  return body ? page("works", `<div>${body}</div>`) : "";
}

/** How far into the cycle the drive is where a check says, 0 to 1. Null where it cannot tell. */
export function moment(motion, at) {
  if (!at || at.joint !== motion?.drive.joint) return null;
  const off = (value) => {
    const gap = Math.abs(value - at.value);
    return at.unit === "deg" ? Math.min(gap % 360, 360 - (gap % 360)) : gap;
  };
  const gaps = motion.drive.value.map(off);
  return motion.times[gaps.indexOf(Math.min(...gaps))] / motion.period;
}

/** Is this failure at the part, joint or gear pair that is chosen? A joint counts for both sides. */
export function isAbout(row, ref, design, places = {}) {
  const place = places[row.mode];
  if (ref.kind !== "body") return row.where === ref.name || place?.name === ref.name;
  const joint = design?.joints?.find((j) => j.name === (place?.name ?? row.where));
  return [row.part, row.where, place?.body, joint?.parent, joint?.child].includes(ref.name);
}

/** Said where the chosen part has no failure: why nothing was checked there, and the way to give it. */
function nothingAt(app, report, ref) {
  const at = report.not_assessed.filter((n) => n.where === ref.name || n.names?.includes(ref.name));
  const give = needs(app, report, [...new Set(at.flatMap((n) => n.needs))]);
  return (
    `<p>Nothing was checked at ${esc(plain(ref.name))}.</p>` +
    at.map((n) => `<p class="quiet small">${esc(cap(plain(prose(n.reason.replace(/(\. |; )[Gg]ive .*$/s, "")))))}</p>`).join("") +
    (give.length ? `<p>${give.join("<br>")}</p>` : "")
  );
}

const MANY = 16; // lines; a longer list gets its filters, and folds away what no sample fails by

/** Which of all failures are to be shown: at what is chosen, and of the kind picked. */
function listed(app, report, { about, kind }) {
  const there = about
    ? report.ranking.filter((r) => isAbout(r, about.ref, app.state.design, app.state.result.places))
    : [];
  const scope = about && !about.all ? there : report.ranking;
  return { there, scope, rows: kind ? scope.filter((r) => r.kind === kind) : scope };
}

/** The bar over the list: where, what kind, and whether those alike stand together. */
function filtersHtml(report, view, { there, scope }) {
  const { about, kind, alike } = view;
  const which = (value, words) =>
    `<button type="button" data-which="${value}" data-key="which-${value}" aria-pressed="${(value === "all") === about.all}">` +
    `<span class="clip">${esc(words)}</span></button>`;
  const kinds = KINDS.map(([id, mark, word]) => [id, mark, word, scope.filter((r) => r.kind === id).length])
    .filter(([id, , , n]) => n || id === kind);
  const chip = ([id, mark, word, n]) =>
    `<button type="button" class="chip" data-kind="${id}" data-key="kind-${id}" aria-pressed="${id === kind}" ` +
    `aria-label="${esc(`${word}, ${n}`)}" data-tip="${esc(id === kind ? "Show every kind" : `Only ${word.toLowerCase()}, ${n} of ${scope.length}`)}">` +
    `${icon(mark, 14)}<span class="word">${word}</span><span class="num">${n}</span></button>`;
  return (
    `<div class="filters${about ? " placed" : ""}" data-key="filters">` +
    (about
      ? `<div class="seg" data-key="filter" role="group" aria-label="Where">${which("all", `All ${report.ranking.length}`)}` +
        `${which("part", `${cap(plain(about.ref.name))} ${there.length}`)}</div>`
      : "") +
    (kinds.length > 1 || kind ? `<div class="chips" role="group" aria-label="Kind of failure">${kinds.map(chip).join("")}</div>` : "") +
    `<button type="button" class="chip alike" data-alike-switch data-key="alike" aria-pressed="${alike}" ` +
    `aria-label="Alike ones together" data-tip="${alike ? "Give each failure its own line" : "Put alike ones together"}">` +
    `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M2.5 3.5h11M5.5 8h8M5.5 12.5h8M2.5 6v6.5" ` +
    `fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg></button></div>`
  );
}

/**
 * The list. `view` is how it is looked at: {open, about, kind, alike, sort, unfolded, rest}, where
 * `about` is the chosen part or joint as {ref, all}, or null.
 */
function failuresHtml(app, report, diff, view) {
  const all = report.ranking;
  if (!all.length) return page("table", `<p class="none">${esc(report.ranking_note || "Nothing could be ranked.")}</p>`);
  const found = listed(app, report, view);
  const { rows } = found;
  const sorted = view.sort === "reserve" ? [...rows].sort((a, b) => median(a) - median(b) || a.rank - b.rank) : rows;
  const groups = view.alike ? alikeGroups(sorted) : sorted.map((r) => [r]);
  const chosen = app.state.selected?.kind === "mode" ? app.state.selected.name : null;
  const has = (group, id) => group.some((r) => r.mode === id);
  const group = ([first, ...alike]) => {
    const unfolded = view.unfolded.has(first.mode) || has(alike, chosen);
    return rowHtml(app, report, first, diff, view, { alike, unfolded }) +
      (unfolded ? alike.map((r) => rowHtml(app, report, r, diff, view, { within: true })).join("") : "");
  };
  // What no sample fails by comes last in the ranking. In a long list it waits behind one line.
  const never = report.samples > 1 && view.sort !== "reserve" && groups.length > MANY
    ? groups.filter(([r]) => !r.fail_share && !r.lead_share) : [];
  const ever = groups.filter((g) => !never.includes(g));
  const rest = view.rest || never.some((g) => has(g, chosen));
  const count = never.reduce((n, g) => n + g.length, 0);
  const body = ever.map(group).join("") +
    (never.length
      ? `<li class="rest" data-key="rest"><button type="button" class="line" aria-expanded="${rest}" data-rest data-key="line">${icon("chevron", 12)}` +
        `<span>${count}${ever.length ? " more" : ""} ${count > 1 ? "fail" : "fails"} in no sample</span></button></li>` +
        (rest ? never.map(group).join("") : "")
      : "");
  const sort = (value, words, tip) =>
    `<button type="button" class="${value === "rank" ? "lead" : "reserve"}" data-sort="${value}" data-key="sort-${value}" ` +
    `aria-pressed="${view.sort === value}" data-tip="${tip}">${words}</button>`;
  const life = tied(duration(report.life_wanted.value));
  return (
    `<section class="part table-page ${leads(report)}" data-key="table">` +
    `<div class="over" data-key="over">` +
    (all.length > MANY || view.about ? filtersHtml(report, view, found) : "") +
    (rows.length
      ? `<div class="columns" data-key="columns"><span class="name">Failure</span>` +
        sort("rank", cap(leads(report)), leads(report) === "first" ? "Share of samples in which it fails first. Sorts by it" : "Share of samples in which nothing fails and it is nearest to failing. Sorts by it") +
        `<span class="often" data-tip="Share of samples in which it fails within ${life}">In ${life}</span>` +
        `<span class="ends"><span>fails</span><span>1×</span><span>holds</span></span>` +
        sort("reserve", "Reserve", "How many times larger the loads could be. Sorts by it") + `</div>`
      : "") +
    `</div>` +
    (rows.length
      ? `<ol class="table" data-key="rows" aria-label="Failures">${body}</ol>`
      : `<div class="none" data-key="none">${found.scope.length
        ? `<p>None of this kind here. ${`<button type="button" class="link" data-kind="${view.kind}">Show every kind</button>`}</p>`
        : nothingAt(app, report, view.about.ref)}</div>`) +
    `</section>`
  );
}

function keyHtml(report, open, compared) {
  if (!report.ranking.length) return "";
  const lasts = report.survive_share > 0.5;
  const terms = [
    ["Sample", "One calculation of the whole mechanism, with every uncertain input picked from its range"],
    lasts
      ? ["Nearest in", "Share of samples in which nothing fails and this is nearest to failing"]
      : ["First in", "Share of samples in which this fails first"],
    ["Fails in", "Share of samples in which it fails within the wanted life"],
    ["Reserve", "How many times larger the loads could be before it fails within the wanted life. Below 1 it fails"],
    ["Band", "The 5 to 95% range of the reserve, coloured as on the model. The tick is the median"],
    ["Time", "For the first failure, the median of the samples where it comes first. For the others, the median of all samples"],
  ];
  if (compared) terms.push(["Grey tick", "The reserve in the test compared with"]);
  return group("key", open, "info", "Key to the numbers", pairs(terms));
}

export { unassessed };

/** Places said once: "Sun 1, 2, 3; ring 1, 2, 3". */
export function places(names) {
  const found = new Map();
  for (const name of new Set(names)) {
    const [, stem, number, tail = ""] = /^(.*?)(?: (\d+))?((?: \D.*)?)$/.exec(name);
    const key = `${stem}\n${tail}`;
    if (!found.has(key)) found.set(key, { stem, tail, numbers: [] });
    if (number) found.get(key).numbers.push(number);
  }
  const said = [...found.values()].map(({ stem, tail, numbers }) =>
    `${lower(stem)}${numbers.length ? ` ${numbers.join(", ")}` : ""}${tail}`);
  return cap(said.join("; "));
}

function missingHtml(app, report) {
  const missing = unassessed(report);
  if (!missing.length) return page("unassessed", `<p class="none">Every joint, part and gear pair had what its checks need.</p>`);
  const reasons = new Map();
  for (const n of missing) {
    // What to fill in is named by the links.
    const why = cap(plain(prose(n.needs.length ? n.reason.replace(/(\. |; )[Gg]ive .*$/s, "") : n.reason)));
    if (!reasons.has(why)) reasons.set(why, []);
    reasons.get(why).push(n);
  }
  const items = [...reasons].map(([why, all]) => {
    const give = needs(app, report, [...new Set(all.flatMap((n) => n.needs))]);
    return (
      `<li data-key="${esc(why)}"><p class="name">${esc(why)}</p>` +
      `<p class="quiet small">${esc(places(all.map((n) => (n.where === "bodies" ? n.title : plain(n.where)))))}</p>` +
      (give.length ? `<p class="fill">${give.join("<br>")}</p>` : "") +
      `</li>`
    );
  });
  return page(
    "unassessed",
    `<ul class="entries">${items.join("")}</ul>`,
    missing.length === 1 ? "It could fail first" : "Any of these could fail first",
  );
}

/** A size of the design in words: "the rod's thickness". */
export function sizeWords(app, part, param) {
  if (tree.sizeName) return tree.sizeName(app, part, param);
  const body = app?.state.design?.bodies.find((b) => b.name === part);
  const label = body?.params?.find((p) => p.name === param)?.label;
  return label ? `the ${nice(part)}'s ${lower(label)}` : `a size of the ${nice(part)}`;
}

/** The sizes of the design that a change edits: "Sets the rod's thickness". */
export function editedSizes(app, edits = []) {
  const sizes = edits.filter((e) => e.part);
  if (!sizes.length) return "";
  return `Sets ${sizes.map((e) => sizeWords(app, e.part, e.param)).join(" and ")}`;
}

const target = (c) => (c.edits ?? []).map((e) => (e.path ? e.path.join(".") : `${e.part}.${e.param}`)).join();

/** Do two suggestions set the same input to nearly the same value, in the same direction? */
function alike(a, b) {
  if (a.parameter !== b.parameter || a.change !== b.change || target(a) !== target(b)) return false;
  if (a.to === b.to) return true;
  const both = typeof a.to === "number" && typeof b.to === "number";
  return both && Math.abs(a.to - b.to) <= 0.15 * Math.max(Math.abs(a.to), Math.abs(b.to));
}

/** The suggestions with those alike put together, the larger step first in each. */
export function merged(changes) {
  const groups = [];
  for (const change of changes) {
    const group = groups.find((g) => alike(g[0], change));
    if (group) group.push(change);
    else groups.push([change]);
  }
  const step = (c) => (typeof c.to === "number" ? Math.abs(c.to - (c.from ?? 0)) : 0);
  // The one to apply leads; the others keep their reasons in the order given.
  return groups.map((g) => {
    const most = g.reduce((a, b) => (step(b) > step(a) ? b : a));
    return { apply: most, all: g };
  });
}

/** "Crank and rod would run into each other", for a change that was found to collide. */
export function collisionText(pairs) {
  const [[a, b]] = pairs;
  const more = pairs.length > 1 ? `, and ${pairs.length - 1} more pair${pairs.length > 2 ? "s" : ""},` : "";
  return `${cap(plain(a))} and ${plain(b)}${more} would run into each other`;
}

/** Does it change a part, and has nobody looked yet whether parts would then run into each other? */
export const unlooked = (c) => !c.collides && !!c.edits?.some((e) => e.part);

/** The button that applies change `i`, and the line that says what is known against it. */
function applyHtml(app, c, i, text, key = `fix${i}`) {
  const hits = (c.collides ?? c.earlier)?.length;
  const words = hits ? "Apply anyway" : unlooked(c) ? "Apply unchecked" : "Apply";
  const off = app.state.busy || app.state.stale ? ' aria-disabled="true"' : "";
  return (
    `<button type="button" class="btn${hits ? " plain anyway" : ""}" data-fix="${i}" data-key="${key}" ` +
    `aria-label="${esc(`${words}: ${text}, and test again`)}" data-tip="${app.state.stale ? RETEST : "Apply and test again"}"${off}>${words}</button>`
  );
}

const against = (c) =>
  (c.collides ?? c.earlier)?.length
    ? `<p class="fails small">${esc(c.collides ? collisionText(c.collides) : `In an earlier test: ${collisionText(c.earlier)}. Not looked at again yet`)}</p>`
    : unlooked(c) ? `<p class="quiet small" data-key="unlooked">Nobody has looked yet whether parts would run into each other</p>` : "";

export function changeText(report, c) {
  const more = c.also?.length ? ` and ${c.also.length} more like it` : "";
  const what = inputName(report, c.parameter).replace(",", "") + more;
  if (c.to === null) return `${cap(c.change)} ${lower(what)}`;
  const to = quantity(c.to, c.unit);
  if (c.from === null) return `${what} ${to}`;
  return `${what} ${quantity(c.from)} → ${to}`;
}

/** The suggestions to list: those alike together, without one that only words what stands on top. */
export function offers(report) {
  const top = headline(report);
  const told = (c) => !c.edits && top.change && (top.fix === null || top.or) && c.mode === report.works.lead;
  return merged(report.changes).filter((g) => !g.all.every(told));
}

/** One suggestion with its Apply. `only` is the failure that it is shown under, which needs no name. */
function offerHtml(app, report, { apply, all }, only = null) {
  const names = new Map(report.ranking.map((r) => [r.mode, brief(r)]));
  const i = report.changes.indexOf(apply);
  const text = changeText(report, apply);
  const reason = (c) => {
    const effect = c.reserve; // {from, to, note} of the trial, or null
    const why = prose(c.why).replace(/\.$/, "");
    const head = names.has(c.mode) && c.mode !== only ? `${names.get(c.mode)}: ${lower(why)}` : cap(why);
    const rest = prose(effect ? effect.note : c.result).replace(/\.$/, "");
    const at = c.to !== apply.to ? ` at ${quantity(c.to, c.unit)}` : "";
    return (
      `<div class="reason"><p class="small">${esc(head)}</p>` +
      (effect ? `<p class="num">${esc(`${reserveWord(effect.from ?? Infinity)} → ${reserveWord(effect.to ?? Infinity)}${at}`)}` +
        `<span class="quiet small"> reserve, with typical values</span></p>` : "") +
      (rest ? `<p class="quiet small">${esc(cap(rest))}</p>` : "") +
      `</div>`
    );
  };
  const sizes = editedSizes(app, apply.edits);
  return (
    `<li data-key="change${i}"><div class="offer"><p class="name">${esc(text)}</p>` +
    (apply.edits ? applyHtml(app, apply, i, text) : "") +
    `</div>` +
    against(apply) +
    all.map(reason).join("") +
    (sizes ? `<p class="quiet small">${esc(sizes)}</p>` : "") +
    (!apply.edits && apply.manual ? `<p class="small">${esc(apply.manual)}</p>` : "") +
    (apply.remark ? `<p class="near small">${esc(apply.remark)}</p>` : "") + // the calculation only
    `</li>`
  );
}

export function changesHtml(app, report) {
  const all = offers(report);
  if (!all.length) return page("changes", `<p class="none">The test has no change to suggest.</p>`);
  return page("changes", `<ul class="entries">${all.map((g) => offerHtml(app, report, g)).join("")}</ul>`);
}

/** What the test took that the setup panel does not show. */
export function testedBeyondSetup(report) {
  const { gravity, test } = report;
  if (!test) return [];
  const loads = test.loads.flatMap((load) => [
    load.schedule && `${cap(plain(load.name))}: ` +
      `times ${load.schedule.map(([at, scale]) => `${fmt(scale)} at ${fmt(100 * at)}%`).join(", ")} of the cycle`,
    load.pull_of && `${cap(plain(load.name))}: the pull that drives ${plain(load.pull_of)}`,
  ]);
  return [
    cap(plain(prose(gravity.note))),
    test.drive?.mode === "sweep" && "The drive starts and stops smoothly at each end",
    ...loads,
  ].filter(Boolean);
}

function inputsHtml(app, report, open) {
  const names = new Map(report.ranking.map((r) => [r.mode, brief(r)]));
  const first = report.survive_share <= 0.5 ? "first" : "nearest";
  const effect = (i, end) =>
    `<p class="small"><span class="quiet">If ${end}:</span> ` +
    `${esc(`${lower(names.get(i[`leads_if_${end}`]) ?? "nothing")} ${first}, ${percent(i[`fails_if_${end}`])} fail`)}</p>`;
  const entry = (i) =>
    `<li data-key="${esc(i.key)}"><p class="name">${nameHtml(app, report, i.key)}</p>` +
    `<p class="num">${valueHtml(i)}</p>` +
    (isMeasured(i) ? `<p class="small from-you">${sourced(cap(i.from))}</p>` : "") +
    offerButton(i) +
    (i.has_effect ? effect(i, "low") + effect(i, "high") : "") +
    fold(`from ${i.key}`, open, "Source",
      `<p class="quiet small">${sourced(cap(i.from))}${i.note ? `, ${sourced(i.note)}` : ""}</p>`) +
    `</li>`;
  const entries = (items) => `<ul class="entries">${items.map(entry).join("")}</ul>`;
  const matters = report.inputs.filter((i) => i.has_effect);
  const shown = matters.slice(0, 3);
  const rest = [...matters.slice(3), ...report.inputs.filter((i) => !i.has_effect)];
  const samples = report.samples > 1
    ? `${report.samples} samples, each one calculation of the whole mechanism with every uncertain input picked from its range`
    : "One calculation with typical values";
  const tested = [samples, `Asked to last ${duration(report.life_wanted.value)}`, ...testedBeyondSetup(report)];
  return (
    section("rests", "Inputs that matter most",
      (shown.length ? entries(shown) : "") +
        (!shown.length && report.ranking.length ? `<p>No single input moves the ranking measurably.</p>` : "") +
        (rest.length ? fold("rest", open, `${rest.length} other inputs`, entries(rest)) : "")) +
    section("tested", "How it was tested", list(tested))
  );
}

function limitsHtml(report, open) {
  const limits = [...new Set(report.modes.flatMap((m) => m.limits))];
  return limits.length ? group("limits", open, "ruler", "Limits of the method", list(limits.map(prose))) : "";
}

function notesHtml(report, open) {
  const { joints = [], drive, notes = [], gaps = [] } = report.loads ?? {};
  const all = [
    ...joints.filter((j) => j.note).map((j) => `${cap(plain(j.joint))}: ${j.note}`),
    ...(drive?.jams ? ["Friction locks the mechanism during the cycle."] : []),
    ...(!drive?.jams && drive?.jam_share
      ? [`Friction locks the mechanism in ${percent(drive.jam_share)} of samples.`]
      : []),
    ...notes.map((n) => cap(plain(prose(n)))),
    ...gaps.map((g) => `${cap(plain(g.where))}: ${plain(prose(g.reason))}. ${cap(prose(g.effect))}`),
  ];
  return all.length ? group("notes", open, "report", "Notes on the design", list(all)) : "";
}

const testingText = (state) =>
  state.busy === "Testing" ? testWords(state.progress, state.view.samples) : "";

/** The values the test cannot run without, then those it would check more with. */
function wantedHtml(state) {
  const { design, loadcase, schema, asks } = state;
  if (!design || !schema) return "";
  const { open, useful } = setup.progress(asks, loadcase, schema, undefined, design);
  const links = (paths) =>
    `<ul class="bare">${paths.map((p) => `<li>${link("ask", p, fieldName(p, design, schema, loadcase))}</li>`).join("")}</ul>`;
  return (
    (open.length ? section("needed", `${open.length} value${open.length > 1 ? "s" : ""} needed`, links(open)) : "") +
    (useful.length ? section("useful", "Worth giving", links(useful)) : "")
  );
}

/** Before the first test: what there is to test, and what is still to be said of it. */
function idleHtml(app, width) {
  const { state } = app;
  const { design, loadcase, schema, asks } = state;
  const testing = testingText(state);
  if (!design || !schema) return "";
  const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const joints = design.joints.filter((j) => j.kind !== "fixed");
  const open = withoutMissing(setup.progress(asks, loadcase, schema, undefined, design).open, design);
  return (
    `<section class="answer" data-key="idle" aria-label="Before the test">` +
    `<div class="verdict"><div><h2>${count(design.bodies.length, "part")}, ${count(joints.length, "joint")}</h2>` +
    second(open.length ? "not tested yet" : testing ? "" : "ready to be tested", testing) +
    `</div></div><div class="gauge" data-key="gauge">` +
    `${gaugeHtml({ testing: testing ? { share: app.progress?.share } : null }, width)}</div></section>`
  );
}

const LOOKS = [
  ["stall", "A motor too weak, too slow or short of travel"],
  ["crush", "Parts that jam or run into each other"],
  ["wear", "Wear of bushes, slides and teeth"],
  ["overheat", "Heating from friction"],
  ["crack", "Cracking from repeated load"],
  ["bend", "Bending, breaking and buckling"],
];

/** Below it: what is needed, what is worth giving, and what a test looks for. */
function waitingHtml(app) {
  if (!app.state.design || !app.state.schema) return "";
  return wantedHtml(app.state) + section("looks", "The test looks for",
    `<ul class="checks">${LOOKS.map(([mark, text]) => `<li>${icon(mark)}${text}</li>`).join("")}</ul>`);
}

/** What is wrong with the setup, as fields to go to. */
function problemsOf(app) {
  if (setup.problemList) return setup.problemList(app);
  const found = app.state.problems.length ? app.state.problems : (app.state.result?.problems ?? []);
  return found.map((text) => ({ path: setup.linkProblem(text), label: "", text: setup.problemText(text) }));
}

/** Pairs of parts that run into each other now and did not at `before`. */
export function newOverlaps(now, before) {
  if (!before) return [];
  const key = ({ a, b }) => [a, b].sort().join("\n");
  const old = new Set(before.map(key));
  return now.filter((pair) => !old.has(key(pair)));
}

function errorHtml(app, failed) {
  const { state } = app;
  const { design, loadcase, schema, asks } = state;
  const needed = design && schema ? setup.progress(asks, loadcase, schema, undefined, design).open : [];
  // A field that is only empty is needed, not wrong.
  const found = problemsOf(app).filter((p) => !needed.includes(p.path));
  const count = (n, words) => `${n} value${n > 1 ? "s" : ""} ${words}`;
  const what = [needed.length && count(needed.length, "needed"), found.length && count(found.length, "to correct")]
    .filter(Boolean).join(", ") || (typeof failed === "string" ? failed : failed.error);
  const name = (p) => p.label || (p.path ? fieldName(p.path, design, schema, loadcase) : "");
  const items = [
    ...needed.map((p) => `<li>${link("ask", p, fieldName(p, design, schema, loadcase))}</li>`),
    ...found.map((p) =>
      `<li>${p.path ? link("ask", p.path, name(p)) : ""}${name(p) ? ": " : ""}${esc(p.text)}</li>`),
  ];
  return (
    `<div class="banner" data-key="error" role="alert"><p class="fails">` +
    `${state.errorIn === "test" ? "The test did not run. " : ""}${esc(what)}</p>` +
    (state.again ? `<button type="button" class="link" data-run>Run again</button>` : "") +
    (items.length ? `<ul class="bare">${items.join("")}</ul>` : "") +
    (state.result && state.stale ? `<p class="quiet">The results below are from an earlier setup.</p>` : "") +
    `</div>`
  );
}

/** What the server said that belongs to no field, such as a setup file that was not used. */
function unusedHtml(app) {
  const said = problemsOf(app).filter((p) => !p.path);
  if (!said.length) return "";
  return `<div class="banner" data-key="unused" role="alert">${list(said.map((p) => p.text))}</div>`;
}

/** `applying`: a change is on its way into a test, which needs no word that the setup differs. */
function bannerHtml(app, clashes, applying) {
  const { state } = app;
  const told = state.errorIn === "test" || state.problems.length;
  const failed = (told ? state.error : null) ?? (state.result?.ok === false ? state.result : null);
  let out = missingAlert(state.design);
  if (clashes.length) {
    const [{ a, b }] = clashes;
    const more = clashes.length > 1 ? `, and ${clashes.length - 1} more pair${clashes.length > 2 ? "s" : ""},` : "";
    out +=
      `<p class="banner fails" data-key="clash" role="alert">${esc(cap(`${nice(a)} and ${nice(b)}`))}` +
      `${more} now run into each other. A test says where.</p>`;
  }
  const testing = testingText(state);
  if (state.busy && !testing) {
    const what = typeof state.busy === "string" ? state.busy : (state.busy.text ?? "Testing");
    return `${out}<p class="banner" data-key="busy" role="status">${esc(what)}</p>`;
  }
  if (failed && !testing) return out + errorHtml(app, failed);
  out += unusedHtml(app);
  if (state.stale && state.result && !applying) {
    // The line keeps its place while the test runs, so that nothing under it moves.
    out +=
      `<p class="banner stale${testing ? " waiting" : ""}" data-key="stale" role="status">${icon("warning")}` +
      `<span>Setup changed since this test</span>` +
      `<button type="button" class="link" data-run data-key="run">Run again</button></p>`;
  }
  return out;
}

const reportOf = (result) => settle(result?.report ?? (result?.ranking ? result : null));

export function mount(root, app) {
  root.innerHTML =
    `<div class="results" tabindex="-1"><div class="banners" aria-live="polite"></div><div class="res-top"></div>` +
    `<div class="res-tabs" role="tablist" aria-label="Results"></div>` +
    `<div class="scroll res-page" id="res-page" role="tabpanel" tabindex="-1"></div>` +
    `<p class="said" role="status"></p></div>`;
  const panel = root.firstElementChild;
  const [banners, top, tabs, sheet, said] = panel.children;
  const head = root.closest(".results-pane")?.querySelector(".pane-head");
  const which = Object.assign(document.createElement("span"), { className: "which quiet small num clip" });
  head?.append(which);

  let at = "failures"; // the page that is open
  const scrolls = {}; // how far each page was scrolled
  // How the failures are looked at. `about` is {ref, all}: the chosen part, joint or gear pair.
  const view = { open: new Set(["passed", "unchecked"]), about: null, kind: null, alike: true, sort: "rank", unfolded: new Set(), rest: false };
  let later = null; // n of the later of two tests side by side, where it is not the one shown
  let before = null; // the parts that ran into each other when a change was last applied
  let refocus = false;
  let applying = false;
  let last = null; // the failure the keyboard was last on

  const report = () => reportOf(app.state.result);
  const { open } = view;

  function drawTabs(r) {
    tabs.hidden = !r;
    if (!r) return;
    const counts = { failures: r.ranking.length, unassessed: unassessed(r).length, changes: offers(r).length };
    morph(tabs, PAGES.map(([name, words, short]) =>
      `<button type="button" role="tab" data-page="${name}" data-key="${name}" aria-selected="${name === at}" ` +
      `aria-controls="res-page" aria-label="${words}${counts[name] ? `, ${counts[name]}` : ""}" tabindex="${name === at ? 0 : -1}">` +
      (short ? `<span class="full">${words}</span><span class="short">${short}</span>` : `<span>${words}</span>`) +
      `${counts[name] ? `<span class="num">${counts[name]}</span>` : ""}</button>`).join(""));
    sheet.setAttribute("aria-label", PAGES.find(([name]) => name === at)[1]);
  }

  function pageHtml(r, pair, diff) {
    if (at === "works") return checksHtml(r, app.state.selected, open, app, tied(headline(r).reason)) || page("works", `<p class="none">There was nothing to check.</p>`);
    if (at === "unassessed") return missingHtml(app, r);
    if (at === "changes") return changesHtml(app, r);
    if (at === "compare") return compareHtml(app, paired(app.state, later), open);
    if (at === "rests") return inputsHtml(app, r, open) + limitsHtml(r, open) + notesHtml(r, open) + keyHtml(r, open, !!pair);
    return failuresHtml(app, r, diff, view) + jobsHtml(r);
  }

  function drawReport() {
    const r = report();
    drawTabs(r);
    const shown = app.state.tests.find((t) => t.result === app.state.result);
    which.innerHTML = r && shown
      ? `${esc(testName(shown))}<span class="more">, ${r.samples > 1 ? `${r.samples} samples` : "typical values"}</span>` : "";
    if (!r) {
      morph(top, idleHtml(app, Math.max(208, (top.clientWidth || 392) - 32)));
      morph(sheet, waitingHtml(app));
      return;
    }
    const pair = paired(app.state);
    const diff = pair ? { ...changedSince(reportOf(pair.was.result), r), label: told(pair.was) } : null;
    morph(top, answerHtml(app, r, testingText(app.state), gaugeOf(r, pair)) + appliedHtml(app.applied?.(), app.state.busy));
    morph(sheet, pageHtml(r, pair, diff));
    mark();
    rove();
  }

  const drawn = new WeakMap(); // each report's number, so that its bricks come in once
  let reports = 0;
  let width = 0;

  function gaugeOf(report, pair) {
    if (!drawn.has(report)) drawn.set(report, ++reports);
    const { busy, stale } = app.state;
    width = top.clientWidth;
    return {
      width: width > 32 ? width - 32 : 360,
      input: {
        report,
        key: drawn.get(report),
        stale: !!(stale || busy),
        testing: busy === "Testing" ? { share: app.progress?.share } : null,
        before: pair ? { report: reportOf(pair.was.result), label: told(pair.was) } : null,
      },
    };
  }

  function draw() {
    const { result, busy, stale } = app.state;
    morph(banners, bannerHtml(app, newOverlaps(app.state.overlaps, before), applying));
    panel.classList.toggle("old", !!(busy || stale) && !!result);
    drawReport();
  }

  /** Open a page where it was left, or at its place `key` with the keyboard there. */
  function show(name, key) {
    if (name !== at) {
      scrolls[at] = sheet.scrollTop;
      at = name;
      drawReport();
      sheet.scrollTop = scrolls[name] ?? 0;
    }
    if (!key) return;
    const place = sheet.querySelector(`[data-key="${key}"]`) ?? sheet;
    if (place.matches("details")) place.open = true;
    (place.querySelector("h3, summary") ?? sheet).focus({ preventScroll: true });
    if (place !== sheet) sheet.scrollTop += place.getBoundingClientRect().top - sheet.getBoundingClientRect().top;
  }

  const lines = () => [...sheet.querySelectorAll(".table .line")];
  const idOf = (line) => line?.parentElement.dataset.mode ?? "";

  /** One stop for Tab in the list; the arrow keys move inside it. */
  function rove() {
    const all = lines();
    const { selected } = app.state;
    const stop = all.find((l) => l === document.activeElement) ?? all.find((l) => idOf(l) === last)
      ?? all.find((l) => idOf(l) === selected?.name) ?? all[0];
    for (const line of all) line.tabIndex = line === stop ? 0 : -1;
  }

  /** Bring a failure into sight, with as much of what is opened under it as there is room for. */
  function sight(line) {
    const behavior = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
    if (sheet.scrollHeight <= sheet.clientHeight) return line.scrollIntoView({ block: "nearest", behavior });
    const row = line.parentElement.getBoundingClientRect();
    const frame = sheet.getBoundingClientRect();
    const from = frame.top + (sheet.querySelector(".over")?.offsetHeight ?? 0);
    const by = row.top < from ? row.top - from : Math.max(0, Math.min(row.bottom - frame.bottom, row.top - from));
    if (by) sheet.scrollBy({ top: by, behavior });
  }

  /** Does a ref name this failure, its joint or the part that gives way? */
  function touches(ref, id) {
    if (!ref) return false;
    if (ref.kind === "mode") return ref.name === id;
    const place = app.state.result?.places?.[id];
    if (!place) return false;
    if (ref.kind === "body") return place.body === ref.name;
    return place.kind === ref.kind && place.name === ref.name;
  }

  function mark() {
    const { selected, hovered } = app.state;
    for (const brick of top.querySelectorAll(".g-brick")) {
      brick.classList.toggle("lit", touches(hovered, brick.dataset.mode));
    }
    for (const line of sheet.querySelectorAll("[data-check]")) {
      line.classList.toggle("hovered", touches(hovered, line.dataset.check));
    }
    for (const row of sheet.querySelectorAll(".mode")) {
      const id = row.dataset.mode;
      // A folded group answers for all its failures.
      const any = (ref) => [id, ...(row.dataset.alike?.split(" ") ?? [])].some((one) => touches(ref, one));
      const chosen = selected?.kind === "mode" && selected.name === id;
      row.classList.toggle("selected", chosen);
      // In a part's own list every row is related, so none is marked.
      row.classList.toggle("related", !chosen && !(view.about && !view.about.all) && any(selected));
      row.classList.toggle("hovered", any(hovered));
    }
  }

  /** Run something that takes away the button that was pressed, and keep the keyboard here. */
  function runFrom(start) {
    refocus = true;
    start();
  }

  root.addEventListener("change", (e) => {
    if (e.target.id === "against") app.state.against = Number(e.target.value);
    else if (e.target.id === "against-now") {
      later = Number(e.target.value);
      app.state.against = Number(sheet.querySelector("#against").value);
    } else return;
    app.emit("changes");
  });

  const flip = (set, key) => (set.has(key) ? set.delete(key) : set.add(key));

  root.addEventListener("click", (e) => {
    const on = (selector) => e.target.closest(selector);
    if (on(".experiment")) return; // the page of an experiment has its own
    if (on("[data-fix]")) {
      if (app.state.busy || app.state.stale) return;
      before = app.state.overlaps;
      const change = report().changes[Number(on("[data-fix]").dataset.fix)];
      applying = true;
      runFrom(() => app.applyChange(change, changeText(report(), change)));
    } else if (on("[data-experiment]")) {
      openExperiment(app, root, report(), on("[data-experiment]").dataset.experiment);
    } else if (on("[data-undo]")) {
      panel.focus({ preventScroll: true });
      app.undo();
    } else if (on("[data-back]")) {
      if (app.state.busy) return;
      panel.focus({ preventScroll: true });
      tests.goBack(app, Number(on("[data-back]").dataset.back));
    } else if (on("button[data-mode]")) {
      app.select({ kind: "mode", name: on("button[data-mode]").dataset.mode });
    } else if (on("[data-ask]")) {
      app.toAnswer(on("[data-ask]").dataset.ask);
    } else if (on("[data-add]")) {
      app.emit("add");
    } else if (on("[data-run]")) {
      panel.focus({ preventScroll: true });
      runFrom(() => app.run());
    } else if (on("[data-page]")) {
      show(on("[data-page]").dataset.page);
    } else if (on("[data-goto]")) {
      const goto = on("[data-goto]").dataset.goto;
      if (goto === "unchecked") open.add(goto);
      show(goto === "unchecked" ? "works" : goto, goto);
    } else if (on("[data-which]")) {
      view.about.all = on("[data-which]").dataset.which === "all";
      drawReport();
    } else if (on("[data-kind]")) {
      const { kind } = on("[data-kind]").dataset;
      view.kind = view.kind === kind ? null : kind;
      drawReport();
    } else if (on("[data-alike-switch]")) {
      view.alike = !view.alike;
      drawReport();
    } else if (on("[data-sort]")) {
      view.sort = on("[data-sort]").dataset.sort;
      drawReport();
    } else if (on("[data-twist]")) {
      twist(on("[data-twist]").dataset.twist);
    } else if (on("[data-rest]")) {
      view.rest = !view.rest;
      drawReport();
    } else if (on("[data-check]")) {
      const id = on("[data-check]").dataset.check;
      const same = app.state.selected?.kind === "mode" && app.state.selected.name === id;
      app.select(same ? null : { kind: "mode", name: id });
      const t = same ? null : moment(app.state.result.motion, report().works.checks.find((c) => c.id === id).at);
      if (t !== null) app.clock.set({ mode: "cycle", playing: false, t });
    } else if (on(".mode .line")) {
      const name = on(".mode").dataset.mode;
      const same = app.state.selected?.kind === "mode" && app.state.selected.name === name;
      if (same) close();
      else app.select({ kind: "mode", name });
    }
  });

  /** Closing a failure in a part's own list goes back to the part. */
  const close = () => app.select(view.about?.ref ?? null);

  /** Fold or unfold the failures alike to the one that leads them. */
  function twist(id) {
    const chosen = app.state.selected;
    const group = sheet.querySelector(`[data-mode="${CSS.escape(id)}"]`);
    // One that is open under it would hold the group open.
    if (group.querySelector(".twist").ariaExpanded === "true" && chosen?.kind === "mode" && chosen.name !== id
      && alikeGroups(listed(app, report(), view).rows).some(([first, ...rest]) => first.mode === id && rest.some((r) => r.mode === chosen.name))) {
      view.unfolded.delete(id);
      return close();
    }
    flip(view.unfolded, id);
    drawReport();
  }

  tabs.addEventListener("keydown", (e) => {
    const all = [...tabs.children];
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    const here = all.indexOf(e.target.closest("[role=tab]"));
    const to = e.key === "Home" ? all[0] : e.key === "End" ? all.at(-1) : by && all[(here + by + all.length) % all.length];
    if (!to) return;
    e.preventDefault();
    show(to.dataset.page);
    to.focus();
  });

  sheet.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const row = e.target.closest(".mode, .rest");
    if (!row || e.target.closest("select, input")) return;
    if (e.key === "Escape" && row.classList.contains("selected")) {
      e.stopPropagation();
      row.querySelector(".line").focus();
      return close();
    }
    if (!e.target.matches(".line")) return;
    const all = lines();
    const here = all.indexOf(e.target);
    const twisted = row.querySelector(".twist")?.getAttribute("aria-expanded");
    let to = { ArrowDown: all[here + 1], ArrowUp: all[here - 1], Home: all[0], End: all.at(-1) }[e.key];
    if ((e.key === "ArrowRight" && twisted === "false") || (e.key === "ArrowLeft" && twisted === "true")) twist(row.dataset.mode);
    else if (e.key === "ArrowLeft" && row.classList.contains("within")) {
      to = all.slice(0, here).reverse().find((l) => l.parentElement.classList.contains("leads"));
    } else if (!to) return;
    e.preventDefault();
    if (!to) return;
    to.focus({ preventScroll: true });
    sight(to);
  });

  sheet.addEventListener("focusin", (e) => {
    if (!e.target.matches(".table .line")) return;
    last = idOf(e.target);
    rove();
  });

  for (const [event, over] of [["pointerover", true], ["focusin", true], ["pointerout", false], ["focusout", false]]) {
    root.addEventListener(event, (e) => {
      const brick = e.target.closest?.(".g-brick");
      if (brick) return app.hover(over ? { kind: "mode", name: brick.dataset.mode } : null);
      const line = e.target.closest?.(".mode .line, [data-check]");
      if (!line || line.contains(e.relatedTarget)) return;
      const name = line.dataset.check ?? idOf(line);
      app.hover(over ? { kind: "mode", name } : null);
    });
  }
  root.addEventListener(
    "toggle",
    (e) => {
      const name = e.target.dataset?.details;
      if (name) open[e.target.open ? "add" : "delete"](name);
    },
    true,
  );

  app.on("result", (what) => {
    if (what?.ran) applying = false;
    later = null;
    draw();
    if (!what?.ran) return;
    for (const name of Object.keys(scrolls)) delete scrolls[name];
    sheet.scrollTop = 0;
    // What a person's own readings did to the answer is what they ran the test for.
    const [last, now] = app.state.tests.slice(-2);
    if (now && readings(last, now, now.changed)) show("compare");
    said.textContent = report() ? `Test finished. ${headline(report()).title}` : "";
    const lost = document.activeElement === document.body || root.contains(document.activeElement);
    if (refocus && lost) top.querySelector(".answer")?.focus({ preventScroll: true });
    refocus = false;
  });
  app.on("overlaps", draw);
  app.on("progress", () => app.state.busy === "Testing" && draw());
  app.on("busy", (busy) => {
    if (!busy) applying = false;
    else if (busy === "Testing") said.textContent = `Testing, ${app.state.view.samples} samples`;
    draw();
  });
  app.on("changes", drawReport);
  // Two tests to look at side by side: {was, now}, each the number of one.
  app.on("compare", ({ was, now }) => {
    const shown = app.state.tests.find((t) => t.result === app.state.result);
    app.state.against = was;
    later = now === shown?.n ? null : now;
    app.layout?.open("results");
    show("compare");
    app.emit("changes");
  });
  new ResizeObserver(() => top.clientWidth !== width && drawReport()).observe(top);
  app.on("view", draw);
  app.on("loadcase", draw);
  app.on("design", (what) => {
    if (what?.fresh) {
      before = null;
      at = "failures";
      Object.assign(view, { about: null, kind: null, rest: false });
      view.unfolded.clear();
    }
    draw();
  });
  app.on("error", draw);
  app.on("hover", mark);
  app.on("select", () => {
    const chosen = app.state.selected;
    const r = report();
    const { about } = view;
    const there = (ref) => r?.ranking.filter((x) => isAbout(x, ref, app.state.design, app.state.result.places)) ?? [];
    if (chosen && ["body", "joint", "gear", "mesh"].includes(chosen.kind)) {
      view.about = { ref: chosen, all: about?.ref.name === chosen.name && about.all };
    } else if (chosen?.kind !== "mode" || (about && !there(about.ref).some((x) => x.mode === chosen.name))) {
      view.about = null;
    }
    const inDetail = document.activeElement?.closest?.(".mode")?.dataset.mode;
    if (chosen?.kind === "mode" && r) {
      const checked = r.works.checks.some((c) => c.id === chosen.name);
      const ranked = r.ranking.some((x) => x.mode === chosen.name);
      if (ranked && !listed(app, r, view).rows.some((x) => x.mode === chosen.name)) view.kind = null;
      if (!(at === "works" && checked) && (ranked || checked)) show(ranked ? "failures" : "works");
    }
    drawReport();
    // The button that closed a failure may be gone with it.
    if (inDetail && document.activeElement === document.body) {
      sheet.querySelector(`[data-mode="${CSS.escape(inDetail)}"] .line`)?.focus({ preventScroll: true });
    }
    const line = sheet.querySelector(".mode.selected .line, .aspect.selected");
    if (line) sight(line);
  });

  /** The commands that open a page, wherever they are given. */
  const read = (name, key) => () => {
    app.layout.open("results");
    setTimeout(() => report() && show(name, key));
  };
  app.provide("works", read("works", "works"));
  app.provide("failures", () => {
    read("failures")();
    setTimeout(() => (lines().find((l) => l.tabIndex === 0) ?? sheet).focus());
  });
  app.provide("itsfail", () => {
    read("failures")();
    setTimeout(() => sheet.querySelector(".mode:is(.selected, .related) .line, .mode .line")?.focus());
  });
  app.provide("unassessed", read("unassessed", "unassessed"));
  app.provide("inputs", read("rests", "rests"));
  app.provide("changes", read("changes", "changes"));
  app.provide("how", read("rests", "tested"));
  const history = document.querySelector(".tests-pane");
  if (history) tests.mount(history, app);
  draw();
}
