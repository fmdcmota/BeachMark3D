// The right side after a test: the answer, the table of failures, what could not be assessed,
// what to change and what it all rests on.

import { reserveBar, RESERVE_MAX } from "./charts.js";
import { compare } from "./compare.js";
import { beforeAfter, beforeAfterHtml, isMeasured, offerButton, openExperiment } from "./experiment.js";
import { morph, reveal } from "./dom.js";
import { gaugeHtml } from "./gauge.js";
import { failureIcon, icon } from "./icons.js";
import { missingAlert, testWords, withoutMissing } from "./notices.js";
import * as setup from "./setup.js";
import * as tree from "./tree.js";
import { cap, duration, esc, fmt, nice, percent, prose, quantity, times } from "./text.js";
import { fieldName } from "./words.js";
import { riskLevel, stateClass } from "./theme.js";

const { joinPath, quotePath } = setup;

const SHOWN = 8;

/** A failure as it is called everywhere: "Crank pin overheats", "Rod cracks from fatigue". */
export const modeName = (row) => row.name;


/** Names as a person says them: the joint that holds a part to the ground is just "ground". */
const plain = (text) => nice(String(text).replace(/[\w-]+\.ground\b/g, "ground"));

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
  const unassessed = report.not_assessed.length;
  const out = {
    confidence: report.confidence,
    meaning: "",
    missing: missingLine(unassessed),
    disclaimer: report.disclaimer,
    hot: "",
    detail: "",
    share: "",
    then: "",
    facts: [],
    down: report.gravity?.changes_answer ? DOWN : "",
  };
  const open_ = unassessed ? { strong: String(unassessed), text: "not assessed", goto: "unassessed" } : null;
  if (open_) out.facts.push(open_);
  if (!top) {
    const title = "Nothing could be assessed";
    const then = unassessed ? `${unassessed} not assessed` : "";
    return { ...out, tone: "unknown", title, lead: title, then, facts: [] };
  }
  const wanted = report.life_wanted.value;
  const survive = report.survive_share;
  const nominal = report.confidence === "nominal values only";
  if (nominal) out.meaning = "One calculation with typical values, so no spread is known.";
  if (report.confidence === "leaning" && survive <= 0.5 && second && !report.close) {
    out.meaning = `Next most often: ${lower(modeName(second))}.`;
  }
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
    const calm = unassessed ? "neutral" : "ok";
    // The second line says what the first leaves out: who still fails, and what was not looked at.
    const still = !nominal && 1 - survive >= 0.1 ? `${percent(1 - survive)} still fail` : "";
    const not = unassessed ? `${unassessed} not assessed` : "";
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
  const apply = mine.find((c) => c.edits && !c.collides?.length);
  if (!apply) return { ...none, change: prose(works.change) };
  const text = lower(changeText(report, apply));
  const fix = report.changes.indexOf(apply);
  if (apply === mine[0]) return { ...none, change: `Change first: ${text}.`, fix };
  return { change: prose(works.change), or: `Or ${text}.`, fix };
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
    then: ranked ? found.title : "", disclaimer: found.disclaimer, down: found.down,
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
  if (/^(joint|gear|part|contact|drive|duty)\./.test(key)) return quotePath(key);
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
  const gaps = report.works.not_assessed.length;
  const note = h.state === "yes" && top
    ? `Works, by this estimate.${gaps ? ` ${link("goto", "unchecked", `${gaps} not checked`)}` : ""}`
    : "";
  const busy = app.state.busy || app.state.stale ? ' aria-disabled="true"' : "";
  const change = h.change
    ? (h.or ? `<p class="advice">${tied(h.change)}</p>` : "") +
      `<div class="change" data-key="change"><p>${tied(h.or || h.change)}</p>` +
      (h.fix === null ? "" : `<button type="button" class="btn" data-fix="${h.fix}" data-key="apply" data-tip="${app.state.stale ? RETEST : "Apply and test again"}"${busy}>Apply</button>`) +
      `</div>`
    : "";
  const reason = h.ask ? `${tied(h.reason)}. ${link("ask", h.ask, "Give it")}` : tied(h.reason);
  const later = h.state === "no" && report.works.once;
  const under = h.then && h.state !== "yes"
    ? `<div class="under${later ? " later" : ""}" data-key="under"><h3>${later ? "Once it moves, what fails first" : "What fails first"}</h3>` +
      `<p>${tied(h.then)}</p></div>`
    : "";
  return (
    `<section class="answer" data-key="answer" aria-label="Answer" tabindex="-1">` +
    `<div class="verdict">${mark ? `<span class="${tone ?? "quiet"}">${icon(mark, 24)}</span>` : ""}` +
    `<div><h2>${tied(h.title)}</h2>${second(reason, testing, "reason")}${change}</div></div>` +
    (h.unseen ? `<p class="down" data-key="unseen">${icon("warning")}<span>${esc(h.unseen)}</span></p>` : "") +
    (h.down ? `<p class="down">${icon("warning")}<span>${esc(h.down)} ${link("ask", "gravity.direction", "Set which way is down")}</span></p>` : "") +
    under +
    `<div class="gauge${app.state.stale || app.state.busy ? " stale" : ""}" data-key="gauge">` +
    `${gaugeHtml({ ...gauge.input, note, bare: h.state === "no" }, gauge.width)}</div>` +
    `<p class="quiet small" data-key="disclaimer">${esc(h.disclaimer)}</p></section>`
  );
}

const reserveWord = (value) => (Number.isFinite(value) ? times(value) : "no limit");

const RETEST = "Run the test again first";

/** The change that was applied, with the way back. While a test runs it keeps its place. */
export const appliedHtml = (applied, busy) =>
  applied
    ? `<div class="since${busy ? " hidden" : ""}" data-key="since"><p>${esc(applied)}. <button type="button" class="link" data-undo data-key="undo">Undo</button></p></div>`
    : "";

const clock = (at) => new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

/** The test shown, and the one it is compared with: the one chosen, else the last other one. */
function paired({ tests, against, result }) {
  const now = tests.find((t) => t.result === result);
  if (!now) return null;
  const others = tests.filter((t) => t !== now);
  const was = others.find((t) => t.n === against) ?? others.at(-1);
  return was ? { was, now, latest: now === tests.at(-1) } : null;
}

function compareHtml(app, report, pair, open) {
  if (!pair) return "";
  const { was, now, latest } = pair;
  const label = `Test ${was.n}`;
  const found = compare(reportOf(was.result), report, label);
  const option = (t) =>
    `<option value="${t.n}"${t === was ? " selected" : ""}>` +
    `${esc(`Test ${t.n}, ${clock(t.at)}, ${t.changed?.[0] ?? "as opened"}`)}</option>`;
  const changed = app.changesBetween?.(was, now) ?? now.changed ?? [];
  const lines = (items) => `<ul class="bare">${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;
  const what = !changed.length
    ? `<p class="quiet">Nothing was changed.</p>`
    : `<p><span class="quiet">Changed:</span> ${esc(changed.slice(0, 3).join(", "))}</p>` +
      (changed.length > 3 ? fold("changed", open, `and ${changed.length - 3} more`, lines(changed.slice(3))) : "");
  const cell = (text, cls = "") => `<td class="${cls}">${tied(text)}</td>`;
  const row = (r) =>
    `<tr data-key="${esc(r.label)}"${r.names ? ' class="names"' : ""}><th scope="row">${tied(r.label)}</th>` +
    (r.wide
      ? `<td colspan="2">${esc(r.was)}<span class="quiet">, the same</span></td>`
      : cell(r.was) + cell(r.now)) +
    `${cell(r.word, r.word.startsWith("not ") ? "other" : r.tone)}</tr>`;
  const moved = found.moved.map((m) =>
    `<li data-key="${esc(m.name)}">${m.mode ? link("mode", m.mode, m.name) : esc(m.name)}` +
    `<span class="quiet small num">${tied(m.text)}</span></li>`);
  return (
    `<section class="part compare" data-key="compare" aria-label="Compared with an earlier test">` +
    `<div class="against-pick"><label for="against">Compared with</label>` +
    `<button type="button" class="link" data-back="${was.n}" data-key="back"${app.state.busy ? ' aria-disabled="true"' : ""}>Go back to it</button>` +
    `<select class="select" id="against" data-key="against">${app.state.tests.filter((t) => t !== now).map(option).join("")}</select></div>` +
    what +
    `<table class="num"><thead><tr><td></td><th scope="col">${label}</th>` +
    `<th scope="col">${latest ? "Now" : `Test ${now.n}`}</th><td></td></tr></thead>` +
    `<tbody>${found.rows.map(row).join("")}</tbody></table>` +
    (found.note ? `<p class="quiet small">${esc(found.note)}.</p>` : "") +
    (moved.length ? `<h4>Moved most</h4><ul class="moved">${moved.join("")}</ul>` : "") +
    `</section>`
  );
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
        `<li><span>${i.assumed ? dot : ""}${nameHtml(app, report, i.key)}</span>` +
        `<span class="num">${tied(quantity(i.value, i.unit))}</span>` +
        `<span class="quiet small num">${esc(range(i))}</span></li>`)
      .join("")}</ul>` +
    (used.some((i) => i.assumed) ? `<p class="quiet small"><i class="assumed"></i>assumed, as nothing was given</p>` : "")
  );
}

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
    ["5 to 95% range", `${esc(bound("low"))} to ${esc(bound("high"))}`],
    [`Fails within ${tied(duration(wanted))}`, `${percent(row.fail_share)} of samples`],
    ...timeRows(row, wanted),
    ...(was ? [[`Reserve in ${esc(was.label)}`, esc(reserveWord(was.was))]] : []),
    ...(adds ? [["Gives way", esc(`${cap(nice(row.part))} at ${nice(row.where)}`)]] : []),
    ...Object.entries(figures)
      .filter(([name]) => !pair?.used.includes(name))
      .map(([name, v]) => [esc(cap(name)), esc(quantity(v.value, v.unit))]),
  ];
  return (
    `<p class="big num ${stateClass(median(row))}">${esc(reserveWord(median(row)))}` +
    `<span class="quiet small"> reserve</span></p>` +
    `<p>${tied(sentence(row, wanted))}</p>` +
    (pair ? barHtml(pair, row) : "") +
    pairs(rows) +
    (report.changes.some((c) => c.mode === row.mode)
      ? `<p data-key="see">${link("goto", "changes", "See what to change")}</p>`
      : "") +
    (used.length ? `<h4>Inputs, the most telling first</h4>${inputRows(app, report, used)}` : "") +
    (mode ? fold("method", open, "How it is calculated", `<p>${esc(cap(prose(mode.method)))}</p>`) : "") +
    (mode?.limits.length
      ? fold("mode-limits", open, "Limits of this check", list(mode.limits.map(prose)))
      : "")
  );
}

/** Under a failure's name, in two columns: how often it leads and how often it fails, of all samples. */
export const rowFacts = (row) => [percent(row.lead_share), percent(row.fail_share)];

const leads = (report) => (report.survive_share <= 0.5 ? "first" : "nearest");

function rowHtml(app, report, row, diff, open) {
  const before = diff?.shares.get(row.mode);
  const other = before !== undefined && Math.abs(before - row.fail_share) >= 0.02;
  const reserve = row.reserve.unlimited.median ? null : row.reserve.median;
  const was = diff?.moved.get(row.mode);
  const chosen = app.state.selected;
  const shown = chosen?.kind === "mode" && chosen.name === row.mode;
  return (
    `<li class="mode" data-key="${esc(row.mode)}" data-mode="${esc(row.mode)}">` +
    `<button type="button" class="line" aria-expanded="${shown}" data-key="line">` +
    `<span class="rank num">${row.rank}</span>` +
    `<span class="sign">${icon(failureIcon(row.mode))}</span>` +
    `<span class="name">${esc(brief(row))}</span>` +
    `<span class="reserve num ${stateClass(reserve)}">${esc(reserveWord(reserve ?? Infinity))}</span>` +
    `<span class="shares quiet small num">${rowFacts(row)
      .map((f, i) => `<span><span class="sr">${i ? "fails in" : `${leads(report)} in`} </span>${esc(f)}</span>`)
      .join("")}${other ? `<span class="was">was ${percent(before)}</span>` : ""}</span>` +
    reserveBar(row.reserve, riskLevel(reserve), was?.was) +
    `<span class="open">${icon("chevron", 12)}</span></button>` +
    (shown ? `<div class="detail" data-key="detail">${detailHtml(app, report, row, was && { ...was, label: diff.label }, open)}</div>` : "") +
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
        `${words(why)}${give.length ? `. Give ${give.join(", ")}` : ""}`) +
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
  return body ? section("works", "Does it work?", `<div>${body}</div>`) : "";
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

/** `about` is the chosen part's {ref, all}, or null: all failures, or those at it. */
function tableHtml(app, report, diff, showAll, open, about) {
  if (!report.ranking.length) {
    return section("table", "Failures", `<p>${esc(report.ranking_note || "Nothing could be ranked.")}</p>`);
  }
  const there = about
    ? report.ranking.filter((r) => isAbout(r, about.ref, app.state.design, app.state.result.places))
    : [];
  const listed = about && !about.all ? there : report.ranking;
  const rows = showAll ? listed : listed.slice(0, SHOWN);
  const all = listed.length;
  const which = (value, words) =>
    `<button type="button" data-which="${value}" data-key="which-${value}" aria-pressed="${(value === "all") === about.all}">${esc(words)}</button>`;
  const filter = about
    ? `<div class="seg" data-key="filter" role="group" aria-label="Which failures">` +
      `${which("all", `All ${report.ranking.length}`)}${which("part", `${cap(plain(about.ref.name))} ${there.length}`)}</div>`
    : "";
  return section(
    "table",
    "Failures",
    filter +
    (!all ? nothingAt(app, report, about.ref) : `<div class="columns quiet tiny" data-key="columns" title="How many times larger the loads could be">` +
      `<span class="order"><span>${leads(report)}</span><span>${tied(`in ${duration(report.life_wanted.value)}`)}</span></span>` +
      `<span class="ends"><span>fails</span><span>1×</span><span>holds</span></span></div>` +
      `<ol class="table" aria-label="Failures">` +
      rows.map((row) => rowHtml(app, report, row, diff, open)).join("") +
      `</ol>` +
      (all > SHOWN
        ? `<p data-key="more">${link("more", "", showAll ? `Show the first ${SHOWN}` : `Show all ${all}`)}</p>`
        : "")),
    "Share of samples in which it fails, and its reserve",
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
  if (!missing.length) return "";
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
  return section(
    "unassessed",
    "Not assessed",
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

export function changeText(report, c) {
  const more = c.also?.length ? ` and ${c.also.length} more like it` : "";
  const what = inputName(report, c.parameter).replace(",", "") + more;
  if (c.to === null) return `${cap(c.change)} ${lower(what)}`;
  const to = quantity(c.to, c.unit);
  if (c.from === null) return `${what} ${to}`;
  return `${what} ${quantity(c.from)} → ${to}`;
}

function changesHtml(app, report) {
  if (!report.changes.length) return "";
  const names = new Map(report.ranking.map((r) => [r.mode, brief(r)]));
  // A change that only words what stands at the top is not said a second time.
  const top = headline(report);
  const told = (c) => !c.edits && top.change && (top.fix === null || top.or) && c.mode === report.works.lead;
  const offered = merged(report.changes).filter((g) => !g.all.every(told));
  if (!offered.length) return "";
  const items = offered.map(({ apply, all }) => {
    const i = report.changes.indexOf(apply);
    const text = changeText(report, apply);
    const hits = apply.collides?.length;
    const reason = (c) => {
      const effect = c.reserve; // {from, to, note} of the trial, or null
      const why = prose(c.why).replace(/\.$/, "");
      const head = names.has(c.mode) ? `${names.get(c.mode)}: ${lower(why)}` : cap(why);
      const rest = prose(effect ? effect.note : c.result).replace(/\.$/, "");
      const at = c.to !== apply.to ? ` at ${quantity(c.to, c.unit)}` : "";
      return (
        `<div class="reason"><p class="small">${esc(head)}</p>` +
        (effect ? `<p class="num">${esc(`${reserveWord(effect.from ?? Infinity)} → ${reserveWord(effect.to ?? Infinity)}${at}`)}</p>` : "") +
        (rest ? `<p class="quiet small">${esc(cap(rest))}</p>` : "") +
        `</div>`
      );
    };
    const sizes = editedSizes(app, apply.edits);
    return (
      `<li data-key="change${i}"><div class="top"><p class="name">${esc(text)}</p>` +
      (apply.edits
        ? `<button type="button" class="btn${hits ? " plain anyway" : ""}" data-fix="${i}" data-key="fix${i}" ` +
          `aria-label="${esc(`Apply${hits ? " anyway" : ""}: ${text}, and test again`)}" data-tip="${app.state.stale ? RETEST : "Apply and test again"}"` +
          `${app.state.busy || app.state.stale ? ' aria-disabled="true"' : ""}>${hits ? "Apply anyway" : "Apply"}</button>`
        : "") +
      `</div>` +
      (hits ? `<p class="fails small">${esc(collisionText(apply.collides))}</p>` : "") +
      all.map(reason).join("") +
      (sizes ? `<p class="quiet small">${esc(sizes)}</p>` : "") +
      (!apply.edits && apply.manual ? `<p class="small">${esc(apply.manual)}</p>` : "") +
      (apply.remark ? `<p class="near small">${esc(apply.remark)}</p>` : "") + // the calculation only
      `</li>`
    );
  });
  const triedAny = report.changes.some((c) => c.reserve);
  return section(
    "changes",
    "Suggested changes",
    `<ul class="entries">${items.join("")}</ul>`,
    triedAny ? "Reserves tried with typical values" : "",
  );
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
  const tested = testedBeyondSetup(report);
  return section(
    "rests",
    "Inputs that matter most",
    (shown.length ? entries(shown) : "") +
      (!shown.length && report.ranking.length ? `<p>No single input moves the ranking measurably.</p>` : "") +
      (rest.length ? fold("rest", open, `${rest.length} other inputs`, entries(rest)) : "") +
      (tested.length ? fold("tested", open, "How it was tested", list(tested)) : ""),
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
  const checks = [
    ["stall", "A motor too weak, too slow or short of travel"],
    ["crush", "Parts that jam or run into each other"],
    ["wear", "Wear of bushes, slides and teeth"],
    ["overheat", "Heating from friction"],
    ["crack", "Cracking from repeated load"],
    ["bend", "Bending, breaking and buckling"],
  ];
  return (
    `<section class="answer" data-key="idle" aria-label="Before the test">` +
    `<div class="verdict"><div><h2>${count(design.bodies.length, "part")}, ${count(joints.length, "joint")}</h2>` +
    second(open.length ? "not tested yet" : testing ? "" : "ready to be tested", testing) +
    `</div></div><div class="gauge" data-key="gauge">` +
    `${gaugeHtml({ testing: testing ? { share: app.progress?.share } : null }, width)}</div></section>` +
    wantedHtml(state) +
    section("looks", "The test looks for",
      `<ul class="checks">${checks.map(([mark, text]) => `<li>${icon(mark)}${text}</li>`).join("")}</ul>`)
  );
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
    `<div class="scroll results" tabindex="-1"><div class="banners" aria-live="polite"></div>` +
    `<div class="report"></div><p class="said" role="status"></p></div>`;
  const banners = root.querySelector(".banners");
  const body = root.querySelector(".report");
  const said = root.querySelector(".said");
  const open = new Set();
  let showAll = false;
  let before = null; // the parts that ran into each other when a change was last applied
  let refocus = false;
  let applying = false;
  let about = null; // {ref, all}: the part, joint or gear pair the list is about

  const report = () => reportOf(app.state.result);

  function drawReport() {
    const r = report();
    if (!r) {
      morph(body, idleHtml(app, Math.max(208, (body.clientWidth || 392) - 32)));
      return;
    }
    const pair = paired(app.state);
    const diff = pair ? { ...changedSince(reportOf(pair.was.result), r), label: `Test ${pair.was.n}` } : null;
    morph(
      body,
      answerHtml(app, r, testingText(app.state), gaugeOf(r, pair)) +
        appliedHtml(just) +
        (stale || busy ? "" : beforeAfterHtml(beforeAfter(app.state.tests, result))) +
        compareHtml(app, r, pair, open) +
        checksHtml(r, app.state.selected, open, app, tied(headline(r).reason)) +
        tableHtml(app, r, diff, showAll, open, about) +
        keyHtml(r, open, !!pair) +
        missingHtml(app, r) +
        changesHtml(app, r) +
        inputsHtml(app, r, open) +
        limitsHtml(r, open) +
        notesHtml(r, open),
    );
    mark();
  }

  const drawn = new WeakMap(); // each report's number, so that its bricks come in once
  let tests = 0;
  let width = 0;

  function gaugeOf(report, pair) {
    if (!drawn.has(report)) drawn.set(report, ++tests);
    const { busy, stale } = app.state;
    width = body.clientWidth;
    return {
      width: width > 32 ? width - 32 : 360,
      input: {
        report: { ...report, not_assessed: unassessed(report) },
        key: drawn.get(report),
        stale: !!(stale || busy),
        testing: busy === "Testing" ? { share: app.progress?.share } : null,
        before: pair ? { report: reportOf(pair.was.result), label: `Test ${pair.was.n}` } : null,
      },
    };
  }

  function draw() {
    const { result, busy, stale } = app.state;
    morph(banners, bannerHtml(app, newOverlaps(app.state.overlaps, before), applying));
    body.classList.toggle("old", !!(busy || stale) && !!result);
    drawReport();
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
    for (const brick of body.querySelectorAll(".g-brick")) {
      brick.classList.toggle("lit", touches(hovered, brick.dataset.mode));
    }
    for (const line of body.querySelectorAll("[data-check]")) {
      line.classList.toggle("hovered", touches(hovered, line.dataset.check));
    }
    for (const row of body.querySelectorAll(".mode")) {
      const id = row.dataset.mode;
      const chosen = selected?.kind === "mode" && selected.name === id;
      row.classList.toggle("selected", chosen);
      // In a part's own list every row is related, so none is marked.
      row.classList.toggle("related", !chosen && !(about && !about.all) && touches(selected, id));
      row.classList.toggle("hovered", touches(hovered, id));
    }
  }

  /** Run something that takes away the button that was pressed, and keep the keyboard here. */
  function runFrom(start) {
    refocus = true;
    start();
  }

  root.addEventListener("change", (e) => {
    if (e.target.id !== "against") return;
    app.state.against = Number(e.target.value);
    drawReport();
  });

  root.addEventListener("click", (e) => {
    if (e.target.closest(".experiment")) return; // the page of an experiment has its own
    const at = (selector) => e.target.closest(selector);
    if (at("[data-fix]")) {
      if (app.state.busy) return;
      before = app.state.overlaps;
      const change = report().changes[Number(at("[data-fix]").dataset.fix)];
      if (app.state.stale) return;
      applying = true;
      runFrom(() => app.applyChange(change));
    } else if (at("[data-experiment]")) {
      openExperiment(app, root, report(), at("[data-experiment]").dataset.experiment);
    } else if (at("[data-undo]")) {
      root.firstElementChild.focus({ preventScroll: true });
      app.undo();
    } else if (at("[data-back]")) {
      if (app.state.busy) return;
      const n = Number(at("[data-back]").dataset.back);
      root.firstElementChild.focus({ preventScroll: true });
      if (app.backTo(n)) {
        app.say(app.state.stale ? `Back to test ${n}. The files have changed since, so run it again` : `Back to test ${n}`);
      }
    } else if (at("button[data-mode]")) {
      app.select({ kind: "mode", name: at("button[data-mode]").dataset.mode });
    } else if (at("[data-ask]")) {
      app.emit("ask", { path: at("[data-ask]").dataset.ask });
    } else if (at("[data-add]")) {
      app.emit("add");
    } else if (at("[data-run]")) {
      root.firstElementChild.focus({ preventScroll: true });
      runFrom(() => app.run());
    } else if (at("[data-which]")) {
      about.all = at("[data-which]").dataset.which === "all";
      showAll = false;
      drawReport();
    } else if (at("[data-more]")) {
      showAll = !showAll;
      drawReport();
    } else if (at("[data-goto]")) {
      const goto = at("[data-goto]").dataset.goto;
      if (goto === "unchecked") {
        open.add(goto);
        drawReport();
      }
      const to = body.querySelector(`[data-key="${goto}"]`);
      (to.querySelector("h3, summary") ?? to).focus({ preventScroll: true });
      reveal(to, true);
    } else if (at("[data-check]")) {
      const id = at("[data-check]").dataset.check;
      const same = app.state.selected?.kind === "mode" && app.state.selected.name === id;
      app.select(same ? null : { kind: "mode", name: id });
      const t = same ? null : moment(app.state.result.motion, report().works.checks.find((c) => c.id === id).at);
      if (t !== null) app.clock.set({ mode: "cycle", playing: false, t });
    } else if (at(".mode .line")) {
      const name = at(".mode").dataset.mode;
      const same = app.state.selected?.kind === "mode" && app.state.selected.name === name;
      // Closing a failure in a part's own list goes back to the part.
      app.select(same ? about?.ref ?? null : { kind: "mode", name });
    }
  });

  for (const [event, on] of [["pointerover", true], ["focusin", true], ["pointerout", false], ["focusout", false]]) {
    root.addEventListener(event, (e) => {
      const brick = e.target.closest?.(".g-brick");
      if (brick) return app.hover(on ? { kind: "mode", name: brick.dataset.mode } : null);
      const line = e.target.closest?.(".mode .line, [data-check]");
      if (!line || line.contains(e.relatedTarget)) return;
      const name = line.dataset.check ?? line.parentElement.dataset.mode;
      app.hover(on ? { kind: "mode", name } : null);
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
    draw();
    if (!what?.ran) return;
    root.firstElementChild.scrollTop = 0;
    said.textContent = report() ? `Test finished. ${headline(report()).title}` : "";
    const lost = document.activeElement === document.body || root.contains(document.activeElement);
    if (refocus && lost) body.querySelector(".answer")?.focus({ preventScroll: true });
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
  app.on("progress", drawReport);
  new ResizeObserver(() => body.clientWidth !== width && drawReport()).observe(body);
  app.on("view", draw);
  app.on("loadcase", draw);
  app.on("design", (what) => {
    if (what?.fresh) before = about = null;
    draw();
  });
  app.on("error", draw);
  app.on("hover", mark);
  app.on("select", () => {
    const chosen = app.state.selected;
    const r = report();
    const there = (ref) => r?.ranking.filter((x) => isAbout(x, ref, app.state.design, app.state.result.places)) ?? [];
    if (chosen && ["body", "joint", "gear"].includes(chosen.kind)) {
      if (about?.ref.name !== chosen.name) showAll = false;
      about = { ref: chosen, all: about?.ref.name === chosen.name && about.all };
    } else if (chosen?.kind !== "mode" || (about && !there(about.ref).some((x) => x.mode === chosen.name))) {
      about = null;
    }
    const listed = about && !about.all ? there(about.ref) : r?.ranking ?? [];
    if (chosen?.kind === "mode" && listed.findIndex((x) => x.mode === chosen.name) >= SHOWN) showAll = true;
    drawReport();
    const line = body.querySelector(".mode.selected .line");
    if (line) reveal(line);
  });
  draw();
}
