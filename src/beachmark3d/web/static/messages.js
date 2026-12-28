// The messages: what the program assumed, could not read, or found on the way, in one list. It
// gathers what the design, the setup and the newest test already say, and adds nothing to it.

import { copyText } from "./clipboard.js";
import { andList } from "./notices.js";
import { morph, reveal } from "./dom.js";
import { icon } from "./icons.js";
import { openMenu } from "./menus.js";
import { unassessed } from "./compare.js";
import { askPath, fieldPath, inputName } from "./results.js";
import { getPath, gravitySummary, joinPath, KINDS as FITS, said } from "./setup-fields.js";
import { cap, esc, nice, percent, prose, quantity } from "./text.js";
import { fieldName, problemList } from "./words.js";

/** The kinds, the most pressing first: [name, icon, what it is]. */
export const KINDS = {
  problem: ["To put right", "warning", "Stands in the way of a test, or of a part of it"],
  found: ["Found", "info", "Seen in the design or in the test"],
  unread: ["Not read", "open", "Could not be read or drawn from the files as they are"],
  unassessed: ["Not assessed", "question", "Not looked at. It could fail first"],
  assumed: ["Assumed", "", "Taken by the program, because nothing was given"],
};

const plain = (text) => prose(nice(text)).replace(/\bdegC\b/g, "°C").replace(/\.$/, "");
const lower = (text) => text.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase());
const escaped = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Names in a sentence, with copies together: "ring mount and planet pin 1, 2 and 3". */
function folded(names) {
  const found = new Map();
  for (const name of names) {
    const [, stem, number] = /^(.*?)(?: (\d+))?$/.exec(lower(name));
    if (!found.has(stem)) found.set(stem, []);
    if (number) found.get(stem).push(number);
  }
  return andList([...found].map(([stem, numbers]) => (numbers.length ? `${stem} ${andList(numbers)}` : stem)));
}

/** What is said of the same thing at several places, as one: [[item, ...], ...]. */
function together(items, keyOf) {
  const found = new Map();
  for (const item of items) {
    const key = keyOf(item);
    if (!found.has(key)) found.set(key, []);
    found.get(key).push(item);
  }
  return [...found.values()];
}

/**
 * Every message: {kind, text, more, place, test}. `text` is one sentence, `more` the source behind it,
 * `place` is {words, ref | path | run}: a part, joint or gear pair, a field of the setup, or a command,
 * and null where there is no place. `test` is true for what the newest test says,
 * and `many` is how many it stands for.
 */
export function messagesOf(app) {
  const { state } = app;
  const { design, loadcase = {}, schema, result, notes = [], typed = new Set(), overlaps = [] } = state;
  if (!design) return [];
  const { bodies = [], joints = [], meshes = [], gaps = [], missing = [] } = design;
  const report = result?.report;
  const things = [...bodies.map((b) => ["body", b.name]), ...joints.map((j) => ["joint", j.name]), ...meshes.map((m) => ["mesh", m.name])];
  const out = [];
  /** `exact`: the text holds a file name or the like, which is not to be written in another way. */
  const say = (kind, text, place = null, { more = "", test = false, minor = false, exact = false, many = 1 } = {}) =>
    out.push({ kind, text: cap(exact ? text.replace(/\.$/, "") : plain(text)), place, more: more && cap(plain(more)), test, minor, many });

  // ---- Where something is ----

  const named = (kind, name) => app.named?.({ kind, name }) ?? cap(nice(name));
  const at = (name, words) => {
    const [kind] = things.find(([, n]) => n === name) ?? [];
    return kind ? { ref: { kind, name }, words: words ?? named(kind, name) } : null;
  };
  const field = (path) => ({ path, words: fieldName(path, design, schema, loadcase) });
  const DRIVE = { path: "drive.joint", words: "Drive" };
  const several = (names) => {
    const known = names.filter((name) => at(name));
    if (!known.length) return null;
    // A click goes to the first of them, so that is the one it names. The sentence names the others.
    return at(known[0], known.length === 1 ? undefined : `${named(at(known[0]).ref.kind, known[0])} and ${known.length - 1} more`);
  };
  /** The first part, joint or gear pair that a sentence speaks of, or the drive. */
  function spokenOf(text) {
    let best = null;
    for (const [, name] of things) {
      const found = new RegExp(`(?<![\\w.])(${escaped(name)}|${escaped(nice(name))})(?![\\w.[]| \\d)`, "i").exec(text);
      if (found && (!best || found.index < best.index || (found.index === best.index && name.length > best.name.length))) best = { index: found.index, name };
    }
    if (best) return at(best.name);
    return /\b(drive|motor)\b/i.test(text) ? DRIVE : null;
  }
  /** Where a gap of the design or of a test is: a name, "rod: hole", "load 'pull'" or "motion". */
  function placeOfGap(where) {
    const load = /^load '(.*)'$/.exec(where);
    const i = load ? (loadcase.load ?? []).findIndex((l) => l.name === load[1]) : -1;
    if (i >= 0) return { path: `load.${i}`, words: cap(load[1]) };
    if (["motion", "drive"].includes(where)) return DRIVE;
    return at(where) ?? at(where.split(": ")[0]) ?? spokenOf(where);
  }

  // ---- What stands in the way ----

  const wrong = problemList(app);
  if (state.error) {
    const part = state.refused?.part;
    say("problem", state.error, part ? several(bodies.map((b) => b.name).filter((n) => n === part || n.startsWith(`${part}[`))) : spokenOf(state.error), { exact: true });
  }
  for (const { path, label, text } of wrong) say("problem", label ? `${label}: ${lower(text)}` : text, path ? field(path) : null);
  const lost = new Set(missing.flatMap((m) => m.parts));
  const waiting = new Set(missing.flatMap((m) => m.joints));
  for (const { file, parts, joints: held } of missing) {
    say("problem", `The file ${file} is missing, so ${andList(parts.map(nice))} ${parts.length > 1 ? "are" : "is"} not drawn and cannot be tested${
      held.length ? `, nor can ${andList(held.map(nice))}` : ""}`, several(parts), { exact: true });
  }

  // ---- What was found ----

  for (const { a, b } of overlaps) say("found", `${nice(a)} and ${nice(b)} run into each other`, several([a, b]));
  const { joints: held = [], drive, notes: told = [], gaps: skipped = [] } = report?.loads ?? {};
  const test = { test: true };
  if (drive?.jams) say("found", "Friction locks the mechanism during the cycle", DRIVE, test);
  else if (drive?.jam_share) say("found", `Friction locks the mechanism in ${percent(drive.jam_share)} of samples`, DRIVE, test);
  for (const note of told) {
    if (note.startsWith("weight acts along")) continue; // said below, with what is assumed
    if (/\bassumed\b/.test(note)) say("assumed", note.replace(": assumed: ", ": "), spokenOf(note), test);
    // A limit of the method, which the count of what was not assessed leaves out everywhere.
    else say(/\bnot tested\b/i.test(note) ? "assumed" : "found", note, spokenOf(note), test);
  }
  // A load that several joints share is said once, with how far it moves at each behind it.
  const by = (note) => /How stiff each joint is moves it by (.*?)\.?$/.exec(note)?.[1];
  const shared = held.filter((j) => j.note && by(j.note));
  if (shared.length > 1) {
    const names = shared.map((j) => nice(j.joint));
    say("found", `The loads at ${names.length > 4 ? `${names.slice(0, 3).map(lower).join(", ")} and ${names.length - 3} more` : folded(names)} are not unique: these joints share them, and how stiff each one is changes the shares`,
      several(shared.map((j) => j.joint)),
      { ...test, minor: true, more: shared.map((j) => `${cap(nice(j.joint))} by ${by(j.note)}`).join(". ") });
  }
  for (const j of held) {
    if (j.note && !(shared.length > 1 && shared.includes(j))) say("found", `${nice(j.joint)}: ${lower(j.note)}`, at(j.joint), { ...test, minor: true });
  }

  // ---- What could not be read ----

  // The gap of a file that is missing is said above, with all that hangs on it.
  for (const { where, reason, effect } of [...gaps, ...skipped.filter((g) => !gaps.some((d) => d.where === g.where && d.reason === g.reason))]) {
    if (lost.has(where) || (waiting.has(where) && /is not beside the design/.test(reason))) continue;
    const text = `${/^(motion|drive)$/.test(where) ? "" : `${nice(where)}: `}${reason.replace(/\.$/, "")}${effect ? `; ${effect}` : ""}`;
    say(/^assumed\b/.test(effect ?? "") ? "assumed" : "unread", text, placeOfGap(where));
  }
  for (const body of bodies) {
    for (const { what, effect } of body.shape_gaps ?? []) say("unread", `${nice(body.name)}: ${what}${effect ? `; ${effect}` : ""}`, at(body.name));
  }

  // ---- What was not assessed ----

  // What to give is where the click leads, so it is not said again.
  const why = (n) => (n.needs?.length ? n.reason.replace(/(\. |; )[Gg]ive .*$/s, "") : n.reason);
  const general = (n) => !at(n.where) && n.where !== "drive";
  for (const same of together(unassessed(report), (n) => (general(n) ? `${n.where}\n${n.title}` : why(n)))) {
    const [first] = same;
    const needs = same.flatMap((n) => n.needs ?? []).map((need) => askPath(need)).find(Boolean);
    const path = needs && fieldPath(needs, loadcase, design);
    const names = [...new Set(same.flatMap((n) => (n.names?.length ? n.names : [n.where])))];
    const place = several(names) ?? (names.includes("drive") ? DRIVE : null);
    // One line for what lacks the same, which says how many it stands for, so that the count is the one of the results.
    say("unassessed", `${general(first) ? `${first.title}: ` : ""}${why(first).replace(/\.$/, "")}${same.length > 1 ? ` (${same.length} checks)` : ""}`,
      path ? { path, words: place?.words ?? field(path).words } : place, { ...test, many: same.length, more: general(first) ? "" : [...new Set(same.map((n) => n.title))].join("; ") });
  }

  // ---- What was assumed ----

  const guessed = notes.filter((n) => n.from === "guess" && ![...typed].some((t) => n.path === t || n.path.startsWith(`${t}.`)));
  for (const { path, why: reason } of guessed) {
    const value = getPath(loadcase, path);
    if (value === undefined) continue;
    const shown = path.endsWith(".type") ? lower(FITS[value] ?? nice(value)) : typeof value === "object" ? "" : said(value, "", design) || nice(value);
    say("assumed", `${fieldName(path, design, schema, loadcase)}${shown ? `: ${shown}` : ""}`, field(path), { more: reason });
  }
  const inputs = (report?.inputs ?? []).filter((i) => i.assumed);
  if (!loadcase.gravity?.direction && loadcase.gravity !== false) {
    say("assumed", `Down is ${gravitySummary(loadcase.gravity).split(",")[0]}, as the setup does not say${report?.gravity?.changes_answer ? ", and it changes the answer" : ""}`,
      { path: "gravity.direction", words: "Gravity" });
  }
  const ambient = schema?.duty?.ambient?.default;
  if (loadcase.duty?.ambient === undefined && ambient) {
    say("assumed", `The room is at ${said(ambient, "degC")}, as the setup does not say`, { path: "duty.ambient", words: "Room" });
  }
  const open = inputs.filter((i) => i.key !== "duty.ambient" && !guessed.some((g) => g.path === fieldPath(i.key, loadcase, design)));
  const matter = open.filter((i) => i.has_effect).sort((a, b) => b.shift - a.shift);
  const range = (i) => (i.low === null && i.high === null ? "" : `, between ${quantity(i.low ?? i.value)} and ${quantity(i.high ?? i.value)}`);
  /** "Planet pin 2, cooling to the air" as its place and the rest. */
  const split = (i) => {
    const name = inputName(report, i.key);
    const cut = name.lastIndexOf(", ");
    return cut < 0 ? ["", name] : [name.slice(0, cut), name.slice(cut + 2)];
  };
  for (const same of together(matter, (i) => [split(i)[1], i.value, i.low, i.high, i.unit].join("\n"))) {
    const [first] = same;
    const path = fieldPath(first.key, loadcase, design);
    const [where, what] = split(first);
    const words = same.length > 1 ? cap(folded(same.map((i) => split(i)[0]).sort())) : where;
    say("assumed", `${words ? `${words}, ` : ""}${words ? what : cap(what)}: ${quantity(first.value, first.unit)}${range(first)}`,
      path ? { path, words: same.length > 1 ? `${where} and ${same.length - 1} more` : where || cap(what) } : { run: "inputs", words: "Inputs" }, { ...test, more: first.from.replace(/https?:\/\/(www\.)?([^/\s,]+)[^\s,;)]*/g, "$2") });
  }
  const rest = open.length - matter.length;
  if (rest) {
    say("assumed", `${rest} other value${rest > 1 ? "s were" : " was"} assumed, and ${rest > 1 ? "none of them alone moves" : "it does not move"} the ranking measurably`,
      { run: "inputs", words: "Inputs" }, test);
  }
  const order = Object.keys(KINDS);
  return out.map((m, i) => [m, i]).sort(([a, i], [b, j]) => order.indexOf(a.kind) - order.indexOf(b.kind) || a.minor - b.minor || i - j).map(([m]) => m);
}

const sign = (kind) => (KINDS[kind][1] ? icon(KINDS[kind][1]) : '<span class="mg-about" aria-hidden="true">≈</span>');

export function mount(root, app) {
  const { state } = app;
  let list = []; // every message, as last drawn
  let only = null; // the kind that is shown, or null for all
  let at = 0; // the row that Tab goes to
  let last = ""; // the message that was followed last, by its words
  root.classList.add("messages");

  const seen = () => list.filter((m) => !only || m.kind === only);

  function render() {
    if (!state.design) {
      root.replaceChildren(); // no design, no tab
      delete root.dataset.count;
      return;
    }
    list = messagesOf(app);
    const count = (kind) => list.reduce((n, m) => n + (m.kind === kind ? m.many : 0), 0);
    const total = list.reduce((n, m) => n + m.many, 0);
    if (only && !count(only)) only = null;
    const rows = seen();
    at = Math.min(at, Math.max(0, rows.length - 1));
    for (const [key, value] of [["count", `${total || ""}`], ["mark", count("problem") ? "near" : ""]]) {
      if (root.dataset[key] !== value) root.dataset[key] = value; // the frame draws the tabs again
    }
    const n = state.tests?.find((t) => t.result === state.result)?.n;
    const from = state.busy === "Testing" ? "testing" : n ? `test ${n}${state.stale ? ", out of date" : ""}` : "not tested yet";
    const shown = app.layout?.shown("bottom") ?? true;
    const fold = shown ? "Fold the lower pane" : "Show the lower pane";
    const pick = (kind, words, many, tip) => `<button type="button" data-key="${kind}" data-kind="${kind}" aria-pressed="${(only ?? "all") === kind}" data-tip="${esc(tip)}" aria-label="${esc(`${words}, ${many}`)}">${
      kind === "all" ? "" : sign(kind)}<span class="mg-word">${words}</span><span class="num">${many}</span></button>`;
    const row = (m, i) => `<li data-key="${esc(`${m.kind} ${m.text}`)}"><button type="button" data-kind="${m.kind}" class="mg-row${m.test && state.stale ? " old" : ""}${m.text === last ? " followed" : ""}" data-key="row" data-at="${i}"
        tabindex="${i === at ? 0 : -1}"${m.place ? "" : ' aria-disabled="true"'}${m.more ? ` data-tip="${esc(m.more)}"` : ""}>
        <span class="mg-sign" data-key="sign ${m.kind}">${sign(m.kind)}</span><span class="mg-kind">${KINDS[m.kind][0]}</span>
        <span class="mg-text">${esc(m.text)}</span><span class="mg-place">${esc(m.place?.words ?? "")}</span></button></li>`;
    morph(root, `<div class="pane-head" data-key="head"><h2>Messages</h2>${list.length ? `<div class="seg mg-kinds" data-key="kinds" role="group" aria-label="Which messages">${
      pick("all", "All", total, "Every message")}${Object.entries(KINDS).filter(([kind]) => count(kind)).map(([kind, [words, , tip]]) => pick(kind, words, count(kind), tip)).join("")}</div>` : ""}
      <span class="grow"></span><span class="mg-from quiet small" data-key="from">${from}</span>
      <button type="button" class="btn square tm-fold" data-key="fold" aria-expanded="${shown}" aria-label="${fold}" data-tip="${fold}">${icon("chevron")}</button></div>
      <div class="scroll" data-key="scroll">${rows.length ? `<ul class="mg-list" data-key="list" aria-label="Messages">${rows.map(row).join("")}</ul>`
    : '<p class="mg-empty quiet" data-key="empty">No messages. What the program assumes, cannot read or finds on the way is listed here.</p>'}</div>`);
  }

  function follow(m) {
    if (!m?.place) return;
    last = m.text;
    const { ref, path, run } = m.place;
    if (ref) app.select(ref);
    else if (path) app.emit("ask", { path });
    else app.do(run);
    render();
  }

  const messageOf = (el) => seen()[Number(el?.closest?.(".mg-row")?.dataset.at)];
  root.addEventListener("click", (e) => {
    const kind = e.target.closest(".mg-kinds [data-kind]")?.dataset.kind;
    if (kind) {
      only = kind === "all" ? null : kind;
      at = 0;
      return render();
    }
    const m = messageOf(e.target);
    if (!m) return;
    at = Number(e.target.closest(".mg-row").dataset.at);
    follow(m);
  });
  root.addEventListener("contextmenu", (e) => {
    const m = messageOf(e.target);
    if (!m) return;
    e.preventDefault();
    const copy = (messages) => copyText(app, messages.map((x) => `${KINDS[x.kind][0]}: ${x.text}`).join("\n"));
    openMenu({ x: e.clientX, y: e.clientY }, [
      { text: m.place ? `Go to ${m.place.words}` : "It has no place of its own", icon: "target", disabled: !m.place, run: () => follow(m) },
      ...(m.kind === "problem" && state.design.missing?.length ? [{ text: "Add the missing file", icon: "plus", run: () => app.do("addfile") }] : []),
      null, { text: "Copy this message", icon: "copy", run: () => copy([m]) }, { text: `Copy all ${seen().length}`, icon: "copy", run: () => copy(seen()) },
    ]);
  });
  root.addEventListener("focusin", (e) => {
    const row = e.target.closest(".mg-row");
    if (row) at = Number(row.dataset.at);
  });
  root.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const kinds = [...root.querySelectorAll(".mg-kinds [data-kind]")];
    const row = e.target.closest(".mg-row");
    const here = kinds.indexOf(e.target.closest(".mg-kinds [data-kind]"));
    let to;
    if (here >= 0) {
      to = kinds[{ ArrowLeft: here - 1, ArrowRight: here + 1 }[e.key]] ?? (e.key === "ArrowDown" ? root.querySelector(`[data-at="${at}"]`) : null);
    } else if (row) {
      if (e.key === "Escape" && only) {
        e.preventDefault();
        e.stopPropagation();
        only = null;
        at = 0;
        render();
        to = root.querySelector('[data-at="0"]');
      }
      const i = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: seen().length - 1 }[e.key];
      to ??= root.querySelector(`[data-at="${i}"]`);
    }
    if (!to) return;
    e.preventDefault();
    if (to.dataset.at) {
      for (const el of root.querySelectorAll(".mg-row")) el.tabIndex = el === to ? 0 : -1;
      reveal(to);
    }
    to.focus({ preventScroll: true });
  });
  // The part or joint that a message is about lights up in the model.
  let over = null;
  root.addEventListener("pointerover", (e) => {
    const ref = messageOf(e.target)?.place?.ref ?? null;
    if (ref?.name === over?.name && ref?.kind === over?.kind) return;
    over = ref;
    app.hover(ref);
  });
  root.addEventListener("pointerleave", () => over && app.hover((over = null)));

  app.on("design", ({ fresh } = {}) => {
    if (fresh) [only, at, last] = [null, 0, ""];
    render();
  });
  for (const event of ["loadcase", "result", "solids", "overlaps", "error", "names", "busy"]) app.on(event, render);
  render();
}
