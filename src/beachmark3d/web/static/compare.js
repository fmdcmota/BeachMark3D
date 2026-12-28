// What differs between two tests of one design. Pure, on the two reports.

import { cap, duration, nice, percent, times } from "./text.js";

/** What a test is called: the name it was given, else its number. */
export const testName = (test) => test.name || `Test ${test.n}`;

/** The time of day of a test, "21:04". */
export const clock = (at) => new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

const reserveOf = (row) => (row.reserve.unlimited?.median ? Infinity : row.reserve.median);
const reserve = (row) => (Number.isFinite(reserveOf(row)) ? times(reserveOf(row)) : "no limit");
const key = (n) => `${n.where}\n${n.title}`;

/**
 * What was not assessed, and the only place that says how much that is: the answer, the tabs, the
 * tree, the messages and the list of tests all count this, and the written report lists the same.
 * What "Does it work?" shows as not checked is part of it.
 */
export const unassessed = (report) => report?.not_assessed ?? [];

/** Whether two tests looked at the same things: nothing was not assessed in only one of them, and
 *  every failure that happened in the first is listed in the second. */
export function sameChecks(was, now) {
  const only = (a, b) => {
    const also = new Set(b.not_assessed.map(key));
    return a.not_assessed.some((n) => !also.has(key(n)));
  };
  const listed = new Set(now.ranking.map((r) => r.mode));
  return !only(was, now) && !only(now, was) && !was.ranking.some((r) => r.fail_share >= 0.05 && !listed.has(r.mode));
}

const WORKS = { yes: "yes", barely: "only just", no: "no", unknown: "can't say" };
const RANK = { yes: 0, barely: 1, no: 2 };

/** Worse or better from 3 points of the share that fails; less is the noise of sampling. */
function verdict(was, now) {
  if (Math.abs(now - was) < 0.03 - 1e-9) return { word: "about the same", tone: "quiet" };
  return now > was ? { word: "worse", tone: "fails" } : { word: "better", tone: "" };
}

/** The figures that a person found by experiment, each as "PLA on steel, mu". */
const found = (test) => (test.loadcase?.pair ?? []).flatMap((e) =>
  ["mu", "static_friction", "wear_rate"].filter((k) => e[k]).map((k) => `${e.a} on ${e.b}, ${k}`));

/**
 * What a person's own readings did between two tests, {word, note}, or null where they are the same
 * in both. The machine is no better and no worse for them: it is only known better. `changed` is
 * all that differs, as words, where the readings are one.
 */
export function readings(was, now, changed = []) {
  if (JSON.stringify(was.loadcase?.pair ?? []) === JSON.stringify(now.loadcase?.pair ?? [])) return null;
  if (changed.length > 1) {
    return { word: "", note: "Your own readings differ between the two as well, so what moved is not of the change alone" };
  }
  const [a, b] = [new Set(found(was)), new Set(found(now))];
  const less = [...a].some((f) => !b.has(f));
  const word = less ? ([...b].some((f) => !a.has(f)) ? "other readings" : "known less") : a.size === b.size ? "other readings" : "known better";
  return { word, note: "The machine is the same in both. Only what is known of it differs" };
}

/** The rows of the table: {label, was, now, word, tone}. `known` is what readings() says. */
function rows(was, now, known) {
  const out = [];
  const add = (label, a, b, more = {}) => out.push({ label, was: a, now: b, word: "", tone: "", ...more });
  const [a, b] = [was.works?.state, now.works?.state];
  if (a !== b && a && b) {
    const known = a in RANK && b in RANK;
    const more = known ? { word: RANK[b] > RANK[a] ? "worse" : "better", tone: RANK[b] > RANK[a] ? "fails" : "" } : {};
    add("Works", WORKS[a], WORKS[b], more);
  }
  const lives = [was, now].map((r) => r.life_wanted.value);
  if (was.survive_share !== null && now.survive_share !== null) {
    const [x, y] = [was, now].map((r) => 1 - r.survive_share);
    const life = lives[0] === lives[1] ? duration(lives[1]) : "the wanted life";
    add(`Fail within ${life}`, percent(x), percent(y), verdict(x, y));
  }
  const [p, q] = [was.ranking[0], now.ranking[0]];
  if (p && q) {
    const label = (now.survive_share ?? 1) <= 0.5 ? "First to fail" : "Nearest its limit";
    if (p.mode === q.mode) add(label, nice(q.name), "the same", { wide: true });
    else add(label, nice(p.name), nice(q.name), { names: true });
    add("Its reserve", reserve(p), reserve(q));
    const time = (r) => {
      const t = r.first_after;
      return t && !t.never?.median && t.median !== null ? duration(t.median) : "";
    };
    if (time(was) || time(now)) add("Typically after", time(was) || "-", time(now) || "-");
  }
  const [m, n] = [was, now].map((r) => unassessed(r).length);
  if (m !== n) add("Not assessed", String(m), String(n));
  if (known) for (const row of out) if (row.tone === "fails" || row.word === "better") Object.assign(row, { word: known.word, tone: "quiet" });
  // A check that dropped out is not an improvement.
  if (!sameChecks(was, now)) {
    for (const row of out) if (row.word && row.word !== "worse") Object.assign(row, { word: "not the same checks", tone: "quiet" });
  }
  return out;
}

/** At most three failures whose share moved by 5 points or whose reserve by a fifth, most first. */
function moved(was, now) {
  const old = new Map(was.ranking.map((r) => [r.mode, r]));
  const present = new Set(now.ranking.map((r) => r.mode));
  const out = [];
  for (const row of now.ranking) {
    const before = old.get(row.mode);
    if (!before) {
      if (row.fail_share >= 0.05) out.push({ mode: row.mode, name: nice(row.name), text: `new, ${percent(row.fail_share)} fail`, size: row.fail_share });
      continue;
    }
    const share = Math.abs(row.fail_share - before.fail_share);
    const [a, b] = [reserveOf(before), reserveOf(row)];
    const factor = a === b ? 0 : Math.abs(b - a) / a;
    // Above ten times the load, a change of reserve is of no account.
    const counts = Math.min(a, b) < 10 && factor >= 0.2;
    if (share < 0.05 && !counts) continue;
    const text = [
      share >= 0.005 ? `${percent(before.fail_share)} → ${percent(row.fail_share)} fail` : "",
      reserve(before) === reserve(row) ? "" : `${reserve(before)} → ${reserve(row)}`,
    ].filter(Boolean).join(", ");
    out.push({ mode: row.mode, name: nice(row.name), text, size: share + Math.min(factor, 1) / 4 });
  }
  for (const row of was.ranking) {
    if (!present.has(row.mode) && row.fail_share >= 0.05) {
      out.push({ mode: null, name: nice(row.name), text: "no longer listed", size: row.fail_share });
    }
  }
  return out.sort((x, y) => y.size - x.size).slice(0, 3);
}

/** `note` says where the two were not asked the same question, and `known` is what readings() says. */
export function compare(was, now, label, known = null) {
  const notes = known ? [known.note] : [];
  if (was.life_wanted.value !== now.life_wanted.value) {
    notes.push(`${label} asked for ${duration(was.life_wanted.value)}, this one for ${duration(now.life_wanted.value)}`);
  }
  if (was.samples !== now.samples) {
    notes.push(`${label} took ${was.samples} samples, this one ${now.samples}`);
  }
  return { rows: rows(was, now, known), moved: moved(was, now), note: notes.map(cap).join(". ") };
}
