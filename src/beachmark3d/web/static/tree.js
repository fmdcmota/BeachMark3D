// The design tree, one for the whole job: parts, joints, gear pairs, the setup and the results.
// `treeLines` says what stands in it, and needs no page; `mount` draws that and takes the clicks.

import { drives } from "./belts.js";
import { andList, withoutMissing } from "./notices.js";
import { unassessed } from "./compare.js";
import { morph, reveal } from "./dom.js";
import { icon } from "./icons.js";
import { finishOf } from "./material.js";
import { menuOf, openMenu } from "./menus.js";
import { MENUS } from "./commands.js";
import { driveSummary, gravitySummary, joinPath, KINDS as FITS, progress, said, splitPath } from "./setup-fields.js";
import { offers } from "./results.js";
import { cap, esc, nice, times } from "./text.js";
import { rampCss, risk, stateClass } from "./theme.js";
import { fieldName, materialOf, problemList } from "./words.js";

const KINDS = {
  revolute: ["turn", "Turns"],
  prismatic: ["slide", "Slides"],
  cylindrical: ["turn-slide", "Turns and slides"],
  pin_slot: ["turn-slide", "Turns and slides"],
  ball: ["joint", "Turns every way"],
  fixed: ["fixed", "Fixed"],
  rides: ["turn-slide", "Rides on"],
};
const MOTOR = { "drive.stall": "Motor stalls", "drive.jam": "Friction locks the mechanism" };

// ---- What a test says of each part, joint and gear pair ----

/**
 * The lowest reserve of each joint and part. A reserve without limit is Infinity.
 * Returns {joint: Map, body: Map, pair: Map by "where part" for gear meshes,
 * motor: Map by driven joint of {r, words}, gaps: Map by name of what could not be checked there}.
 */
export function worstReserves(result) {
  const out = { joint: new Map(), body: new Map(), pair: new Map(), motor: new Map(), gaps: new Map() };
  const report = result?.report;
  const lower = (map, key, r) => {
    if (key && !(map.get(key) <= r)) map.set(key, r);
  };
  for (const row of report?.ranking ?? []) {
    const r = row.reserve?.unlimited?.median ? Infinity : row.reserve?.median;
    if (r == null) continue;
    const place = result.places?.[row.mode];
    // The motor counts on the joint it turns, and on neither of the parts there.
    if (Object.hasOwn(MOTOR, row.mode)) {
      const joint = report.loads?.drive?.joint ?? place?.name;
      if (joint && !(out.motor.get(joint)?.r <= r)) out.motor.set(joint, { r, words: MOTOR[row.mode] });
      continue;
    }
    lower(out.joint, place && place.kind !== "body" ? place.name : row.where, r);
    lower(out.body, place?.body ?? row.part, r);
    lower(out.pair, `${row.where} ${row.part}`, r);
  }
  for (const n of report?.not_assessed ?? []) {
    const why = [n.title, n.reason].filter(Boolean).join(": ");
    const driven = n.where === "drive" ? report.loads?.drive?.joint : null;
    for (const name of [...(n.names ?? [n.where]), ...(driven ? [driven] : [])]) {
      out.gaps.set(name, [...(out.gaps.get(name) ?? []), why].filter(Boolean));
    }
  }
  return out;
}

/** The lowest reserve of each part, counting every joint that it is one side of. */
export function partReserves(joints, worst) {
  const out = new Map(worst.body);
  for (const joint of joints) {
    const r = worst.joint.get(joint.name);
    if (r === undefined) continue;
    for (const part of [joint.parent, joint.child]) {
      if (part !== "world" && !(out.get(part) <= r)) out.set(part, r);
    }
  }
  return out;
}

/**
 * The reserve of a line: the number with its place on the heat scale, and a mark where not
 * everything could be checked. Results that are out of date lose their state colours.
 * `reserves` and `gaps` are maps by name, as from worstReserves; `words` says what the number is of.
 */
export function reserveCell(name, reserves, gaps, stale = false, words = "") {
  const r = reserves.get(name);
  const why = (gaps.get(name) ?? []).join(". ");
  if (r === undefined) {
    return `<span data-tip="${esc(why || "Nothing here could be checked")}" class="unknown">not assessed</span>`;
  }
  const text = r === Infinity ? "no limit" : times(r);
  const dot = stale ? '<i class="tree-dot old"></i>'
    : `<i class="tree-dot" style="background:${rampCss(risk(r))}"></i>`;
  const tip = esc(`Partly assessed. ${why}`);
  const partly = gaps.has(name)
    ? `<span class="tree-partly" role="img" aria-label="${tip}" data-tip="${tip}">?</span>`
    : '<span class="tree-gap"></span>';
  return `<span class="tree-res num"${words ? ` data-tip="${esc(words)}"` : ""}><span class="${stale ? "quiet" : stateClass(r)}">${text}</span>${dot}</span>${partly}`;
}

/** A slider step near a two hundredth of the range: 1, 2 or 5 times a power of ten. */
export function niceStep(low, high) {
  const raw = (high - low) / 200;
  if (!(raw > 0)) return 1;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const lead = [1, 2, 5, 10].find((n) => n * unit >= raw * 0.999);
  return Number((lead * unit).toPrecision(1));
}

/** The joints' reserves with the motor's counted in. */
export function jointReserve(name, worst) {
  const own = worst.joint.get(name);
  const motor = worst.motor.get(name);
  if (!motor || own < motor.r) return { reserves: worst.joint, tip: "" };
  return { reserves: new Map([[name, motor.r]]), tip: motor.words };
}

/** What a size is called in the list: its label, or else its name as words. */
const sizeTitle = (name, label) => cap(label && label !== name ? label : nice(name).replace(/\./g, " "));

/** A size as named in a sentence: "the rod's thickness". */
export function sizeName(app, part, param) {
  const body = app.state.design?.bodies.find((b) => b.name === part);
  const title = sizeTitle(param, body?.params?.find((p) => p.name === param)?.label);
  // Letters that stand for something keep their capitals: "M3 hole", "OD".
  const words = title.replace(/\b[A-Z](?=[a-z]|\b(?![A-Z0-9]))/g, (c) => c.toLowerCase());
  return `the ${nice(part)}'s ${words}`;
}

/** The lower of the two gears of a mesh, keyed by the mesh's name. */
export function meshReserve(mesh, worst) {
  const found = [mesh.part_a, mesh.part_b]
    .map((part) => worst.pair.get(`${mesh.name} ${part}`))
    .filter((r) => r !== undefined);
  return new Map(found.length ? [[mesh.name, Math.min(...found)]] : []);
}

/** The row that stands for a ref: a failure is shown on the part or joint where it happens. */
export function rowRef(ref, places) {
  if (ref?.kind !== "mode") return ref ?? null;
  const place = places?.[ref.name];
  if (!place) return null;
  if (place.kind === "body") return { kind: "body", name: place.body };
  return { kind: place.kind === "mesh" ? "mesh" : "joint", name: place.name };
}

/** The name a part is used under: the copies of one use are changed together. */
export const useName = (body) => body.replace(/\[\d+\]$/, "");

/**
 * The value of a size as shown: what was typed, or else what the server drew. After a change is
 * taken back, and until the parts are read again, the drawn value is still the changed one.
 */
export function shownSize(typed, drawn, designed, reverted) {
  if (typed === undefined) return reverted && designed !== undefined ? designed : drawn;
  return Number.isNaN(parseFloat(typed)) ? typed : parseFloat(typed);
}

// ---- The lines ----

/** What copies share and the number that tells one from the others: ["planet", "2"] for planet[1].
 *  Gear pairs are numbered by their names: ["sun", "2"] for sun_2. A lone one has no number. */
export function alikeName(kind, name) {
  const [, use, at] = /^(.*)\[(\d+)\]$/.exec(name) ?? [];
  if (use) return [use, String(Number(at) + 1)];
  const [, stem, number] = (kind === "mesh" && /^(.*\D)_(\d+)$/.exec(name)) || [];
  return stem ? [stem, number] : [name, ""];
}

/** In the order of the design, with those that `keyOf` calls the same in one list. */
function alike(items, keyOf) {
  const found = new Map();
  for (const item of items) {
    const key = keyOf(item);
    if (!found.has(key)) found.set(key, []);
    found.get(key).push(item);
  }
  return [...found.values()];
}

/** The branches, each with its icon. */
const BRANCHES = { parts: "part", joints: "joint", gears: "gear", belts: "belt", setup: "settings", results: "results" };
const isGround = (joint) => joint.parent === "world" && joint.name.endsWith(".ground");
const partName = (name) => (name === "world" ? "ground" : nice(name));
const RANK = ["fail", "need", "near", "none"]; // the worst first
const worse = (marks) => RANK.map((state) => marks.find((m) => m?.state === state)).find(Boolean) ?? null;
const lowest = (list) => list.reduce((a, b) => (b === undefined || a <= b ? a : b), undefined);
/** Whether `path` is the field `base`, or one inside it. */
const within = (path, base) => path === base || path.startsWith(`${base}.`);

/** What the setup of a joint puts there, in a few words. */
function fitOf(app, joint) {
  const { loadcase, schema } = app.state;
  if (loadcase?.drive?.joint === joint.name) return "driven";
  const type = loadcase?.joint?.[joint.name]?.type;
  if (type) return (FITS[type] ?? schema?.interfaces?.[type]?.label ?? nice(type)).toLowerCase();
  if (joint.follows) return `follows ${nice(joint.follows)}`;
  if (isGround(joint)) return nice(joint.child);
  return joint.kind === "fixed" ? "not checked" : "kind not given";
}

/** Where the value of a field comes from when it was not typed: [sign, words]. */
function originOf(app, paths) {
  const { notes = [], typed = new Set() } = app.state;
  const there = notes.filter((n) => paths.some((p) => within(n.path, p)) &&
    ![...typed].some((t) => within(n.path, t) || within(t, n.path)));
  const guess = there.find((n) => n.from === "guess");
  if (guess) return ["≈", `Assumed${guess.why ? `. ${cap(guess.why)}` : ""}`];
  return there.length ? ["=", there.some((n) => n.from === "measured") ? "Measured from the drawing" : "As the design says"] : null;
}

/** The lines of the setup that belong to no part, joint or gear pair. */
function setupLines(app) {
  const { design, loadcase = {}, schema } = app.state;
  const { drive = {}, duty = {}, gravity } = loadcase;
  const on = (body) => (body ? ` on ${/^\d|\[/.test(body) ? "" : "the "}${nice(body)}` : "");
  const loads = loadcase.no_external_load ? [] : loadcase.load ?? [];
  const checked = Object.entries(loadcase.part ?? {}).filter(([, t]) => t.type);
  const drawn = (value) => (typeof value === "string" && value.startsWith("=") ? ["=", "Follows a size of the design"] : null);
  const room = duty.ambient ?? schema?.duty?.ambient?.default;
  return [
    { id: "drive", icon: "motor", shown: "Drive", note: driveSummary(drive, design), paths: ["drive"], path: "drive.joint",
      from: originOf(app, ["drive"]), menu: "drive life room - nextopen" },
    ...loads.map((load, i) => {
      const kind = "moment" in load ? "moment" : "force";
      const size = said(load[kind], kind === "force" ? "N" : "N*m", design);
      return { id: `load ${i}`, icon: kind === "moment" ? "moment" : "load", shown: cap(load.name ?? `load ${i + 1}`), load: i,
        note: `${size}${on(load.body)}${load.schedule ? ", changing" : ""}`.trim(), paths: [`load.${i}`], path: `load.${i}`,
        from: drawn(load[kind]) ?? originOf(app, [`load.${i}`]), menu: "load noload" };
    }),
    !loads.length && { id: "loads", icon: loadcase.no_external_load ? "noload" : "load", shown: "Loads", paths: ["load", "no_external_load"], path: "load",
      note: loadcase.no_external_load ? "nothing pushes on it" : "", menu: "load noload" },
    { id: "life", icon: "clock", shown: "Running time", note: said(duty.life, /min/.test(duty.life ?? "") ? "min" : "h", design), paths: ["duty.life"], path: "duty.life",
      from: originOf(app, ["duty.life"]), menu: "life room" },
    { id: "room", icon: "temperature", shown: "Room", note: said(room, "degC", design), paths: ["duty.ambient"], path: "duty.ambient",
      from: duty.ambient === undefined ? ["≈", "Assumed, as nothing was given"] : originOf(app, ["duty.ambient"]), menu: "room life" },
    { id: "gravity", icon: "gravity", shown: "Gravity", note: gravitySummary(gravity).replace(", assumed", ""), paths: ["gravity"], path: "gravity.direction",
      from: gravity === undefined ? ["≈", "Assumed. Say which way is down if it is not this"] : originOf(app, ["gravity"]), menu: "gravity" },
    { id: "checked", icon: "ruler", shown: "Parts to check", paths: [], path: checked.length ? joinPath(["part", checked[0][0]]) : "part",
      note: checked.map(([name, t]) => `${nice(name)} as a ${(FITS[t.type] ?? t.type).replace(/ or .*/, "").toLowerCase()}`).join(", ") || "none", menu: "check fasten uncheck" },
  ].filter(Boolean);
}

const WORKS = { yes: ["yes"], first: ["at first", "near", "near", "It runs at first, and fails too soon"], barely: ["only just", "near", "near", "It only just works"], no: ["no", "fails", "fail", "It does not work"],
  unknown: ["can't say", "", "none", "Too little is known to say"] };

/** The lines of the results, each a page of the right pane. */
function resultLines({ report }) {
  const { checks = [], not_assessed: open = [], state } = report.works ?? {};
  const [bad, close] = ["fails", "close"].map((s) => checks.filter((c) => c.state === s).length);
  const about = [bad && `${bad} fail${bad === 1 ? "s" : ""}`, close && `${close} close`,
    open.length && `${open.length} not checked`].filter(Boolean);
  const r = (row) => (row.reserve?.unlimited?.median ? Infinity : row.reserve?.median ?? undefined);
  const { ranking = [] } = report;
  const unseen = unassessed(report);
  const changes = report.changes?.length ? offers(report) : []; // as their page lists them, alike ones together
  const under = ranking.filter((row) => r(row) < 1).length;
  // One that starts as it should and then fails too soon is not said to work.
  const [say, tone = "", works, why] = (state === "yes" && under ? WORKS.first : WORKS[state]) ?? [];
  return [
    say && { id: "works", icon: "check", shown: "Does it work?", note: about.join(", "),
      mark: works ? { state: works, why } : null, say, tone, menu: "works first" },
    { id: "failures", icon: "list", shown: "Failures", r: lowest(ranking.map(r)),
      note: !ranking.length ? "none could be ranked" : under ? `${under} of ${ranking.length} under 1×` : `${ranking.length}, none under 1×`,
      menu: "failures first copytext" },
    { id: "unassessed", icon: "question", shown: "Not assessed", note: unseen.length ? "" : "nothing left out", say: unseen.length ? String(unseen.length) : "",
      mark: unseen.length ? { state: "none", why: "Any of these could fail first" } : null, menu: "unassessed" },
    { id: "changes", icon: "changes", shown: "Suggested changes", note: changes.length ? "" : "none found", say: changes.length ? String(changes.length) : "", menu: "changes against goback" },
  ].filter(Boolean);
}

/**
 * Every line that is to be seen, from the top: {id, kind, level, name, shown, note, noteTone, icon or
 * colour, mark {state, why}, cell (HTML), open (of what folds), refs (the parts, joints or pairs it
 * stands for), path (a field of the setup), run (a command), menu, ...}.
 * `view` is {shut, opened, filter, drawn}: ids of closed branches and of opened copies, what is
 * typed in the filter, and whether the parts have been drawn.
 */
export function treeLines(app, { shut = new Set(), opened = new Set(), filter = "", drawn = false } = {}) {
  const { state } = app;
  const { design, result, stale, loadcase, schema, hidden = new Set(), params = {}, refused } = state;
  if (!design) return [];
  const { bodies = [], joints = [], meshes = [], missing = [] } = design;
  const worst = result?.report ? worstReserves(result) : null;
  const reserves = worst && partReserves(joints, worst);
  const open = schema ? withoutMissing(progress(state.asks, loadcase, schema, undefined, design).open, design) : [];
  const wrong = problemList(app).filter((p) => p.path);
  const label = (path) => fieldName(path, design, schema, loadcase);
  const needle = nice(filter).trim().toLowerCase();
  const named = (kind, name) => app.named?.({ kind, name }) ?? cap(partName(name));
  const fileOf = new Map(missing.flatMap((m) => m.parts.map((part) => [part, m.file])));

  /** An answer that is still needed in the fields `bases`, or one that cannot be used. */
  function needed(bases) {
    const asked = open.filter((p) => bases.some((b) => within(p, b)));
    const bad = wrong.filter((p) => bases.some((b) => within(p.path, b)));
    if (bad.length) return { state: "need", why: bad.map((p) => `${p.label}: ${p.text}`).join(". "), say: "to put right" };
    return asked.length ? { state: "need", why: `Needed: ${asked.map((p) => label(p)).join("; ")}`, say: "needed" } : null;
  }
  /** What a test says of `r`, a reserve, as a mark. */
  function judged(r, why) {
    if (!worst || stale) return null;
    if (r === undefined) return { state: "none", why: why || "Not assessed" };
    return r < 1 ? { state: "fail", why: "Fails before its time" } : r < 1.5 ? { state: "near", why: "Close to failing" } : null;
  }
  const cellOf = (name, map, words) => (worst ? reserveCell(name, map, worst.gaps, stale, words) : "");

  function bodyLine(body) {
    const file = fileOf.get(body.name);
    const there = !drawn || app.solids?.has(body.name);
    const made = materialOf(loadcase, body);
    const no = refused && useName(refused.part ?? "") === useName(body.name) ? refused : null;
    const altered = made !== body.material || [useName(body.name), body.name].some((at) => Object.hasOwn(params, at));
    const [note, why] = file ? [`${file} is missing`, there && drawn ? "Drawn from the STL that you added. Its material and joints are not known" : "Not drawn and not tested until the file is added"]
      : !there ? ["not drawn", (body.shape_gaps ?? []).map((g) => cap(g.what)).join(". ") || "The file gives no shape for it"]
        : no ? ["cannot be made in this size", no.message]
          : [`${nice(made ?? "no material")}${altered ? ", changed" : ""}`, ""];
    const r = reserves?.get(body.name);
    const answer = needed([joinPath(["part", body.name])]);
    return {
      id: `body ${body.name}`, kind: "body", name: body.name, refs: [body.name], shown: named("body", body.name), note, noteTip: why, noteTone: why ? "near" : "",
      colour: finishOf(body, bodies.indexOf(body)).color, hollow: !there || (file && !drawn), off: hidden.has(body.name),
      mark: why ? { state: "need", why: `${note}. ${why}` } : answer ?? judged(r, worst?.gaps.get(body.name)?.join(". ")),
      r, cell: answer ? needCell(answer) : cellOf(body.name, reserves), menu: `${file ? "addfile - " : ""}${MENUS.body}`,
      words: [body.name, body.part, made],
    };
  }

  function jointLine(joint) {
    const [picture, moves] = KINDS[joint.kind] ?? ["joint", "Cannot be tested yet"];
    const driven = loadcase?.drive?.joint === joint.name;
    const lacks = [joint.parent, joint.child].map((part) => fileOf.get(part)).find(Boolean);
    const { reserves: map, tip } = worst ? jointReserve(joint.name, worst) : {};
    const r = map?.get(joint.name);
    const answer = needed([joinPath(["joint", joint.name])]);
    return {
      id: `joint ${joint.name}`, kind: "joint", name: joint.name, refs: [joint.name], icon: driven ? "motor" : picture,
      shown: isGround(joint) && !app.state.names?.[`joint ${joint.name}`] ? "Ground" : named("joint", joint.name),
      tip: `${moves}${driven ? ", driven by the motor" : ""}. Joins ${partName(joint.parent)} and ${partName(joint.child)}`,
      note: lacks ? `needs ${lacks}` : fitOf(app, joint), noteTone: lacks ? "near" : "",
      mark: answer ?? judged(r, worst?.gaps.get(joint.name)?.join(". ")), r, cell: answer ? needCell(answer) : cellOf(joint.name, map, tip),
      menu: MENUS.joint, words: [joint.name, joint.kind, moves, joint.parent, joint.child],
    };
  }

  function meshLine(mesh) {
    const teeth = [mesh.part_a, mesh.part_b].filter(Boolean).map(nice);
    const map = worst && meshReserve(mesh, worst);
    const r = map?.get(mesh.name);
    const answer = needed([joinPath(["gear", mesh.name])]);
    return {
      id: `mesh ${mesh.name}`, kind: "mesh", name: mesh.name, refs: [mesh.name], icon: "gear", shown: named("mesh", mesh.name),
      tip: mesh.internal ? "Gear pair, one inside the other" : "Gear pair", note: teeth.join(", "),
      shared: teeth.map((t) => t.replace(/ \d+$/, "")).join(", "), // what alike pairs are of
      mark: answer ?? judged(r, worst?.gaps.get(mesh.name)?.join(". ")), r, cell: answer ? needCell(answer) : cellOf(mesh.name, map),
      menu: MENUS.joint, words: [mesh.name, "gear pair", ...teeth],
    };
  }

  const needCell = (answer) => `<span class="near" data-tip="${esc(answer.why)}">${answer.say}</span>`;
  const matches = (line) => !needle || nice([line.shown, line.note, ...(line.words ?? [])].join(" ")).toLowerCase().includes(needle);

  /** Copies as one line that speaks for the worst of them, and under it, when it is open, each. */
  function folded(lines, level) {
    const hits = lines.filter(matches);
    if (lines.length < 2 || hits.length < lines.length) return hits.map((line) => ({ ...line, level }));
    const [first] = lines;
    const [use] = alikeName(first.kind, first.name);
    const id = `alike ${first.id}`;
    const r = lowest(lines.map((l) => l.r));
    const speaks = lines.find((l) => l.mark?.state === "need") ?? lines.find((l) => l.r === r && r !== undefined) ?? first;
    const notes = new Set(lines.map((l) => l.note));
    const own = state.names?.[`${first.kind} ${use}`];
    const line = {
      ...speaks, id, name: speaks.name, use, level, shown: own ?? cap(nice(use)), count: lines.length, refs: lines.map((l) => l.name), open: opened.has(id),
      note: notes.size === 1 ? first.note : first.shared ?? speaks.note, noteTone: notes.size === 1 ? first.noteTone : speaks.noteTone,
      mark: worse(lines.map((l) => l.mark)), off: lines.every((l) => l.off), some: lines.some((l) => l.off), r,
      cell: r === undefined || speaks.mark?.state === "need" ? speaks.cell
        : reserveCell(speaks.name, new Map([[speaks.name, r]]), worst.gaps, stale, `The lowest of the ${lines.length}: ${nice(speaks.shown)}`),
    };
    return line.open ? [line, ...lines.map((l) => ({ ...l, level: level + 1, of: id }))] : [line];
  }

  const out = [];
  /** A branch with its lines. Closed, it shows the worst mark and the lowest reserve in it. */
  function branch(id, shown, all, { count = all.length, note = "", cell = "", menu = "", lines = all, mark = null } = {}) {
    const inside = needle && shown.toLowerCase().includes(needle) ? all : lines;
    if (needle && !inside.length) return;
    const isOpen = Boolean(needle) || !shut.has(id);
    const r = lowest(all.map((l) => l.r));
    const seen = worse([mark, ...all.map((l) => l.mark)]);
    const low = !isOpen && worst && r !== undefined ? reserveCell(id, new Map([[id, r]]), new Map(), stale, "The lowest in here") : "";
    out.push({ id, kind: "branch", level: 1, icon: BRANCHES[id], shown, count, note, open: inside.length ? isOpen : undefined, mark: isOpen ? null : seen, cell: cell || low, menu });
    if (isOpen) out.push(...inside.map((l) => ({ ...l, of: l.of ?? id })));
  }
  /** The lines of `items`, and the same with those that `keyOf` calls alike as one. */
  function linesOf(items, line, keyOf) {
    const all = items.map((item) => ({ ...line(item), level: 2, alike: keyOf(item) }));
    return { all, lines: alike(all, (l) => l.alike).flatMap((same) => folded(same, 2)) };
  }

  if (!needle) {
    out.push({ id: "root", kind: "root", level: 1, icon: meshes.length ? "gear" : "solid", shown: cap(nice(design.name)), note: design.main ?? "", words: [],
      mark: missing.length ? { state: "need", why: `${missing.length === 1 ? "A file is" : `${missing.length} files are`} missing: ${andList(missing.map((m) => m.file))}` } : null,
      cell: worst ? `<span class="tiny quiet" data-tip="How many times larger the load could be before it fails">reserve${stale ? ", out of date" : ""}</span>` : "",
      menu: "addfile kept - save saveas savedparts - resetall showall" });
  }
  const parts = linesOf(bodies, bodyLine, (b) => `${useName(b.name)}\n${b.part}`);
  branch("parts", "Parts", parts.all, { lines: parts.lines, menu: "showall resetall - addfile savedparts" });
  const moving = linesOf(joints, jointLine, (j) => `${useName(j.name)}\n${j.kind}`);
  if (joints.length) branch("joints", "Joints", moving.all, { lines: moving.lines, menu: "fasten joint" });
  const pairs = linesOf(meshes, meshLine, (m) => [alikeName("mesh", m.name)[0], useName(m.part_a ?? ""), useName(m.part_b ?? ""), m.internal].join("\n"));
  // A pair that was typed is not in the design until the gears are found for it.
  const typed = Object.entries(loadcase?.gear ?? {}).filter(([name]) => !meshes.some((m) => m.name === name)).map(([name, table]) => {
    const path = joinPath(["gear", name]);
    const mark = needed([path]);
    return { id: `gear ${name}`, kind: "setup", level: 2, icon: "gear", shown: named("mesh", name), note: [table.joint_a, table.joint_b].filter(Boolean).map(nice).join(", "), path, paths: [path], mark, cell: mark ? needCell(mark) : "", menu: "gears", words: ["gear pair"] };
  });
  const belts = drives(loadcase).map(({ name, path, type }) => {
    const mark = needed([path]);
    return { id: `belt ${name}`, kind: "setup", level: 2, icon: "gear", shown: cap(nice(name)), note: type, path, paths: [path], mark, cell: mark ? needCell(mark) : "", menu: "belts", words: ["belt", "chain"] };
  });
  if (belts.length) branch("belts", "Belts and chains", belts, { lines: belts.filter(matches), menu: "belts" });
  if (meshes.length || typed.length) {
    branch("gears", "Gear pairs", [...pairs.all, ...typed], { lines: [...pairs.lines, ...typed.filter(matches)], menu: "gears" });
  }
  const setup = setupLines(app).map((line) => {
    const mark = needed(line.paths);
    const [sign, words] = line.from ?? [];
    return { ...line, id: `setup ${line.id}`, kind: "setup", level: 2, mark,
      cell: mark ? needCell(mark) : sign ? `<span class="tree-from quiet" role="img" aria-label="${esc(words)}" data-tip="${esc(words)}">${sign}</span>` : "" };
  });
  branch("setup", "Setup", setup, { lines: setup.filter(matches), count: "", menu: "drive load noload gravity life room - fasten gears - nextopen kept - save saveas",
    cell: open.length ? `<span class="near" data-tip="${esc(`The test waits for these: ${open.map((p) => label(p)).join("; ")}`)}">${open.length} needed</span>` : "" });
  const results = result?.report ? resultLines(result).map((line) => {
    const mark = stale ? null : line.id === "failures" ? judged(line.r, "Nothing could be ranked") : line.mark;
    return { ...line, id: `result ${line.id}`, kind: "result", run: line.id, level: 2, mark,
      cell: line.id === "failures" ? (line.r === undefined ? "" : reserveCell("all", new Map([["all", line.r]]), new Map(), stale, "The lowest of all"))
        : line.say ? `<span class="tree-say ${stale ? "quiet" : line.tone ?? ""}">${line.say}</span>` : "" };
  }) : [];
  const n = state.tests?.find((t) => t.result === result)?.n;
  const testing = state.busy === "Testing";
  if (results.length || !needle) {
    branch("results", "Results", results, { lines: results.filter(matches), count: "", menu: "run - works failures unassessed changes inputs how - against goback - html",
      note: testing ? "testing" : !results.length ? "none yet" : `${n ? `test ${n}` : ""}${stale ? `${n ? ", " : ""}out of date` : ""}` });
  }
  return out;
}

// ---- The page ----

const MARKS = {
  need: '<path class="rim" d="M4.5.9 8.4 8H.6z"/><path class="need" d="M4.5.9 8.4 8H.6z"/>',
  fail: '<circle class="rim" cx="5" cy="5" r="3.2"/><circle class="fail" cx="5" cy="5" r="3.2"/>',
  near: '<circle class="rim" cx="5" cy="5" r="3.2"/><circle class="need" cx="5" cy="5" r="3.2"/>',
  none: '<circle class="rim" cx="5" cy="5" r="3.2"/><circle class="none" cx="5" cy="5" r="2.6"/>',
};
const markHtml = ({ state, why }) =>
  `<svg class="tree-mark" viewBox="0 0 9 9" role="img" aria-label="${esc(why)}">${MARKS[state]}</svg>`;

/** A small block in the colour that the part has in the model; an outline when it is not drawn. */
const block = (hollow) => `<svg class="tree-block${hollow ? " hollow" : ""}" viewBox="0 0 16 16" aria-hidden="true">${hollow ? "" :
  '<path class="top" d="M8 1.8l5.3 3L8 7.8l-5.300-3z"/><path class="side" d="M2.700 4.800L8 7.800v6.400l-5.300-3z"/><path class="dark" d="M13.300 4.800L8 7.800v6.400l5.300-3z"/>'
}<path class="line" d="M8 1.800l5.300 3v6.400L8 14.200l-5.300-3V4.800zM2.700 4.800L8 7.800l5.300-3M8 7.800v6.400"/></svg>`;

const ROW = ".tree-row";

export function mount(root, app) {
  const { state } = app;
  const view = { shut: new Set(), opened: new Set(), filter: "", drawn: false };
  let lines = []; // as last drawn
  let at = "root"; // the line that Tab goes to
  let asked = null; // the setup line whose field was opened last
  let editing = null; // {id, kind, name} while a name is typed
  let own = false; // the choice came from here
  let seen = null; // {params, loadcase} as last drawn, for what Apply or undo changes
  let flash = new Set(); // parts that were changed from elsewhere
  root.classList.add("tree");

  const chosen = () => rowRef(state.selected, state.result?.places);
  const stands = (line, ref) => Boolean(ref) && line.kind === ref.kind && !line.open && line.refs?.includes(ref.name);
  const lineOf = (el) => lines.find((l) => l.id === el?.closest?.(ROW)?.dataset.row);
  const rowOf = (id) => root.querySelector(`[data-row="${CSS.escape(id)}"]`);
  const refOf = (line) => (line?.refs ? { kind: line.kind, name: line.name } : null);

  function eye(line) {
    if (line.kind !== "body") return '<span class="tree-eye"></span>';
    const what = line.count ? `all ${line.count}` : line.shown;
    const words = `${line.off ? "Show" : "Hide"} ${what}`;
    return `<button type="button" class="tree-eye" tabindex="-1" data-eye aria-label="${esc(words)}" data-tip="${esc(words)}">${icon(line.off || line.some ? "eye-off" : "eye")}</button>`;
  }

  function rowHtml(line, ref) {
    // Shift chooses more parts beside the first; their rows are marked as well.
    const on = stands(line, ref) || (line.kind === "body" && !line.open && Boolean(line.refs?.some((n) => state.also?.includes(n))));
    const folds = line.open !== undefined;
    const name = editing?.id === line.id
      ? `<input class="tree-input" data-key="input" data-name aria-label="Name of ${esc(line.shown)}" autocomplete="off" spellcheck="false" maxlength="80" value="${esc(line.shown)}">`
      : `<span class="tree-name" data-key="name" title="${esc(line.shown + (line.tip ? `\n${line.tip}` : ""))}">${esc(line.shown)}${
        line.kind !== "branch" && line.count ? `<span class="tree-times" aria-label="${line.count} times"> ×${line.count}</span>` : ""}</span>`;
    const other = line.count && line.kind !== "branch" && on && !line.open ? `number ${alikeName(line.kind, ref.name)[1]} chosen` : line.note;
    const count = line.kind === "branch" && line.count !== "" ? `<span class="tree-count num">${line.count}</span>` : "";
    const picture = line.colour ? block(line.hollow) : line.icon ? icon(line.icon) : "";
    const cls = [line.kind, on && "selected", line.id === asked && "asked", line.off && "off", line.some && !line.off && "some",
      ["setup", "results"].includes(line.id) && "apart", line.kind === "branch" && line.open === undefined && "bare", line.refs?.some((n) => flash.has(n)) && line.kind === "body" && "tree-flash"].filter(Boolean).join(" ");
    return `<div class="tree-row ${cls}" role="treeitem" data-key="${esc(line.id)}" data-row="${esc(line.id)}"${
      line.refs ? ` data-kind="${line.kind}" data-name="${esc(line.name)}"` : ""} aria-level="${line.level}"${
      folds ? ` aria-expanded="${line.open}"` : ""}${line.refs ? ` aria-selected="${on}"` : ""} tabindex="${line.id === at ? 0 : -1}" style="--level:${line.level - 1}${
      line.colour ? `;--part:${esc(line.colour)}` : ""}">
      <span class="tree-twist"${folds ? " data-twist" : ""}>${folds ? icon("chevron", 12) : ""}</span>${
      picture || line.mark ? `<span class="tree-sign${picture ? "" : " lone"}"${line.mark ? ` data-tip="${esc(line.mark.why)}"` : ""}>${picture}${line.mark ? markHtml(line.mark) : ""}</span>` : ""}
      <span class="tree-words">${name}${count}<span class="tree-note ${line.noteTone ?? ""}"${line.noteTip ? ` data-tip="${esc(line.noteTip)}"` : ""} title="${esc(other)}">${esc(other)}</span></span>
      <span class="tree-cell">${line.cell ?? ""}</span>${eye(line)}</div>`;
  }

  function render() {
    if (!state.design) {
      lines = [];
      morph(root, '<div class="pane-head" data-key="head"><h2 class="grow">Design</h2></div><p class="tree-empty quiet" data-key="empty">Nothing is open. Open an assembly to see its parts here.</p>');
      return;
    }
    lines = treeLines(app, view);
    if (!lines.some((l) => l.id === at)) at = lines.find((l) => stands(l, chosen()))?.id ?? lines[0]?.id;
    const off = state.design.bodies.some((b) => state.hidden.has(b.name));
    const all = off ? "Show all parts" : "Hide all parts";
    const folded = Object.keys(BRANCHES).every((id) => view.shut.has(id));
    const fold = folded ? "Open every branch" : "Fold every branch";
    const ref = chosen();
    morph(root, `<div class="pane-head" data-key="head"><h2 class="grow">Design</h2>
        <button type="button" class="btn square" data-key="fold" data-foldall aria-label="${fold}" data-tip="${fold}">${icon("list")}</button>
        <button type="button" class="btn square" data-key="all" data-all aria-label="${all}" data-tip="${all}">${icon(off ? "eye-off" : "eye")}</button></div>
      <div class="tree-find" data-key="find"><span class="field">${icon("search", 14)}<input type="text" data-key="filter" data-filter
        aria-label="Filter the design" placeholder="Filter" autocomplete="off" spellcheck="false" value="${esc(view.filter)}">${
  view.filter ? `<button type="button" class="tree-clear" data-key="clear" data-clear aria-label="Clear the filter" data-tip="Clear">${icon("close", 12)}</button>` : '<kbd data-key="key" aria-hidden="true">/</kbd>'}</span></div>
      <div class="scroll" data-key="scroll"><div class="tree-list" data-key="list" role="tree" aria-label="Design">${
  lines.map((line) => rowHtml(line, ref)).join("")}</div>${
  lines.length ? "" : `<p class="tree-empty quiet" role="status" data-key="none">Nothing here is called ${esc(view.filter.trim())}</p>`}</div>`);
    light(state.hovered);
  }

  /** The line of what the pointer is over in the model. */
  function light(ref) {
    const to = rowRef(ref, state.result?.places);
    for (const el of root.querySelectorAll(ROW)) {
      const line = lineOf(el);
      el.classList.toggle("lit", Boolean(line && stands(line, to)));
    }
  }

  // ---- What a line does ----

  const alone = (act) => {
    own = true;
    act();
    own = false;
  };

  /** Choose what the line stands for, go to its field, or open its page. */
  function use(line) {
    if (line.refs) return alone(() => app.select(refOf(line)));
    if (line.kind === "root") return app.select(null);
    if (line.kind === "branch") return fold(line, !line.open);
    if (line.path) return app.emit("ask", { path: line.path });
    if (line.run) app.do(line.run);
  }

  function fold(line, open) {
    if (line.open === undefined || view.filter) return;
    const [list, has] = line.kind === "branch" ? [view.shut, !open] : [view.opened, open];
    if (has) list.add(line.id);
    else list.delete(line.id);
    render();
  }

  function go(line, { choose = false } = {}) {
    if (!line) return;
    at = line.id;
    if (choose && line.refs) use(line);
    else render();
    const row = rowOf(at);
    row?.focus({ preventScroll: true });
    if (row) reveal(row);
  }

  const LOAD = "load";
  /** A name can be given to a part, joint or gear pair, to all copies of one at once, and to a load. */
  function nameable(line) {
    if (line?.refs) return { id: line.id, kind: line.kind, name: line.count ? line.use : line.name };
    return line?.load !== undefined ? { id: line.id, kind: LOAD, name: line.load } : null;
  }
  function startName(line) {
    const found = nameable(line);
    if (!found) return app.say("Parts, joints, gear pairs and loads can be renamed");
    editing = found;
    at = line.id;
    app.layout?.open("design");
    render();
    const input = root.querySelector("[data-name]:is(input)");
    input?.focus();
    input?.select();
    if (input) reveal(input.closest(ROW));
  }
  function endName(text) {
    if (!editing) return;
    const { id, kind, name } = editing;
    editing = null;
    if (text !== null && kind === LOAD) {
      const words = text.trim();
      const was = state.loadcase.load[name].name;
      if (words !== (was ?? "")) app.change([{ path: ["load", String(name), "name"], value: words || undefined }], `${cap(was ?? "load")} renamed`);
    } else if (text !== null) app.rename({ kind, name }, text);
    render();
    if (root.contains(document.activeElement) || document.activeElement === document.body) rowOf(id)?.focus({ preventScroll: true });
  }
  app.provide?.("rename", { run() {
    const here = document.activeElement?.closest?.(".tree-pane") ? lineOf(document.activeElement) : null;
    let line = nameable(here) ? here : lines.find((l) => stands(l, chosen()));
    if (!line) {
      show(chosen()); // its branch is folded, or the filter leaves it out
      line = lines.find((l) => stands(l, chosen()));
    }
    startName(line);
  } });

  /** The menu of a line: its commands, and what only a line can do. */
  function menu(line, x, y) {
    if (line.refs && !line.count) return app.menu(refOf(line), x, y);
    const folds = line.open !== undefined && !view.filter;
    const items = [];
    if (line.count && line.refs) {
      items.push({ text: `${line.off ? "Show" : "Hide"} all ${line.count}`, icon: line.off ? "eye" : "eye-off", run: () => app.show(line.refs, line.off) });
      if (line.kind !== "body") items.pop();
      items.push({ text: `Rename all ${line.count}`, icon: "text", note: "F2", run: () => startName(line) }, null);
    }
    if (line.load !== undefined) {
      items.push({ text: "Change it", icon: "settings", run: () => use(line) }, { text: "Rename", icon: "text", note: "F2", run: () => startName(line) },
        { text: "Take it out", icon: "close", run: () => app.change([{ path: ["load", String(line.load)], value: undefined }], `${line.shown} taken out`) }, null);
    }
    items.push(...menuOf(app, line.count && line.refs ? line.menu.replace(/\b(hide|rename) /g, "").replace(/ rename$/, "") : line.menu ?? ""));
    if (folds) items.push(null, { text: line.open ? "Fold" : "Open", icon: "chevron", run: () => fold(line, !line.open) });
    if (items.length) openMenu({ x, y }, items);
  }

  // ---- Pointer and keys ----

  root.addEventListener("click", (e) => {
    const { target } = e;
    if (target.closest("[data-all]")) return app.show(state.design.bodies.map((b) => b.name), state.hidden.size > 0);
    if (target.closest("[data-foldall]")) {
      const folded = Object.keys(BRANCHES).every((id) => view.shut.has(id));
      view.shut = new Set(folded ? [] : Object.keys(BRANCHES));
      return render();
    }
    if (target.closest("[data-clear]")) {
      filter("");
      return root.querySelector("[data-filter]")?.focus();
    }
    const line = lineOf(target);
    if (!line || target.closest("input")) return;
    if (target.closest("[data-eye]")) return app.show(line.refs, line.off);
    at = line.id;
    if (target.closest("[data-twist]")) fold(line, !line.open);
    else use(line);
  });
  root.addEventListener("contextmenu", (e) => {
    const line = lineOf(e.target);
    if (!line || e.target.closest("input")) return;
    e.preventDefault();
    at = line.id;
    if (line.refs) use(line);
    menu(line, e.clientX, e.clientY);
  });

  let over = null;
  const hover = (ref) => {
    if (ref?.kind === over?.kind && ref?.name === over?.name) return;
    over = ref;
    app.hover(ref);
  };
  root.addEventListener("pointerover", (e) => hover(refOf(lineOf(e.target))));
  root.addEventListener("pointerleave", () => hover(null));

  function filter(text) {
    view.filter = text;
    render();
  }
  root.addEventListener("input", (e) => e.target.matches("[data-filter]") && filter(e.target.value));
  root.addEventListener("focusout", (e) => e.target.matches("input[data-name]") && endName(e.target.value));

  // Before the keys of the program, because F2 is for the line that has the keyboard, chosen or not.
  addEventListener("keydown", (e) => {
    if (e.key !== "F2" || e.ctrlKey || e.altKey || e.shiftKey || !e.target.matches?.(ROW)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    startName(lineOf(e.target));
  }, true);

  root.addEventListener("keydown", (e) => {
    const { target, key } = e;
    const done = () => {
      e.preventDefault();
      e.stopPropagation();
    };
    if (target.matches("input[data-name]")) {
      if (key !== "Enter" && key !== "Escape") return;
      done();
      return endName(key === "Enter" ? target.value : null);
    }
    if (target.matches("[data-filter]")) {
      if (key === "Escape" && target.value) {
        done();
        target.value = "";
        filter("");
      } else if (key === "ArrowDown" || key === "Enter") {
        const first = lines.find((l) => l.kind !== "root" && l.kind !== "branch") ?? lines[0];
        done();
        go(first, { choose: true });
      }
      return;
    }
    if (!target.matches(ROW) || e.ctrlKey || e.metaKey || e.altKey) return;
    const here = lines.findIndex((l) => l.id === target.dataset.row);
    const line = lines[here];
    if (!line) return;
    if (key === "Enter" || key === " ") {
      done();
      return use(line);
    }
    if (key === "ArrowRight" && line.open === false) return done(), fold(line, true);
    if (key === "ArrowLeft" && line.open && !view.filter) return done(), fold(line, false);
    const to = { ArrowDown: here + 1, ArrowUp: here - 1, Home: 0, End: lines.length - 1,
      ArrowRight: line.open ? here + 1 : here, ArrowLeft: lines.findIndex((l) => l.id === line.of) }[key];
    if (to === undefined) return;
    done();
    go(lines[to], { choose: true });
  });
  root.addEventListener("focusin", (e) => {
    if (e.target.matches(ROW)) at = e.target.dataset.row;
  });

  // ---- What happens elsewhere ----

  /** Open what hides the line of `ref`. */
  function show(ref) {
    if (!ref) return;
    const there = () => lines.some((l) => stands(l, ref));
    if (!there()) {
      view.filter = "";
      view.shut.delete({ body: "parts", joint: "joints", mesh: "gears" }[ref.kind]);
      render();
    }
    const folded = lines.find((l) => l.count && l.kind === ref.kind && l.open === false && l.refs?.includes(ref.name));
    if (folded) {
      view.opened.add(folded.id);
      render();
    }
  }
  app.on("select", (ref) => {
    const to = rowRef(ref, state.result?.places);
    if (to) asked = null;
    if (to && !own) show(to);
    const line = to && lines.find((l) => stands(l, to));
    if (line) at = line.id;
    render();
    const row = line && rowOf(line.id);
    const list = root.querySelector(".scroll");
    // On a phone the page is what scrolls: a click on a line should not move it.
    if (row && (!own || list.scrollHeight > list.clientHeight)) reveal(row);
  });
  app.on("ask", ({ path }) => {
    const inside = (p) => path === p || path?.startsWith(`${p}.`);
    asked = lines.find((l) => l.kind === "setup" && l.paths?.some(inside))?.id ?? null;
    render();
  });
  app.on("hover", light);

  /** Light up once the parts whose size or material Apply, undo or another pane has changed. */
  function changedElsewhere() {
    const now = { params: state.params ?? {}, part: state.loadcase?.part ?? {} };
    const was = seen;
    seen = now;
    if (!was || !state.design) return;
    const differs = (table, name) => JSON.stringify(was[table][name]) !== JSON.stringify(now[table][name]);
    const found = state.design.bodies.map((b) => b.name)
      .filter((name) => differs("params", name) || differs("params", useName(name)) || differs("part", name));
    if (!found.length) return;
    flash = new Set(found);
    setTimeout(() => {
      flash = new Set();
      render();
    }, 1600);
  }

  app.on("design", ({ fresh } = {}) => {
    if (fresh) {
      Object.assign(view, { shut: new Set(), opened: new Set(), filter: "", drawn: false });
      [at, asked, editing, seen] = ["root", null, null, null];
      changedElsewhere();
    }
    render();
  });
  app.on("solids", () => {
    view.drawn = true;
    render();
  });
  app.on("loadcase", () => {
    changedElsewhere();
    render();
  });
  for (const event of ["result", "error", "visibility", "names", "busy", "also"]) app.on(event, render);
  render();
}
