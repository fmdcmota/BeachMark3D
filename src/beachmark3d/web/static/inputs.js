// Every value that a test will use, and where it comes from: typed, from the design, assumed, or
// missing. Also what will be left out of the test, and which joints and gear pairs are alike.
// None of it needs a page.

import {
  KINDS, display, gearSizes, gearsOn, getPath, isServo, isSpread, isSweep, isToothed, joinPath, parseQuantity, progress,
  requiredPaths, resolveRef, said, spoken, splitPath,
} from "./setup-fields.js";
import { fromTable } from "./library.js";
import { cap, nice } from "./text.js";
import { fieldName, materialEdits, openJoints } from "./words.js";

const filled = (v) => v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && !v.length);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const num = (x) => String(Number(x.toPrecision(3)));

/** "a, b and c", or the first of many: "a, b and 6 more". */
export function andMore(names, most = 3) {
  const few = names.length > most ? [...names.slice(0, most - 1), `${names.length - most + 1} more`] : names;
  return few.length > 1 ? `${few.slice(0, -1).join(", ")} and ${few.at(-1)}` : (few[0] ?? "");
}

// ---------------------------------------------------------------- what stands in for a blank

const AIR = "Still or gently moving air";
// [value in the unit of the field, how far it may be from that, why], as docs/CHECKS.md has them.
const USUAL = {
  "drive.static_friction": ["1.25", "1.0 to 1.6", "Friction at rest over friction in motion"],
  "drive.continuous_share": ["0.25", "0.2 to 0.3", "What a motor can give all the time without overheating"],
  "drive.warm_up": ["5", "1 to 20", "How soon a small motor is warm"],
  "duty.ambient": ["25", "15 to 35", "An ordinary room"],
  "plain_pin.h": ["10", "5 to 25", AIR],
  "slider.h": ["10", "5 to 25", AIR],
  "slider.wear_limit": ["0.2", "0.1 to 0.4", "When a guide is commonly worn out"],
  "rolling_bearing.f0": ["14", "13 to 15", "Typical of small ball bearings"],
  "rolling_bearing.friction": ["0.002", "0.0015 to 0.003", "Balls or rollers in grease"],
  "power_screw.end_factor": ["1", "", "Both ends free to tilt"],
  "screw.count": ["1", "", "One screw"],
  "screw.thread_friction": ["0.14", "0.1 to 0.2", "Dry or lightly oiled threads"],
  "screw.thread_factor": ["3", "2.2 to 3.8", "The stress is higher in the root of a thread"],
  "screw.clamp_friction": ["0.2", "0.1 to 0.35", "Dry faces"],
  "press_fit.relaxation": ["0.5", "0.25 to 0.8", "A plastic hub gives way with time"],
  "press_fit.roughness_shaft": ["6.3", "1.6 to 16", "Metal; a printed surface 40, 20 to 100"],
  "press_fit.roughness_hub": ["6.3", "1.6 to 16", "Metal; a printed surface 40, 20 to 100"],
  "gear.backlash": ["0", "", "Teeth of the standard thickness"],
  "gear.fillet_factor": ["1.45", "1.3 to 1.6", "The stress is higher at the root of a tooth"],
  "gear.h": ["25", "10 to 50", "A gear turning in open air"],
  "power_screw.imperfection": ["0.49, printed 0.76", "", "No column is quite straight"],
  "link.imperfection": ["0.49, printed 0.76", "", "No column is quite straight"],
  "shape.imperfection": ["0.49, printed 0.76", "", "No column is quite straight"],
  "link.k_across": ["1", "0.65 to 1.0", "Ends free to tilt sideways"],
  "link.eye_stress_factor": ["3.5", "2.5 to 5.0", "The stress is higher beside a hole"],
  "shaft.stress_factor": ["1.5", "1.0 to 2.5", "A modest step, groove or cross hole"],
};
export { USUAL as documented };
const BY_MATERIAL = "by material";
const TABLE = "From the table of materials, for these two on each other";

/** What the test takes where nothing is given at `path`: {used, spread, why}, or {words, why} where
 *  it follows from something else. Null where it takes nothing. */
export function usual(state, path) {
  const { loadcase, schema, design } = state;
  const [table, name, key] = splitPath(path);
  const dim = { drive: schema?.drive, duty: schema?.duty, gravity: schema?.gravity }[table]?.[name];
  // The program's own default leads; a range is only said of the value that it was given for.
  const from = (id, fallback) => {
    const [value, spread, why] = USUAL[id] ?? [];
    const own = fallback == null ? value : display(fallback, dim?.unit ?? "").rest;
    if (own === undefined) return null;
    return Number(own) === Number(value) ? { used: value, spread, why } : { used: own, spread: "", why: why ?? "" };
  };
  if (table === "drive") {
    if (name === "at") return sliding(state) ? { words: "On the joint's axis", why: "A push through the middle of the guide" } : null;
    return from(`drive.${name}`, dim?.default);
  }
  if (table === "duty") return name === "ambient" ? from("duty.ambient", dim?.default) : null;
  if (table === "gravity") {
    if (loadcase?.gravity === false) return null;
    if (name === "direction") return { words: "\u2212Z", why: "Which way is down was not given" };
    return { used: "9.81", spread: "", why: "Weight on Earth" };
  }
  // A moment turns a part the same wherever on it it acts.
  if (table === "load") return key === "at" && !("moment" in (loadcase?.load?.[name] ?? {})) ? { words: "Part's origin", why: "Where the part has its zero" } : null;
  const held = getPath(loadcase, joinPath([table, name])) ?? {};
  const kind = table === "gear" ? "gear" : held.type;
  const specs = table === "gear" ? schema?.gears : (table === "joint" ? schema?.interfaces : schema?.members)?.[kind];
  const size = (k, unit = "mm") => amount(state, joinPath([table, name, k]), unit);
  const about = (x, low, high, why) => (x > 0 ? { used: num(x), spread: low ? `${num(low * x)} to ${num(high * x)}` : "", why } : null);
  switch (`${kind}.${key}`) {
    case "plain_pin.wear_limit": return about(0.1 * size("d"), 0.5, 1.5, "Worn by a tenth of the diameter");
    case "plain_pin.gap": return size("clearance") >= 0 && size("clearance") !== null
      ? { used: num(size("clearance")), spread: "", why: "As much as the clearance" } : { used: "0.2", spread: "", why: "A usual clearance" };
    case "plain_pin.side": return about(size("length") / 2, 0, 0, "Half the length of the bush");
    case "plain_pin.support": return { words: "One end", value: "single", why: "It is not said how the pin is held. One end is the worse case" };
    case "plain_pin.pin_fixed_to": return { value: "child", why: "It is not said which part holds the pin" };
    case "rolling_bearing.element": return { words: "Ball", value: "ball", why: "The usual kind" };
    case "power_screw.pitch": return size("lead") && size("lead") <= 0.3 * size("d")
      ? { used: num(size("lead")), spread: "", why: "One thread, so the pitch is the travel per turn" } : null;
    case "power_screw.wear_limit": {
      const pitch = size("pitch") ?? (size("lead") <= 0.3 * size("d") ? size("lead") : null);
      return about(pitch / 8, 0.5, 2, "A quarter of the tooth is gone");
    }
    case "screw.pitch": return { words: "by size", why: "The coarse pitch of a metric screw of this diameter" };
    case "gear.wear_limit": return about(0.1 * (size("module") ?? moduleOf(design, held, name)), 0.5, 2, "Worn by a tenth of the module");
    default:
  }
  // Both are about a clearance that was given.
  if (["print_loss", "clearance_of"].includes(key) && !filled(held.clearance)) return null;
  if (key === "print_loss") {
    if (held.clearance_of === "parts") return null;
    return { words: BY_MATERIAL, why: "0.15 mm where one side is printed (0.05 to 0.35), 0.25 mm where both are (0.1 to 0.5)" };
  }
  if (["friction", "wear_rate"].includes(key) && kind !== "rolling_bearing") return { words: BY_MATERIAL, why: TABLE };
  if (key === "layer_factor") return { words: BY_MATERIAL, why: "Which way it was printed is not known" };
  if (key === "surface_factor") return { words: "by finish", why: "From the surface finish. For metals only" };
  const spec = specs?.dims?.[key] ?? specs?.options?.[key];
  if (specs?.options?.[key]) return filled(spec.default) ? { words: cap(nice(spec.default)), value: spec.default, why: "" } : null;
  return from(`${kind}.${key}`, spec?.default);
}

/** Whether the motor pushes a sliding joint. */
const sliding = ({ design, loadcase }) =>
  design?.joints?.find((j) => j.name === loadcase?.drive?.joint)?.kind === "prismatic";

const moduleOf = (design, held, name) => gearSizes(design, held, name).module ?? null;

/** The number at `path` in `unit`, a size of the design looked up; null if there is none. */
export function amount({ design, loadcase }, path, unit = "") {
  const shown = display(getPath(loadcase, path), unit, design);
  const read = parseQuantity(shown.rest, unit);
  return read.kind === "number" ? read.number : null;
}

// ---------------------------------------------------------------- where a value comes from

const sides = new WeakMap(); // load case -> the materials in it that are those of a part: path -> its name
/** The part whose material the one at `path` is, so that it goes with it when that changes. */
function partOf({ design, loadcase }, path) {
  if (!design || !loadcase) return null;
  let found = sides.get(loadcase);
  if (found?.design !== design) {
    found = { design, at: new Map(design.bodies.flatMap((b) => materialEdits(design, loadcase, b.name, null).edits
      .filter((e) => e.path[0] !== "part").map((e) => [joinPath(e.path), b.name]))) };
    sides.set(loadcase, found);
  }
  return found.at.get(path) ?? null;
}

/** The unit that the field at `path` is in. */
export function unitAt(state, path) {
  const { schema, loadcase } = state;
  const [table, name, key] = splitPath(path);
  const slides = sliding(state);
  const fixed = {
    "drive.speed": slides ? "mm/s" : "rpm", "drive.sweep": slides ? "mm" : "deg", "drive.motor_speed": slides ? "mm/s" : "rpm",
    "drive.motor_travel": slides ? "mm" : "deg", "duty.life": /min/.test(loadcase?.duty?.life ?? "") ? "min" : "h",
    "output.travel": design(state).joints.find((j) => j.name === loadcase?.output?.joint)?.kind === "prismatic" ? "mm" : "deg",
  }[`${table}.${name}`];
  if (fixed) return fixed;
  if (table === "load") return { force: "N", moment: "N*m" }[key] ?? "";
  const held = getPath(loadcase, joinPath([table, name]));
  const specs = { gear: schema?.gears, joint: schema?.interfaces?.[held?.type], part: schema?.members?.[held?.type] }[table];
  return (specs?.dims?.[key] ?? schema?.[table]?.[name])?.unit ?? "";
}
const design = (state) => state.design ?? { bodies: [], joints: [], meshes: [] };

/** What a value goes back to when it was typed over: {value, words}, or null. */
function wayBack(state, path, unit, usually) {
  const drafted = getPath(state.draft, path);
  if (same(drafted, getPath(state.loadcase, path))) return null;
  if (filled(drafted)) {
    const words = typeof drafted === "string" || typeof drafted === "number" ? said(drafted, unit, state.design) : "";
    return { value: drafted, words: words ? `Back to ${nice(words)}` : "Back to what it was" };
  }
  if (!usually) return null;
  const words = usually.used !== undefined ? said(usually.used, unit) : (usually.words ?? "").replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase());
  return { value: undefined, words: `Back to ${words || "what is usual"}, assumed` };
}

/**
 * Where the value at `path` comes from: {from, words, back}. `from` is "typed", "design", "assumed",
 * "missing", or "" for one that is not given and that the test does without. `words` says more, for
 * the tip of the mark. `given` is set where a part of the design already says it.
 */
export function origin(state, path, { unit = unitAt(state, path), required = false, given = false } = {}) {
  const listed = fromTable(state, path);
  if (listed) return listed;
  const value = getPath(state.loadcase, path);
  const usually = usual(state, path);
  if (!filled(value)) {
    if (given) return { from: "design", words: "From the teeth of the parts" };
    if (usually) {
      const shown = usually.used !== undefined ? spoken(usually.used, unit) : (usually.words ?? "");
      const may = usually.spread ? `, may be ${usually.spread}` : "";
      return { from: "assumed", words: [`Assumed${shown ? `: ${shown}${may}` : ""}`, usually.why].filter(Boolean).join(". ") };
    }
    return required ? { from: "missing", words: "Needed before the test" } : { from: "", words: "" };
  }
  const { ref } = display(value, unit, state.design);
  if (ref) {
    const body = state.design.bodies.find((b) => ref.startsWith(`${b.name}.`));
    const param = resolveRef(state.design, ref);
    const label = param.label && param.label !== param.name ? param.label : nice(ref.slice(body.name.length + 1)).replace(/\./g, " ");
    return { from: "design", words: `From the design: ${nice(body.name)}, ${label.toLowerCase()}`, ref };
  }
  const part = partOf(state, path);
  if (part) return { from: "design", words: `As ${nice(part)} is made. Changes with it` };
  const note = same(value, getPath(state.draft, path)) && (state.notes ?? []).find((n) => n.path === path);
  const why = note?.why ? `. ${cap(note.why)}` : "";
  if (note?.from === "guess") return { from: "assumed", words: `A guess, check it${why}` };
  if (note) return { from: "design", words: `${note.from === "measured" ? "Measured from the parts" : "From the design"}${why}` };
  return { from: "typed", words: "", back: wayBack(state, path, unit, usually) };
}

// ---------------------------------------------------------------- all of them

/** Whether the motor is described at all; without that, nothing about it is used. */
const hasEffort = (drive) => filled(drive?.motor_torque) || filled(drive?.motor_force);

/** The paths of the values that a test uses, or could use, in the order of the setup. Which joints
 *  a gear or a bar is at is no value, and is counted only while it is missing. */
function pathsOf(state, sweep) {
  const { loadcase = {}, schema } = state;
  const { drive = {}, duty = {}, output, gravity } = loadcase;
  const slides = sliding(state);
  const paths = ["drive.joint", ...(sweep ? ["drive.sweep", "drive.stroke_time"] : ["drive.speed"])];
  if (slides) paths.push("drive.at");
  paths.push(slides ? "drive.motor_force" : "drive.motor_torque");
  if (hasEffort(drive)) paths.push("drive.motor_speed", "drive.motor_travel", "drive.static_friction", "drive.continuous_share", "drive.warm_up");
  if (output) paths.push("output.joint", "output.travel");
  if (loadcase.no_external_load) paths.push("no_external_load");
  else if (!loadcase.load?.length) paths.push("load");
  else {
    loadcase.load.forEach((load, i) => {
      paths.push(...["body", "moment" in load ? "moment" : "force", "direction", ...("moment" in load ? [] : ["at"])].map((k) => `load.${i}.${k}`));
    });
  }
  paths.push("duty.life", "duty.runs_for", "duty.rests_for", "duty.ambient");
  paths.push(...(gravity === false ? ["gravity"] : ["gravity.direction", "gravity.strength"]));
  const under = (table, name, spec, ends = []) => {
    for (const key of [...ends, ...Object.keys(spec?.dims ?? {}), ...(spec?.roles ?? []), ...Object.keys(spec?.options ?? {})]) {
      paths.push(joinPath([table, name, key]));
    }
  };
  for (const [name, t] of Object.entries(loadcase.joint ?? {})) under("joint", name, schema?.interfaces?.[t.type], ["type"]);
  for (const name of Object.keys(loadcase.gear ?? {})) under("gear", name, { ...schema?.gears, roles: ["a", "b"] });
  for (const [name, t] of Object.entries(loadcase.part ?? {})) {
    if (t.type) under("part", name, schema?.members?.[t.type]);
  }
  return paths;
}

/**
 * Every value the test will use, and those it cannot run without: [{path, from, words, value}].
 * What is not given and not needed is left out. The parts count with their material, and with
 * each size that was changed.
 */
export function inputs(state, sweep = isSweep(state.loadcase?.drive)) {
  if (!state.design || !state.schema) return [];
  const { loadcase = {}, schema, params = {} } = state;
  const open = new Set(progress(state.asks, loadcase, schema, sweep, state.design).open);
  const out = openJoints(state.design).map((path) => ({ path, from: "missing", words: "", value: "" }));
  for (const path of new Set([...pathsOf(state, sweep), ...open])) {
    const [table, name, key] = splitPath(path);
    const unit = unitAt(state, path);
    const given = table === "gear" && key in gearSizes(state.design, loadcase.gear?.[name], name);
    if (path === "gravity" || path === "no_external_load") {
      out.push({ path, from: "typed", words: "", value: path === "gravity" ? "No weight" : "Nothing pushes on it" });
      continue;
    }
    const found = open.has(path) ? { from: "missing", words: "" } : origin(state, path, { unit, given });
    if (found.from) out.push({ path, from: found.from, words: found.words, value: valueText(state, path, unit) });
  }
  for (const body of state.design.bodies) {
    const own = getPath(loadcase, joinPath(["part", body.name, "material"]));
    if (own || body.material) {
      out.push({ path: joinPath(["part", body.name, "material"]), from: own && own !== body.material ? "typed" : "design",
        words: "", value: nice(own ?? body.material) });
    }
  }
  for (const [part, sizes] of Object.entries(params)) {
    for (const [name, value] of Object.entries(sizes)) out.push({ path: joinPath([part, name]), from: "typed", words: "", value: String(value) });
  }
  return out;
}

export const HELD = { single: "One end", double: "Both ends" };
const AXIS = ["X", "Y", "Z"];
export function directionText(d) {
  if (d === "against_motion") return "against the motion";
  const v = d?.part ?? d;
  if (!Array.isArray(v)) return "";
  const at = v.findIndex((x) => Number(x) !== 0);
  const alone = v.filter((x) => Number(x) !== 0).length === 1;
  return `${alone ? `${Number(v[at]) < 0 ? "\u2212" : "+"}${AXIS[at]}` : v.map((x) => Number(x)).join(", ")}${d.part ? " of the part" : ""}`;
}

/** The value at `path` in a few words, or what stands in for it. */
export function valueText(state, path, unit = unitAt(state, path)) {
  const value = getPath(state.loadcase, path);
  const [table, name, key] = splitPath(path);
  if (!filled(value)) {
    if (table === "gear") {
      const given = gearSizes(state.design, state.loadcase?.gear?.[name], name)[key];
      if (given != null) return said(String(given), unit);
    }
    const u = usual(state, path);
    if (!u) return "";
    return u.used !== undefined ? `${said(u.used, unit)}${u.spread ? `, may be ${u.spread}` : ""}` : (u.words ?? "");
  }
  if (key === "direction" || name === "direction") return directionText(value);
  if (path === "drive.sweep") return value.map((v) => said(v, unit, state.design)).join(" to ");
  if (Array.isArray(value)) return value.map((v) => said(v, "mm", state.design)).join(", ");
  if (key === "type") return KINDS[value] ?? nice(value);
  if (key === "support") return HELD[value] ?? value;
  if (key === "pin_fixed_to") return cap(nice(design(state).joints.find((j) => j.name === name)?.[value] ?? value));
  if (typeof value === "string" && !unit && !/^[=\d.+-]/.test(value)) return cap(nice(value));
  return spoken(value, unit, state.design);
}

/** How many there are of each: {typed, design, assumed, missing}. */
export function tally(list) {
  const out = { typed: 0, design: 0, assumed: 0, missing: 0 };
  for (const { from } of list) out[from] += 1;
  return out;
}

// ---------------------------------------------------------------- what matters, before a test can say

const uncap = (s) => s.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase());
const usualName = (kind, name) => nice(name);

/** Names in one phrase. Those that differ only in their number are said together, "Planet pins",
 *  unless a person has given them names of their own. */
function phrase(list, call) {
  const stem = (n) => n.replace(/\[\d+\]$|_\d+$/, "");
  const said = [...new Set(list.map(stem))].flatMap((s) => {
    const of = list.filter((n) => stem(n) === s);
    return of.length > 1 && of.every((n) => call(n) === nice(n)) ? [plural(s)] : of.map(call);
  });
  return cap(andMore(said));
}

export const plural = (name) => {
  const words = nice(name);
  return /(s|x|ch|sh)$/.test(words) ? `${words}es` : /[^aeiou]y$/.test(words) ? `${words.slice(0, -1)}ies` : `${words}s`;
};

/**
 * The assumptions that matter most, by what commonly decides a test of this kind: [{path, title, said}].
 * Joints that rest on the same one are named together; `path` leads to the first of them.
 * `called(kind, name)` says what a joint is called, if not by its name in the design.
 */
export function worth(state, called = usualName) {
  const together = (list) => phrase(list, (n) => called("joint", n));
  const { loadcase = {}, schema, design: d } = state;
  if (!d || !schema) return [];
  const out = [];
  const say = (path, title, said) => out.push({ path, title, said });
  const joints = Object.entries(loadcase.joint ?? {}).filter(([, t]) => schema.interfaces?.[t.type]);
  const blank = (key, kinds) => joints.filter(([, t]) => kinds.includes(t.type) && !filled(t[key])).map(([n]) => n);
  const at = (name, key) => joinPath(["joint", name, key]);

  // What was guessed for one joint is one thing to look at.
  const guesses = new Map();
  for (const n of state.notes ?? []) {
    if (n.from !== "guess" || origin(state, n.path).from !== "assumed") continue;
    const [table, name, key] = splitPath(n.path);
    const about = key ? joinPath([table, name]) : n.path;
    guesses.set(about, [...(guesses.get(about) ?? []), n]);
  }
  for (const [about, [first, ...more]] of guesses) {
    const [table, name] = splitPath(about);
    if (!more.length) say(first.path, fieldName(first.path, d, schema, loadcase), [valueText(state, first.path), cap(first.why ?? "")].filter(Boolean).join(". "));
    else say(first.path, `${table === "joint" ? cap(called("joint", name)) : fieldName(about, d, schema, loadcase)}, ${more.length + 1} guesses`, cap(first.why ?? "Guessed from the drawing"));
  }
  if (sliding(state) && !filled(loadcase.drive?.at)) {
    say("drive.at", "Where the motor pushes", "On the joint's axis. Beside it the slide could jam");
  }

  // Friction and wear belong to two materials on each other, whatever joint they are at.
  const pairs = new Map();
  for (const [name, t] of joints) {
    const { roles = [], dims = {} } = schema.interfaces[t.type];
    if (roles.length < 2 || !("wear_rate" in dims) || !roles.every((r) => filled(t[r]))) continue;
    const lacks = ["friction", "wear_rate"].filter((k) => !filled(t[k]));
    if (!lacks.length) continue;
    const oiled = t.lubrication && t.lubrication !== "none" ? `, ${t.lubrication}` : "";
    const key = `${[...new Set(roles.map((r) => nice(t[r])))].sort().join(" on ")}${oiled}`;
    if (!pairs.has(key)) pairs.set(key, { path: at(name, lacks[0]), lacks: new Set(lacks) });
    lacks.forEach((k) => pairs.get(key).lacks.add(k));
  }
  for (const [key, { path, lacks }] of pairs) {
    const what = lacks.size > 1 ? "friction and wear" : lacks.has("friction") ? "friction" : "wear";
    say(path, `${key.includes(" on ") ? key : `${key} on ${key}`}, ${what}`,
      `By material${lacks.has("wear_rate") ? ". Wear can be ten times off" : ""}`);
  }
  const cooled = blank("h", ["plain_pin", "slider"]);
  if (cooled.length) say(at(cooled[0], "h"), `${together(cooled)}, cooling to the air`, "10 W/(m\u00b2\u00b7K), may be 5 to 25");
  if (hasEffort(loadcase.drive) && !filled(loadcase.drive.motor_speed)) {
    say("drive.motor_speed", "Speed of the motor with no load", "Not given, which flatters the motor");
  }
  for (const [i, load] of (loadcase.load ?? []).entries()) {
    const kind = "moment" in load ? "moment" : "force";
    if (loadcase.no_external_load || !filled(load[kind]) || isSpread(load[kind])) continue;
    say(`load.${i}.${kind}`, cap(nice(load.name ?? `load ${i + 1}`)), `${valueText(state, `load.${i}.${kind}`)}, taken as 20% more or less`);
  }
  if (loadcase.gravity !== false && !filled(loadcase.gravity?.direction)) say("gravity.direction", "Which way is down", "\u2212Z of the design");
  if (!filled(loadcase.duty?.ambient)) say("duty.ambient", "Room temperature", valueText(state, "duty.ambient"));
  const loses = joints.filter(([n]) => usual(state, at(n, "print_loss")) && !filled(getPath(loadcase, at(n, "print_loss")))).map(([n]) => n);
  if (loses.length) say(at(loses[0], "print_loss"), `${together(loses)}, clearance lost in printing`, "0.15 mm for one printed side, 0.25 mm for two");
  const bare = Object.entries(loadcase.gear ?? {}).filter(([, t]) => !filled(t.backlash)).map(([n]) => n);
  if (bare.length) {
    say(joinPath(["gear", bare[0], "backlash"]), `Backlash of ${bare.length === 1 ? "the gear pair" : `${bare.length} gear pairs`}`,
      "None, so teeth a little too close count as wedged");
  }
  const loose = blank("support", ["plain_pin"]);
  if (loose.length) say(at(loose[0], "support"), `How ${uncap(together(loose))} ${loose.length > 1 ? "are" : "is"} held`, "At one end only, the worse case");
  const unfixed = blank("pin_fixed_to", ["plain_pin"]);
  if (unfixed.length) say(at(unfixed[0], "pin_fixed_to"), `Which part holds ${uncap(together(unfixed))}`, "The part that moves");
  (loadcase.load ?? []).forEach((load, i) => {
    if (!loadcase.no_external_load && "force" in load && load.body && !filled(load.at)) {
      say(`load.${i}.at`, `Where ${uncap(nice(load.name ?? `load ${i + 1}`))} acts`, "At the zero point of the part");
    }
  });
  if (hasEffort(loadcase.drive) && !filled(loadcase.drive.static_friction)) {
    const { used, spread } = usual(state, "drive.static_friction");
    say("drive.static_friction", "Friction at rest", `${used} times friction in motion${spread ? `, may be ${spread}` : ""}`);
  }
  return out;
}

// ---------------------------------------------------------------- what will be left out

/** What the test will not assess, and what would let it: [{path, title, said}]. `path` is null where
 *  nothing that can be given would help. */
export function leftOut(state, called = usualName) {
  const together = (list, kind = "joint") => phrase(list, (n) => called(kind, n));
  const { loadcase = {}, schema, design: d } = state;
  if (!d || !schema) return [];
  const out = [];
  const say = (path, title, said) => out.push({ path, title, said });
  const { drive = {}, joint: table = {}, gear = {}, part = {} } = loadcase;
  const can = (kind) => Object.values(schema.interfaces ?? {}).some((k) => k.joints?.includes(kind));
  const at = (name, key) => joinPath(["joint", name, key]);
  const driven = d.joints.find((j) => j.name === drive.joint);

  if (!hasEffort(drive)) {
    say(sliding(state) ? "drive.motor_force" : "drive.motor_torque", "Whether the motor is strong enough",
      `Give its stall ${sliding(state) ? "force" : "torque"}, from the data sheet`);
  } else if (isServo(drive, driven) && !filled(drive.motor_travel)) {
    say("drive.motor_travel", "Whether the servo turns far enough", "Give its travel, from the data sheet");
  }
  if (!loadcase.output?.joint) say("output.joint", "Whether the right part gets where it should", "Say which joint should move, and how far");

  const open = d.joints.filter((j) => j.kind !== "fixed" && !table[j.name]?.type);
  const kindless = open.filter((j) => can(j.kind)).map((j) => j.name);
  if (kindless.length) say(at(kindless[0], "type"), together(kindless), "Say what kind of joint it is, such as a pin in a bush");
  const never = open.filter((j) => !can(j.kind));
  if (never.length) say(null, together(never.map((j) => j.name)), `${never.every((j) => j.kind === "ball") ? "Ball joints" : "Joints of this kind"} cannot be assessed yet`);
  const fixed = d.joints.filter((j) => j.kind === "fixed" && j.parent !== "world" && j.child !== "world" && !table[j.name]?.type).map((j) => j.name);
  if (fixed.length) say(at(fixed[0], "type"), together(fixed), "Say whether screws or a press fit hold them");

  const kinds = (kind) => Object.entries(table).filter(([, t]) => t.type === kind);
  const tight = [...kinds("plain_pin"), ...kinds("slider")].filter(([, t]) => !filled(t.clearance)).map(([n]) => n);
  if (tight.length) {
    say(at(tight[0], "clearance"), `Whether ${uncap(together(tight))} ${tight.length > 1 ? "move" : "moves"} freely`,
      kinds("slider").some(([n]) => tight.includes(n)) ? "Give the clearance" : "Give the clearance, unless the drawing shows it");
  }
  const slack = kinds("screw").filter(([, t]) => !filled(t.preload)).map(([n]) => n);
  if (slack.length) say(at(slack[0], "preload"), `Whether ${uncap(together(slack))} ${slack.length > 1 ? "work" : "works"} loose`, "Give the tightening force of one screw");
  const coarse = kinds("power_screw").filter(([n, t]) => !filled(t.pitch) && filled(t.lead) && !usual(state, at(n, "pitch"))).map(([n]) => n);
  if (coarse.length) say(at(coarse[0], "pitch"), `The thread of ${uncap(together(coarse))}`, "Give the thread pitch. The travel per turn is of several threads");

  const eyes = Object.entries(part).filter(([, t]) => t.type === "link" && !(filled(t.eye_width) && filled(t.edge)));
  if (eyes.length) {
    const [name, t] = eyes[0];
    say(joinPath(["part", name, filled(t.eye_width) ? "edge" : "eye_width"]), `Whether the ends of ${uncap(together(eyes.map(([n]) => n), "body"))} tear`,
      "Give the width across the hole, and the material beyond it");
  }
  const meshed = new Set(Object.values(gear).flatMap((t) => ["a", "b"].flatMap((s) => {
    const on = gearsOn(d, t[`joint_${s}`]);
    return t[`part_${s}`] ?? on.map((b) => b.name);
  })));
  const alone = d.bodies.filter((b) => isToothed(b) && !meshed.has(b.name)).map((b) => b.name);
  if (alone.length) say("gear", `The teeth of ${uncap(together(alone, "body"))}`, "Say which gears run together");
  const plastic = new Set((schema.materials ?? []).filter((m) => m.family === "polymer").map((m) => m.name));
  const soft = Object.values(gear).filter((t) => plastic.has(t.a) || plastic.has(t.b)).length;
  if (soft) say(null, `Cracks in the tooth faces, ${soft} gear pair${soft > 1 ? "s" : ""}`, "No data for these plastics is built in");
  const unchecked = d.bodies.filter((b) => !part[b.name]?.type).map((b) => b.name);
  if (unchecked.length) {
    say(joinPath(["part", unchecked[0], "type"]), `Strength of ${unchecked.length > 3 ? `${unchecked.length} parts` : uncap(together(unchecked, "body"))}`,
      "Check a part as a bar or a shaft");
  }
  return out;
}

// ---------------------------------------------------------------- alike joints and gear pairs

/** The name that copies share: "planet_pin" of "planet_pin[1]". */
export const useOf = (name) => name.replace(/\[\d+\]$/, "");

/**
 * The joints, gear pairs or parts that are made like `name`, itself among them: those that differ
 * only in their number, or that join the same two parts in the same way. {names, words} or null.
 */
export function alike(state, table, name) {
  const { design: d, loadcase = {} } = state;
  if (!d) return null;
  let found = [];
  if (table === "joint") {
    const own = d.joints.find((j) => j.name === name);
    if (!own) return null;
    const ends = (j) => [useOf(j.parent), useOf(j.child)].join("\n");
    const type = (j) => loadcase.joint?.[j.name]?.type;
    found = d.joints.filter((j) => j.kind === own.kind && (useOf(j.name) === useOf(name) || (ends(j) === ends(own) && type(j) === type(own))));
  } else if (table === "part") {
    const own = d.bodies.find((b) => b.name === name);
    found = d.bodies.filter((b) => useOf(b.name) === useOf(name) && b.part === own?.part);
  } else {
    const stem = (n) => useOf(n).replace(/_\d+$/, "");
    const inside = !!loadcase.gear?.[name]?.internal;
    found = Object.entries(loadcase.gear ?? {}).filter(([n, t]) => stem(n) === stem(name) && !!t.internal === inside).map(([n]) => ({ name: n }));
  }
  if (found.length < 2) return null;
  const list = found.map((x) => x.name);
  // What their names have in common names them all: hinge_left and hinge_right are hinges.
  const words = list.map((n) => useOf(n).split("_"));
  const common = words[0].slice(0, words[0].findIndex((w, i) => !words.every((o) => o[i] === w)) >>> 0).filter((w) => !/^\d+$/.test(w));
  const kind = { joint: "joints", part: "parts", gear: "gear pairs" }[table];
  const many = common.length ? plural(common.join("_")) : kind;
  const called = table === "gear" && common.length ? `${nice(common.join("_"))} pairs` : many;
  return { names: list, words: `${list.length === 2 ? "both" : `all ${list.length}`} ${called}`, called };
}

/** What `value`, given for `from`, is for the alike one called `to`: it keeps the sizes and names
 *  of its own parts, so "=planet[0].face" becomes "=planet[1].face". */
export function matched(state, table, from, to, value) {
  if (typeof value !== "string") return value;
  const [own, other] = [from, to].map((n) => /\[(\d+)\]$/.exec(n)?.[1]);
  const known = (n) => [...state.design.bodies, ...state.design.joints].some((x) => x.name === n);
  const [, lead, name, rest] = /^(=?)\s*([^.]*)(.*)$/.exec(value);
  if (own !== undefined && other !== undefined && name.endsWith(`[${own}]`)) {
    const swapped = name.replace(/\[\d+\]$/, `[${other}]`);
    if (known(name) && known(swapped)) return `${lead}${swapped}${rest}`;
  }
  if (table !== "joint") return value;
  const [a, b] = [from, to].map((n) => state.design.joints.find((j) => j.name === n));
  const side = ["parent", "child"].find((s) => a?.[s] === name);
  return side && b ? `${lead}${b[side]}${rest}` : value;
}

/** Whether the alike ones hold the same values now, each with the sizes of its own parts. */
export function agree(state, table, list) {
  const [first, ...rest] = list;
  const held = (n) => state.loadcase?.[table]?.[n] ?? {};
  const side = (n, v) => {
    const j = table === "joint" && state.design.joints.find((x) => x.name === n);
    return j && v === j.parent ? "parent" : j && v === j.child ? "child" : v;
  };
  const skip = table === "gear" ? ["joint_a", "joint_b", "part_a", "part_b"] : table === "part" ? ["from", "to", "inertia", "com"] : [];
  const keys = [...new Set(list.flatMap((n) => Object.keys(held(n))))].filter((k) => !skip.includes(k));
  return rest.every((n) => keys.every((k) => same(side(n, held(n)[k]), side(first, matched(state, table, first, n, held(first)[k])))));
}

export { requiredPaths };
