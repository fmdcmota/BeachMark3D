// The right side after a test: the answer, the table of failures, what could not be assessed,
// what to change and what it all rests on.

import { reserveAt, reserveBar, RESERVE_MAX } from "./charts.js";
import { morph, reveal } from "./dom.js";
import { joinPath, quotePath } from "./setup.js";
import { cap, duration, esc, nice, percent, prose, quantity, times } from "./text.js";
import { riskLevel, stateClass } from "./theme.js";

const SHOWN = 8;

/** A failure as it is called everywhere: "Crank pin overheats", "Rod cracks from fatigue". */
export function modeName(row) {
  if (row.mode === "drive.stall") return cap(row.title);
  const place = nice(row.where).split(" ");
  const what = row.title.replace(/^bearing surface /, "").split(" ");
  // The words that end the place and also begin the failure are said once.
  let same = Math.min(place.length, what.length);
  const end = (n) => place.slice(-n).join(" ").toLowerCase();
  while (same && end(same) !== what.slice(0, same).join(" ").toLowerCase()) same -= 1;
  return cap([...place, ...what.slice(same)].join(" "));
}

const CONFIDENCE = {
  clear: "The samples largely agree on this answer.",
  leaning: "One answer is ahead, but a fair share of samples disagree.",
  "too close to call": "The samples are split. Treat this as open.",
  "nominal values only": "One calculation with typical values, so no spread is known.",
};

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
  if (mode.endsWith(".hub_split")) {
    return `has a strength ${many} times the stress from pressing it on`;
  }
  return `could take ${many} times the load`;
}

function missingLine(count) {
  if (!count) return "";
  if (count === 1) return "1 thing could not be assessed. It could fail earlier.";
  return `${count} things could not be assessed. One of them could fail earlier.`;
}

const lower = (text) => (/^.[A-Z0-9]/.test(text) ? text : text.charAt(0).toLowerCase() + text.slice(1));
const brief = (row) => modeName(row).replace(/ past its limit$/, "");

/** Two failures in one breath: the place is not repeated when they share it. */
function either(a, b) {
  const place = `${cap(nice(a.where))} `;
  const first = brief(a);
  const second = brief(b);
  const shared = a.where === b.where && first.startsWith(place) && second.startsWith(place);
  return `${first} or ${shared ? second.slice(place.length) : lower(second)}`;
}

/**
 * The answer in plain words. Follows the branches of the ranking, and claims no more.
 * `title` is the one sentence, and `hot` the part of it that names what fails.
 */
export function headline(report) {
  const [top, second] = report.ranking;
  const out = {
    confidence: report.confidence,
    meaning: CONFIDENCE[report.confidence] ?? "",
    missing: missingLine(report.not_assessed.length),
    disclaimer: report.disclaimer,
    hot: "",
    detail: "",
    share: "",
  };
  if (!top) return { ...out, tone: "unknown", title: "Nothing could be assessed" };
  const wanted = report.life_wanted.value;
  const survive = report.survive_share;
  const nominal = report.confidence === "nominal values only";
  const life = duration(wanted);
  out.share = nominal
    ? `With typical values, ${survive > 0.5 ? "nothing" : "something"} fails within ${life}.`
    : `Something fails within ${life} in ${percent(1 - survive)} of samples.`;
  const failing = survive <= 0.5;
  const open = !nominal && Math.max(survive, 1 - survive) < 0.65;
  if (!failing && !open) {
    const calm = report.not_assessed.length ? "neutral" : "ok";
    return {
      ...out,
      tone: riskLevel(top.reserve.median) === "ok" ? calm : "warn",
      title: `Nothing assessed is likely to fail within ${life}`,
      detail: `Nearest its limit: ${modeName(top)}, which ${margin(top)}.`,
    };
  }
  const close = second !== undefined && top.lead_share < 0.45;
  const hot = close ? either(top, second) : brief(top);
  const time = close ? "" : firstTime(report.first_after, nominal);
  const then = time ? `, ${time}` : "";
  let title = `${hot} first${then}`;
  if (open) {
    title = failing
      ? `It could go either way. Likeliest first, if anything fails: ${hot}${then}`
      : `It could go either way. Nearest its limit: ${hot}`;
  }
  return { ...out, tone: open ? "warn" : "bad", title, hot };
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
  return { first, moved, gone: before.ranking.filter((r) => !present.has(r.mode)) };
}

/** The load case field a "give" text points at, or null when it names none. */
export function askPath(need) {
  const found = /^\[?([a-z][\w-]*(?:\.[\w-]+)+)\]?(?=$|\s)/i.exec(need);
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

const WORDS = {
  "duty.ambient": "Room temperature",
  "duty.life": "Running time wanted",
  "drive.effort": "Motor torque or force",
  "drive.motor_torque": "Motor torque",
  "drive.motor_force": "Motor force",
};
const SHORT = { d: "diameter", h: "cooling coefficient", max_temp: "highest temperature" };

/** An input or a size as a person would say it: "PLA on PLA, wear rate". */
export function inputName(key) {
  if (WORDS[key]) return WORDS[key];
  if (key.startsWith("load.")) return cap(nice(key.slice(5)));
  const dot = key.lastIndexOf(".");
  if (dot < 0) return cap(nice(key));
  const name = key.slice(dot + 1);
  return `${cap(nice(key.slice(0, dot)))}, ${SHORT[name] ?? nice(name)}`;
}

function changeText(c) {
  const what = inputName(c.parameter).replace(",", "");
  if (c.to === null) return `${cap(c.change)} ${lower(what)}`;
  const from = c.from === null ? "" : ` ${quantity(c.from)}`;
  return `${what}${from} to ${quantity(c.to, c.unit)}`;
}

/** A number and its unit stay on one line. */
const tied = (text) => esc(text).replace(/(\d) (h|min|s)\b/g, "$1&nbsp;$2");

const link = (attr, value, text) =>
  `<button type="button" class="link" data-${attr}="${esc(value)}" data-key="${esc(`${attr}-${value}`)}">` +
  `${esc(text)}</button>`;

function fold(key, open, summary, body) {
  return (
    `<details data-key="${key}" data-details="${key}"${open.has(key) ? " open" : ""}>` +
    `<summary data-key="sum-${key}">${esc(summary)}</summary>${body}</details>`
  );
}

const section = (key, title, body, note = "") =>
  `<section class="part" data-key="${key}" aria-label="${esc(title)}">` +
  `<h3 tabindex="-1">${esc(title)}${note ? ` <span class="quiet small">${esc(note)}</span>` : ""}</h3>` +
  `${body}</section>`;

function answerHtml(h) {
  const tone = { bad: "fails", warn: "near" }[h.tone] ?? "";
  const [before, after] = h.hot ? h.title.split(h.hot) : [h.title, ""];
  const hot = h.hot ? `<span class="${tone}">${esc(h.hot)}</span>` : "";
  const cut = h.missing.indexOf(".");
  return (
    `<section class="answer" data-key="answer" aria-label="Answer">` +
    `<h2>${tied(before)}${hot}${tied(after)}</h2>` +
    (h.detail ? `<p>${esc(h.detail)}</p>` : "") +
    (h.share ? `<p>${esc(h.meaning)}</p>` : "") +
    (h.missing
      ? `<p>${link("goto", "unassessed", h.missing.slice(0, cut))}${esc(h.missing.slice(cut))}</p>`
      : "") +
    (h.share ? `<p class="num">${esc(h.share)}</p>` : "") +
    `<p class="quiet small">${esc(h.disclaimer)}</p></section>`
  );
}

function sinceHtml(diff) {
  const { first, moved, gone } = diff;
  const name = (row) => (row ? `${brief(row)} first` : "nothing ranked");
  const line = first.changed
    ? `Before: ${name(first.was)}. Now: ${name(first.now)}.`
    : `Still first: ${first.now ? brief(first.now) : "nothing"}.`;
  const count = moved.size;
  const shift = count
    ? `${count} reserve${count > 1 ? "s" : ""} moved by more than 5%.`
    : "No reserve moved by more than 5%.";
  const lost = gone.length ? ` No longer listed: ${gone.map(modeName).join(", ")}.` : "";
  return `<p class="since num" data-key="since">${esc(`${line} ${shift}${lost}`)}</p>`;
}

/** An input's value with its unit, its range, and whether it was assumed. */
function valueHtml(input) {
  const ranged = input.low !== null || input.high !== null;
  const range = ranged
    ? ` <span class="quiet">(${esc(quantity(input.low ?? input.value))} to ` +
      `${esc(quantity(input.high ?? input.value))})</span>`
    : "";
  const guess = input.assumed ? ' <span class="quiet">assumed</span>' : "";
  return `${esc(quantity(input.value, input.unit))}${range}${guess}`;
}

function nameHtml(app, key) {
  const path = fieldPath(key, app.state.loadcase, app.state.design);
  return path ? link("ask", path, inputName(key)) : esc(inputName(key));
}

function pairs(rows) {
  return (
    `<table class="pairs"><tbody>` +
    rows.map(([a, b]) => `<tr><th scope="row">${a}</th><td class="num">${b}</td></tr>`).join("") +
    `</tbody></table>`
  );
}

const list = (items) => `<ul>${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;

function detailHtml(app, report, row, was) {
  const mode = report.modes.find((m) => m.mode === row.mode);
  const inputs = new Map(report.inputs.map((i) => [i.key, i]));
  const used = (mode?.inputs ?? [])
    .map((key) => inputs.get(key))
    .filter(Boolean)
    .sort((a, b) => b.shift - a.shift || b.assumed - a.assumed);
  const most = used.filter((i) => i.has_effect).slice(0, 2);
  const bound = (k) => (row.reserve.unlimited[k] ? "no limit" : times(row.reserve[k]));
  const wanted = report.life_wanted.value;
  const adds = row.part !== row.where && row.mode !== "drive.stall";
  const figures = Object.entries(mode?.figures ?? {}).map(([k, v]) => [
    esc(cap(k)),
    esc(quantity(v.value, v.unit)),
  ]);
  return (
    (adds ? `<p>${esc(cap(nice(row.part)))} at ${esc(nice(row.where))}.</p>` : "") +
    `<p class="num">Reserve ${esc(bound("median"))}, 5 to 95% range ${esc(bound("low"))} to ` +
    `${esc(bound("high"))}. Fails within ${esc(duration(wanted))} in ${percent(row.fail_share)} ` +
    `of samples. Running time: ${esc(timeText(row.life, wanted))}.` +
    (was ? ` Reserve in the test before: ${esc(times(was.was))}.` : "") +
    `</p>` +
    (report.changes.some((c) => c.mode === row.mode)
      ? `<p>${link("goto", "changes", "See what to change")}</p>`
      : "") +
    (mode ? `<h4>How it is calculated</h4><p>${esc(cap(prose(mode.method)))}</p>` : "") +
    (figures.length ? pairs(figures) : "") +
    (mode?.limits.length ? `<h4>Limits of the method</h4>${list(mode.limits.map(prose))}` : "") +
    (used.length
      ? `<h4>Inputs</h4>` +
        (most.length
          ? `<p>Depends most on: ${most.map((i) => esc(inputName(i.key))).join("; ")}.</p>`
          : "") +
        pairs(used.map((i) => [nameHtml(app, i.key), valueHtml(i)]))
      : "")
  );
}

/** The line under a failure's name: how often it leads, how often it fails, and by when. */
export function rowFacts(report, row) {
  const leads = report.survive_share <= 0.5 ? "first in" : "nearest in";
  const facts = [`${leads} ${percent(row.lead_share)}`, `fails in ${percent(row.fail_share)}`];
  if (row.fail_share < 0.5) return facts;
  // Not the time in the headline, which is that of the samples where it comes first.
  const { median } = row.life;
  return [...facts, median === 0 ? "half on the first cycle" : `half by ${duration(median)}`];
}

function rowHtml(app, report, row, diff) {
  const reserve = row.reserve.unlimited.median ? null : row.reserve.median;
  const value = reserve === null ? "no limit" : times(reserve);
  const was = diff?.moved.get(row.mode);
  const chosen = app.state.selected;
  const open = chosen?.kind === "mode" && chosen.name === row.mode;
  const facts = rowFacts(report, row);
  return (
    `<div class="mode${was ? " moved" : ""}" role="rowgroup" data-key="${esc(row.mode)}" data-mode="${esc(row.mode)}">` +
    `<div class="line" role="row">` +
    `<span class="rank num" role="cell">${row.rank}</span>` +
    `<span class="cells" role="cell">` +
    `<button type="button" class="name" aria-expanded="${open}" data-key="${esc(row.mode)}">` +
    `${esc(modeName(row))}</button>` +
    `<span class="facts quiet small num">${facts.map((f) => `<span>${esc(f)}</span>`).join(", ")}</span>` +
    `</span><span class="cells" role="cell">` +
    `<span class="reserve num">` +
    (was ? `<span class="quiet small">was ${esc(times(was.was))}</span> ` : "") +
    `<span class="${stateClass(reserve)}">${esc(value)}</span></span>` +
    reserveBar(row.reserve, riskLevel(reserve), was?.was) +
    `</span></div>` +
    (open
      ? `<div class="detail" role="row"><div role="cell" aria-colspan="3">` +
        `${detailHtml(app, report, row, was)}</div></div>`
      : "") +
    `</div>`
  );
}

function tableHtml(app, report, diff, showAll) {
  if (!report.ranking.length) return "";
  const mostly = report.survive_share <= 0.5 ? "fails first" : "is nearest to failing";
  const tick = (v) => `<span style="left:${reserveAt(v) * 100}%">${v}</span>`;
  const rows = showAll ? report.ranking : report.ranking.slice(0, SHOWN);
  const all = report.ranking.length;
  return section(
    "table",
    "What can fail",
    `<div class="table" role="table" aria-label="What can fail">` +
      `<div class="line head quiet small" role="row">` +
      `<span role="columnheader">#</span>` +
      `<span role="columnheader">Failure</span>` +
      `<span class="axis" role="columnheader" title="How many times larger the loads could be">` +
      `Reserve<span class="ticks num" aria-hidden="true">${tick(0.1)}${tick(1)}${tick(10)}</span>` +
      `</span></div>` +
      rows.map((row) => rowHtml(app, report, row, diff)).join("") +
      `</div>` +
      (all > SHOWN
        ? `<p data-key="more">${link("more", "", showAll ? `Show the first ${SHOWN}` : `Show all ${all}`)}</p>`
        : ""),
    `sorted by how often each ${mostly}`,
  );
}

function meaningsHtml(report, open) {
  const lasts = report.survive_share > 0.5;
  const terms = [
    lasts
      ? ["Nearest in", "of the samples with no failure, the share in which this one is nearest to failing"]
      : ["First in", "of the samples with a failure, the share in which this one comes first"],
    ["Fails in", "share of samples in which it fails within the wanted life"],
    ["Half by", "running time by which half of the samples have failed in this way"],
    ["Reserve", "how many times larger the loads could be before it fails within the wanted life. Below 1 it fails"],
    ["Time at the top", "median of only those samples in which that failure comes first"],
    ["Bar", "the line is the 5 to 95% range, the tick is the median and the upright line is 1×"],
  ];
  return fold(
    "meanings",
    open,
    "What these numbers mean",
    `<dl>${terms.map(([t, d]) => `<dt>${t}</dt><dd>${d}</dd>`).join("")}</dl>`,
  );
}

function missingHtml(app, report) {
  if (!report.not_assessed.length) return "";
  const give = (need) => {
    const path = askPath(need);
    if (!path) return esc(cap(need));
    const field = fieldPath(path, app.state.loadcase, app.state.design) ?? path;
    const joint = /^joint\.([\w-]+)$/.exec(path);
    const text = joint ? `Type and sizes of the ${nice(joint[1])} joint` : inputName(path);
    return link("ask", field, text);
  };
  const items = report.not_assessed.map((n) => {
    const place = nice(n.where);
    const said = n.where === "bodies" || n.title.includes(place.replace(/s$/, ""));
    const name = said ? cap(n.title) : `${cap(place)}: ${n.title}`;
    return (
      `<li><p class="row"><strong class="grow">${esc(name)}</strong>` +
      `<span class="unknown">not assessed</span></p>` +
      `<p class="quiet">${esc(cap(nice(prose(n.reason))))}.</p>` +
      (n.needs.length ? `<p>Enter: ${n.needs.map(give).join("; ")}</p>` : "") +
      `</li>`
    );
  });
  return section(
    "unassessed",
    "Could not be assessed",
    `<p>None of these has passed.</p><ul class="entries">${items.join("")}</ul>`,
  );
}

function changesHtml(app, report) {
  if (!report.changes.length) return "";
  const names = new Map(report.ranking.map((r) => [r.mode, modeName(r)]));
  const items = report.changes.map((c, i) => {
    const text = changeText(c);
    return (
      `<li data-key="change${i}"><p class="row"><strong class="grow">${esc(text)}</strong>` +
      (c.edits
        ? `<button type="button" class="btn" data-fix="${i}" data-key="fix${i}" ` +
          `aria-label="${esc(`Apply: ${text}, and test again`)}" title="Apply and test again"` +
          `${app.state.busy ? " disabled" : ""}>Apply</button>`
        : "") +
      `</p><p class="quiet">${esc(names.get(c.mode) ?? "")}. ${esc(cap(prose(c.why).replace(/\.$/, "")))}. ${esc(prose(c.result))}</p>` +
      (!c.edits && c.manual ? `<p>${esc(c.manual)}</p>` : "") +
      `</li>`
    );
  });
  return section("changes", "What to change", `<ul class="entries">${items.join("")}</ul>`);
}

function restsHtml(app, report, open) {
  const names = new Map(report.ranking.map((r) => [r.mode, brief(r)]));
  const first = report.survive_share <= 0.5 ? "first" : "nearest";
  const effect = (i, end) =>
    `${cap(end)}: ${names.get(i[`leads_if_${end}`]) ?? "nothing"} ${first}, ` +
    `${percent(i[`fails_if_${end}`])} fail.`;
  const table = (items) =>
    `<table class="pairs rests"><tbody>` +
    items
      .map(
        (i) =>
          `<tr><th scope="row">${nameHtml(app, i.key)}</th><td class="num">${valueHtml(i)}</td></tr>` +
          `<tr class="about"><td colspan="2" class="quiet small">` +
          (i.has_effect ? `<p>${esc(effect(i, "low"))} ${esc(effect(i, "high"))}</p>` : "") +
          `<p>${esc(cap(i.from.replace(/\bdegC\b/g, "°C")))}${i.note ? `, ${esc(i.note)}` : ""}</p></td></tr>`,
      )
      .join("") +
    `</tbody></table>`;
  const matters = report.inputs.filter((i) => i.has_effect);
  const rest = report.inputs.filter((i) => !i.has_effect);
  return section(
    "rests",
    "What this rests on",
    (matters.length
      ? table(matters)
      : `<p>No single input moves the ranking measurably.</p>`) +
      (rest.length
        ? fold("rest", open, `${rest.length} inputs without a measurable effect`, table(rest))
        : ""),
    matters.length ? "those that change the answer most come first" : "",
  );
}

function limitsHtml(report, open) {
  const limits = [...new Set(report.modes.flatMap((m) => m.limits))];
  if (!limits.length) return "";
  return section(
    "limits",
    "Limits of the method",
    fold("limits", open, `${limits.length} limits of the checks used here`, list(limits.map(prose))),
  );
}

function notesHtml(report, open) {
  const { joints = [], drive, notes = [], gaps = [] } = report.loads ?? {};
  const all = [
    ...joints.filter((j) => j.note).map((j) => `${cap(nice(j.joint))}: ${j.note}`),
    ...(drive?.jams ? ["Friction locks the mechanism during the cycle."] : []),
    ...(!drive?.jams && drive?.jam_share
      ? [`Friction locks the mechanism in ${percent(drive.jam_share)} of samples.`]
      : []),
    ...notes.map((n) => cap(nice(prose(n)))),
    ...gaps.map((g) => `${cap(nice(g.where))}: ${nice(prose(g.reason))}. ${prose(g.effect)}`),
  ];
  if (!all.length) return "";
  const body = list(all);
  return section(
    "notes",
    "Notes on the design",
    all.length > 3 ? fold("notes", open, `${all.length} notes`, body) : body,
  );
}

function bannerHtml(state) {
  const failed = state.error ?? (state.result?.ok === false ? state.result : null);
  if (state.busy) {
    const what = typeof state.busy === "string" ? state.busy : (state.busy.text ?? "Testing");
    const long = what === "Testing" ? ". This can take up to a minute." : "";
    return `<p role="status">${esc(what)}${long}</p>`;
  }
  if (failed) {
    const text = typeof failed === "string" ? failed : failed.error;
    const problems = state.problems ?? failed.problems ?? [];
    return (
      `<div role="alert"><p class="fails">` +
      (state.errorIn === "test" ? "The test did not run. " : "") +
      `${esc(text)}</p>${problems.length ? list(problems) : ""}` +
      (state.result && state.stale ? "<p>The results below are from an earlier setup.</p>" : "") +
      `</div>`
    );
  }
  if (state.stale && state.result) {
    return (
      `<p role="status">The setup has changed since this test. ` +
      `<button type="button" class="link" data-run data-key="run">Run again</button></p>`
    );
  }
  return "";
}

const reportOf = (result) => result?.report ?? (result?.ranking ? result : null);

export function mount(root, app) {
  root.innerHTML =
    `<div class="scroll results" tabindex="-1"><div class="banners" aria-live="polite"></div>` +
    `<div class="report"></div><p class="said" role="status"></p></div>`;
  const banners = root.querySelector(".banners");
  const body = root.querySelector(".report");
  const said = root.querySelector(".said");
  const open = new Set();
  let showAll = false;

  const report = () => reportOf(app.state.result);

  function drawReport() {
    const r = report();
    if (!r) {
      morph(body, app.state.busy ? "" : '<p class="quiet idle">No test yet</p>');
      return;
    }
    const before = reportOf(app.state.before);
    const diff = before && before !== r ? changedSince(before, r) : null;
    morph(
      body,
      answerHtml(headline(r)) +
        (diff ? sinceHtml(diff) : "") +
        tableHtml(app, r, diff, showAll) +
        (r.ranking.length ? meaningsHtml(r, open) : "") +
        missingHtml(app, r) +
        changesHtml(app, r) +
        restsHtml(app, r, open) +
        limitsHtml(r, open) +
        notesHtml(r, open),
    );
    mark();
  }

  function draw() {
    const { result, busy, stale } = app.state;
    morph(banners, bannerHtml(app.state));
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
    for (const row of body.querySelectorAll(".mode")) {
      const id = row.dataset.mode;
      const chosen = selected?.kind === "mode" && selected.name === id;
      row.classList.toggle("selected", chosen);
      row.classList.toggle("related", !chosen && touches(selected, id));
      row.classList.toggle("hovered", touches(hovered, id));
    }
  }

  root.addEventListener("click", (e) => {
    const at = (selector) => e.target.closest(selector);
    if (at("[data-fix]")) {
      app.applyChange(report().changes[Number(at("[data-fix]").dataset.fix)]);
    } else if (at("[data-ask]")) {
      app.emit("ask", { path: at("[data-ask]").dataset.ask });
    } else if (at("[data-run]")) {
      app.run();
    } else if (at("[data-more]")) {
      showAll = !showAll;
      drawReport();
    } else if (at("[data-goto]")) {
      const to = body.querySelector(`[data-key="${at("[data-goto]").dataset.goto}"] h3`);
      to.focus({ preventScroll: true });
      reveal(to.parentElement, true);
    } else if (at(".mode .line")) {
      const name = at(".mode").dataset.mode;
      const same = app.state.selected?.kind === "mode" && app.state.selected.name === name;
      app.select(same ? null : { kind: "mode", name });
    }
  });

  for (const [event, on] of [["pointerover", true], ["focusin", true], ["pointerout", false], ["focusout", false]]) {
    root.addEventListener(event, (e) => {
      const line = e.target.closest?.(".mode .line");
      if (!line || line.contains(e.relatedTarget)) return;
      app.hover(on ? { kind: "mode", name: line.parentElement.dataset.mode } : null);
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
    draw();
    if (!what?.ran) return;
    root.firstElementChild.scrollTop = 0;
    said.textContent = report() ? `Test finished. ${headline(report()).title}` : "";
  });
  app.on("busy", draw);
  app.on("view", draw);
  app.on("loadcase", draw);
  app.on("design", draw);
  app.on("error", draw);
  app.on("hover", mark);
  app.on("select", () => {
    const chosen = app.state.selected;
    const at = report()?.ranking.findIndex((x) => x.mode === chosen?.name);
    if (chosen?.kind === "mode" && at >= SHOWN) showAll = true;
    drawReport();
    const line = body.querySelector(".mode.selected .line");
    if (line) reveal(line);
  });
  draw();
}
