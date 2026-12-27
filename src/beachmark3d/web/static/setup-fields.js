// The plain logic of the setup panel: paths, quantities, what still needs an answer, and the
// words for values and problems. None of it needs a page.

import { cap, nice, unit as shownUnit } from "./text.js";

// ---- Paths ----

// A path is keys with dots between them. A name that holds a dot stands in quotes, as in TOML.
export function splitPath(path) {
  const keys = String(path).match(/"(?:[^"\\]|\\.)*"|[^.]+/g) ?? [];
  return keys.map((s) => (s.startsWith('"') && s.length > 1 ? JSON.parse(s) : s));
}

export const joinPath = (keys) =>
  keys.map((key) => (/^[\w-]+$/.test(key) ? key : JSON.stringify(String(key)))).join(".");

/** A path whose name was written without quotes, such as joint.press.crank_pin.d. */
export function quotePath(path) {
  const [, table, name, key] = /^(joint|gear|part|contact)\.([^"]+)\.(\w+)$/.exec(path) ?? [];
  return table ? joinPath([table, name, key]) : path;
}

export function getPath(object, path) {
  // Only what an object itself holds: a part or a joint may be called "constructor".
  return splitPath(path).reduce((at, key) => (at != null && Object.hasOwn(at, key) ? at[key] : undefined), object);
}

/** A copy of `object` with `value` at `path`; undefined removes the key. */
export function setPath(object, path, value) {
  const [key, ...rest] = splitPath(path);
  const copy = Array.isArray(object) ? [...object] : { ...object };
  if (rest.length) {
    const child = Object.hasOwn(copy, key) ? copy[key] : /^\d+$/.test(rest[0]) ? [] : {};
    copy[key] = setPath(child, joinPath(rest), value);
  } else if (value === undefined) delete copy[key];
  else copy[key] = value;
  return copy;
}

// ---- Quantities ----

// Exponents of length, mass, time, temperature, angle.
const BASE = {
  m: [1, 0, 0, 0, 0], inch: [1, 0, 0, 0, 0], in: [1, 0, 0, 0, 0], ft: [1, 0, 0, 0, 0],
  g: [0, 1, 0, 0, 0], lb: [0, 1, 0, 0, 0], t: [0, 1, 0, 0, 0],
  s: [0, 0, 1, 0, 0], min: [0, 0, 1, 0, 0], h: [0, 0, 1, 0, 0], hour: [0, 0, 1, 0, 0],
  hours: [0, 0, 1, 0, 0], day: [0, 0, 1, 0, 0], days: [0, 0, 1, 0, 0], year: [0, 0, 1, 0, 0],
  years: [0, 0, 1, 0, 0], K: [0, 0, 0, 1, 0], degC: [0, 0, 0, 1, 0], degF: [0, 0, 0, 1, 0],
  rad: [0, 0, 0, 0, 1], deg: [0, 0, 0, 0, 1], rev: [0, 0, 0, 0, 1], rpm: [0, 0, -1, 0, 1],
  Hz: [0, 0, -1, 0, 0], N: [1, 1, -2, 0, 0], kgf: [1, 1, -2, 0, 0], lbf: [1, 1, -2, 0, 0],
  Pa: [-1, 1, -2, 0, 0], psi: [-1, 1, -2, 0, 0], J: [2, 1, -2, 0, 0], W: [2, 1, -3, 0, 0],
  "%": [0, 0, 0, 0, 0],
};
const PREFIXABLE = new Set(["m", "g", "s", "N", "Pa", "J", "W", "Hz"]);
const SLIPS = { Nm: "N*m", Nmm: "N*mm", sec: "s", hr: "h", hrs: "h", mins: "min", C: "degC",
  RPM: "rpm", degree: "deg", degrees: "deg", Mpa: "MPa", KN: "kN" };
const NUMBER = String.raw`[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?`;

/** The dimensions of a unit such as "N*m" or "mm3/N/m", or null if it is not one. */
export function unitDims(unit) {
  const dims = [0, 0, 0, 0, 0];
  const text = String(unit).trim();
  if (!text) return dims;
  const token = /\s*([*/·-]?)\s*([A-Za-zµ%]+)(?:\^?(\d))?/y;
  while (token.lastIndex < text.length) {
    const m = token.exec(text);
    if (!m) return null;
    const [, op, name, power] = m;
    const short = name.slice(1);
    const base = BASE[name] ?? (/^[nuµmckMG]/.test(name) && PREFIXABLE.has(short) && BASE[short]);
    if (!base) return null;
    const p = Number(power ?? 1) * (op === "/" ? -1 : 1);
    base.forEach((e, i) => (dims[i] += e * p));
  }
  return dims;
}

const sameDims = (a, b) => a && b && a.every((e, i) => e === b[i]);

// A value with the least and the most it may be: "25 (15 to 35)".
const RANGE = /^([^()]+?)\s*\(\s*([^()]+?)\s+to\s+([^()]+?)\s*\)$/;

/**
 * Read what was typed into a field whose unit is `unit`.
 * Returns {kind: "empty"|"number"|"ref"|"bad", number, unit, ref, message}.
 */
export function parseQuantity(text, unit = "") {
  const raw = String(text ?? "").trim();
  if (!raw) return { kind: "empty" };
  const range = raw.match(RANGE);
  if (range) {
    const [value, low, high] = range.slice(1).map((s) => parseQuantity(s, unit));
    const bad = [value, low, high].find((read) => read.kind === "bad");
    return bad ?? { ...value, low: low.number, high: high.number };
  }
  if (/[()]/.test(raw)) return { kind: "bad", message: "Write a range as 25 (15 to 35)" };
  const [main, spread, extra] = raw.split(/\+\/-|±/).map((s) => s.trim());
  if (extra !== undefined) return { kind: "bad", message: "Give one +/- spread" };
  if (main.startsWith("=")) {
    const ref = main.slice(1).trim();
    return ref.includes(".")
      ? { kind: "ref", ref }
      : { kind: "bad", message: "Write =part.size, such as =rod.thick" };
  }
  const m = main.match(new RegExp(`^(${NUMBER})\\s*(.*)$`));
  if (!m) return { kind: "bad", message: `'${main}' is not a number` };
  const [, number, given] = m;
  if (/^[\d,_]/.test(given)) {
    return { kind: "bad", message: "Write one number with a decimal point, then the unit" };
  }
  if (given) {
    if (SLIPS[given]) return { kind: "bad", message: `Write ${SLIPS[given]} instead of ${given}` };
    const dims = unitDims(given);
    if (!dims) return { kind: "bad", message: `'${given}' is not a unit` };
    if (!sameDims(dims, unitDims(unit))) {
      return { kind: "bad", message: unit ? `Needs a unit like ${unit}` : "Takes no unit" };
    }
  }
  return { kind: "number", number: Number(number), unit: given || unit };
}

/** What to keep in the load case: a bare number gets the unit shown beside the field. */
export function storedText(text, unit = "") {
  const raw = String(text ?? "").trim();
  if (!raw) return undefined;
  const range = raw.match(RANGE);
  if (range) {
    const [value, low, high] = range.slice(1).map((s) => storedText(s, unit));
    return { value, low, high };
  }
  const [main, spread] = raw.split(/\s*(?:\+\/-|±)\s*/);
  const bare = new RegExp(`^${NUMBER}$`);
  if (!unit || !bare.test(main)) return raw;
  if (spread === undefined) return `${main} ${unit}`;
  return `${main} ${unit} +/- ${bare.test(spread) ? `${spread} ${unit}` : spread}`;
}

/** How a stored value is shown: the number alone when it is in the field's own unit. */
export function shownText(stored, unit = "") {
  if (stored == null) return { text: "", suffix: unit };
  const value = typeof stored === "object" ? stored.value : stored;
  const raw = String(value ?? "");
  const m = raw.match(new RegExp(`^(${NUMBER})\\s*(.*)$`));
  if (m && (m[2] === unit || !m[2])) return { text: m[1], suffix: unit };
  return { text: raw, suffix: "" };
}

/**
 * A stored value as a field shows it: `rest` while nobody is in the field, `full` to edit it,
 * `spread` as the quiet words behind the number, and `ref` when it follows a size of the design.
 */
export function display(stored, unit = "", design = null) {
  const short = (v) => shownText(v, unit).text;
  let value = typeof stored === "object" && stored ? stored.value : stored;
  let spread = "";
  let tail = "";
  if (stored && typeof stored === "object") {
    const { low, high } = stored;
    if ((low ?? high) != null) {
      // Only a range with both ends can be typed; one end alone stands behind the number.
      spread = low == null ? `up to ${short(high)}` : high == null ? `from ${short(low)}` : `${short(low)} to ${short(high)}`;
      if (low != null && high != null) tail = ` (${spread})`;
    }
  }
  const [main, plus] = String(value ?? "").split(/\s*(?:\+\/-|±)\s*/);
  if (plus !== undefined) {
    value = main;
    spread = `± ${short(plus)}`;
    tail = ` +/- ${short(plus)}`;
  }
  const shown = shownText(value, unit);
  const out = { rest: shown.text, full: `${shown.text}${tail}`, spread, unit: shown.suffix, ref: null };
  if (!shown.text.startsWith("=")) return out;
  const found = resolveRef(design, shown.text.slice(1).trim());
  if (!found) return out;
  const own = !found.unit || found.unit === unit;
  return { ...out, rest: `${found.value}${own ? "" : ` ${found.unit}`}`, unit: own ? unit : "", ref: shown.text.slice(1).trim() };
}

/** Whether a value comes with a range or a spread, where only one number may be taken. */
export const isSpread = (stored) =>
  typeof stored === "object" ? stored != null && (stored.low ?? stored.high) != null : /\+\/-|±/.test(stored ?? "");

/** What to store when `value` is typed over `stored`: a bound that stands alone is not in the field, so it stays. */
export function keepBound(stored, value) {
  const one = typeof stored === "object" && stored && (stored.low == null) !== (stored.high == null);
  if (!one || typeof value !== "string" || /\+\/-|±|^=/.test(value)) return value;
  const { low, high } = stored;
  return low == null ? { value, high } : { value, low };
}

/** A load turned into a force or a moment. `kept` holds what each kind had, for the way back. */
export function switchKind(load, kind, kept = {}) {
  const { force, moment, ...rest } = load;
  const was = "moment" in load ? "moment" : "force";
  kept[was] = load[was];
  return { ...rest, [kind]: kept[kind] };
}

/** A value with its unit and whatever range it has, for a line of words. */
export function spoken(stored, unit = "", design = null) {
  const { spread } = display(stored, unit, design);
  return [said(stored, unit, design), spread && `(${spread})`].filter(Boolean).join(" ");
}

/** A value with its unit, for the line that sums up a closed group. */
export function said(stored, unit = "", design = null) {
  const { rest, unit: suffix } = display(stored, unit, design);
  if (!rest) return "";
  const u = shownUnit(suffix);
  return `${rest}${u && u !== "°" ? " " : ""}${u}`;
}

export function resolveRef(design, ref) {
  for (const body of design?.bodies ?? []) {
    if (!ref.startsWith(`${body.name}.`)) continue;
    const param = body.params?.find((p) => p.name === ref.slice(body.name.length + 1));
    if (param) return param;
  }
  return null;
}

// ---- What still needs an answer ----

// A part with teeth says so in `gear`, or at least has a size called teeth.
export const isToothed = (body) =>
  !!body?.gear || body?.params?.some((p) => p.name === "gear.teeth" || p.name === "teeth");

/** The parts a joint turns: its child and whatever is fixed to that. */
function turned(design, joint) {
  const found = [design?.joints?.find((j) => j.name === joint)?.child].filter(Boolean);
  for (const here of found) {
    for (const j of design.joints) {
      if (j.kind !== "fixed") continue;
      const other = j.parent === here ? j.child : j.child === here ? j.parent : null;
      if (other && other !== "world" && !found.includes(other)) found.push(other);
    }
  }
  return found;
}

export function gearsOn(design, joint) {
  const names = turned(design, joint);
  return (design?.bodies ?? []).filter((b) => names.includes(b.name) && isToothed(b));
}

/** The sizes of a gear mesh that the toothed parts already give, as {key: param}. */
export function gearSizes(design, table, name) {
  const out = {};
  // A mesh the design was read with takes its tooth sizes from the two parts.
  if (design?.meshes?.some((m) => m.name === name)) {
    for (const key of ["teeth_a", "teeth_b", "module", "pressure_angle"]) out[key] = null;
  }
  for (const side of ["a", "b"]) {
    const gears = gearsOn(design, table?.[`joint_${side}`]);
    const gear = gears.find((b) => b.name === table?.[`part_${side}`]) ??
      (gears.length === 1 ? gears[0] : null);
    for (const [key, value] of Object.entries(gear?.gear ?? {})) {
      out[key === "teeth" ? `teeth_${side}` : key] = value;
    }
  }
  return out;
}

const filled = (v) => v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && !v.length);

export const isSweep = (drive) => drive?.sweep !== undefined || drive?.stroke_time !== undefined;

/** Paths a test cannot do without, answered or not. */
export function requiredPaths(loadcase, schema, sweep = isSweep(loadcase?.drive), design = null) {
  const paths = ["drive.joint"];
  paths.push(...(sweep ? ["drive.sweep", "drive.stroke_time"] : ["drive.speed"]), "duty.life");
  if (!loadcase?.no_external_load) {
    const loads = loadcase?.load ?? [];
    if (!loads.length) paths.push("load");
    loads.forEach((load, i) => {
      paths.push(`load.${i}.body`, `load.${i}.${"moment" in load ? "moment" : "force"}`, `load.${i}.direction`);
    });
  }
  for (const [name, joint] of Object.entries(loadcase?.joint ?? {})) {
    for (const [key, dim] of Object.entries(schema?.interfaces?.[joint.type]?.dims ?? {})) {
      if (dim.required && !filled(dim.default)) paths.push(joinPath(["joint", name, key]));
    }
  }
  const tables = [
    ...Object.entries(loadcase?.gear ?? {}).map(([n, t]) => {
      const given = gearSizes(design, t, n);
      const dims = Object.entries(schema?.gears?.dims ?? {}).filter(([key]) => !(key in given));
      return [joinPath(["gear", n]), ["joint_a", "joint_b"], Object.fromEntries(dims)];
    }),
    ...Object.entries(loadcase?.part ?? {}).filter(([, t]) => t.type).map(([n, t]) =>
      [joinPath(["part", n]), ["from", "to"], schema?.members?.[t.type]?.dims]),
  ];
  for (const [base, ends, dims] of tables) {
    const needed = Object.entries(dims ?? {}).filter(([, d]) => d.required && !filled(d.default));
    paths.push(...[...ends, ...needed.map(([key]) => key)].map((key) => `${base}.${key}`));
  }
  return paths;
}

export function isAnswered(loadcase, path) {
  if (path === "load" || path === "no_external_load") {
    return !!loadcase?.no_external_load || filled(loadcase?.load);
  }
  const value = getPath(loadcase, path);
  // A word where a number belongs is not an answer.
  if (NUMBERS.test(path) && [value].flat().some((v) => typeof v === "string" && !/^\s*(=|[-+]?\.?\d)/.test(v))) return false;
  return filled(value);
}
const NUMBERS = /^(drive\.(?!joint)|duty\.|load\.\d+\.(force|moment)$)/;

// An ask stops counting when the choices made since leave no place for its answer.
function applies(loadcase, schema, path, sweep) {
  const [head, name, key] = splitPath(path);
  if (head === "drive") {
    if (name === "speed") return !sweep;
    if (name === "sweep" || name === "stroke_time") return sweep;
  }
  if (head === "load" && name !== undefined) return !loadcase?.no_external_load;
  if (head !== "joint" || !key) return true;
  const spec = schema?.interfaces?.[loadcase?.joint?.[name]?.type];
  if (!spec || key === "type") return true;
  return key in (spec.dims ?? {}) || key in (spec.options ?? {}) || (spec.roles ?? []).includes(key);
}

/** {done, total, open}: the asks and the required fields, and which of them are still blank. */
export function progress(asks, loadcase, schema, sweep = isSweep(loadcase?.drive), design = null) {
  const asked = (asks ?? []).map((a) => a.path).filter((p) => applies(loadcase, schema, p, sweep));
  const all = [...new Set([...asked, ...requiredPaths(loadcase, schema, sweep, design)])];
  const open = all.filter((p) => !isAnswered(loadcase, p));
  return { done: all.length - open.length, total: all.length, open };
}

/** The field a problem sentence names, as a path, or null. */
export function linkProblem(text) {
  const load = text.match(/\[\[load\]\](?: (\d+))?(?: \([^)]*\))?(?:\.(\w+))?/);
  if (load) {
    if (!load[1]) return "load";
    const key = load[2] ?? text.match(/: (\w+) is missing/)?.[1];
    return ["load", Number(load[1]) - 1, key].filter((x) => x !== undefined).join(".");
  }
  const table = text.match(/\[((?:"[^"]*"|[\w-]+)(?:\.(?:"[^"]*"|[\w-]+))*)\](?:\.([\w.]+))?/);
  if (!table) return /\bno_external_load\b/.test(text) ? "load" : null;
  const key = table[2] ?? text.match(/: (\w+) is missing/)?.[1];
  return key ? `${table[1]}.${key}` : table[1];
}
export { linkProblem as problemPath };

// What the checks say in the words of a file, said in the words of the fields.
const SAID = [
  [/^body is missing.*/, "choose the part it acts on"],
  [/^joint is missing.*/, "choose the joint the motor moves"],
  [/^type is missing.*/, "choose what is at this joint"],
  [/^life is missing.*/, "enter how long it should run"],
  [/^joint_[ab] is missing.*/, "choose the joint it turns with"],
  [/^unknown (\w+) ('[^']*').*/, "there is no $1 called $2"],
  [/^cannot read ('[^']*').*/, "$1 is not a number"],
  [/^must be 'against_motion'.*/, "choose a direction"],
  [/^give exactly one of force or moment/, "enter a force or a moment"],
];

/** What a problem sentence says, without the name of the table it starts with. */
export function problemText(text) {
  if (/\bno_external_load\b/.test(text)) return "No load given. Add one, or switch on Nothing pushes on it";
  const bare = text.replace(/^(?:\[\[load\]\](?: \d+)?(?: \([^)]*\))?(?:\.\w+)?|\[[^\]]*\](?:\.[\w.]+)?):\s*/, "");
  const [pattern, words] = SAID.find(([p]) => p.test(bare)) ?? [];
  return cap(nice(pattern ? bare.replace(pattern, words) : bare));
}

// ---- What a field is called ----

export const KINDS = {
  plain_pin: "Pin in a bush",
  slider: "Slide on a rail",
  rolling_bearing: "Ball or roller bearing",
  power_screw: "Lead screw and nut",
  screw: "Held by screws",
  press_fit: "Pressed fit",
  link: "Link or bar",
  shaft: "Shaft",
};

const DRIVE = {
  joint: "Driven joint", speed: "Speed", sweep: "Sweep", stroke_time: "Time for one stroke",
  motor_torque: "Motor torque", motor_force: "Motor force",
};
const DUTY = { life: "Time wanted", ambient: "Room temperature" };
const LOAD = { body: "Acts on", at: "Where", force: "Force", moment: "Moment", direction: "Direction", name: "Name" };
const END = { from: "Joint at one end", to: "Joint at the other", type: "Kind",
  joint_a: "First gear turns with", joint_b: "Second gear turns with" };

/** A field by the name the panel gives it, with what it belongs to: "Press force, Force". */
export function fieldLabel(path, loadcase = {}, schema = {}) {
  const [head, name, key] = splitPath(path);
  const named = (...words) => words.filter(Boolean).join(", ");
  if (head === "drive") return named("Drive", DRIVE[name]);
  if (head === "duty") return named("Running time", DUTY[name]);
  if (head === "load") {
    if (name === undefined) return "Loads";
    const load = loadcase.load?.[name]?.name ?? `load ${Number(name) + 1}`;
    return named(cap(load), LOAD[key]);
  }
  const specs = head === "gear" ? schema?.gears
    : head === "part" ? schema?.members?.[loadcase.part?.[name]?.type]
    : schema?.interfaces?.[loadcase.joint?.[name]?.type];
  const word = key && (specs?.dims?.[key]?.label ?? specs?.options?.[key]?.label ?? END[key] ??
    (specs?.roles?.includes(key) || head === "gear" ? `${cap(nice(key))} material` : cap(nice(key))));
  return named(head === "gear" ? "Gear pair" : cap(nice(name ?? head)), word);
}

/** Every problem of the last answer as {path, label, text}; path is null if no field holds it. */
export function problemList(app) {
  const { problems = [], loadcase, schema } = app.state;
  return problems.map((text) => {
    // A file that was not used says nothing about the fields as they are now.
    const path = text.includes("was not used:") ? null : linkProblem(text);
    return path
      ? { path: quotePath(path), label: fieldLabel(quotePath(path), loadcase, schema), text: problemText(text) }
      : { path, label: "", text };
  });
}

// ---- A group in one line ----

export function driveSummary(drive = {}, design = null) {
  if (!drive.joint) return "";
  const slides = design?.joints?.find((j) => j.name === drive.joint)?.kind === "prismatic";
  const [speed, span, effort] = slides ? ["mm/s", "mm", "motor_force"] : ["rpm", "deg", "motor_torque"];
  const motion = isSweep(drive)
    ? [drive.sweep?.map((v) => said(v, span, design)).join(" to "), said(drive.stroke_time, "s", design)].filter(Boolean).join(" in ")
    : said(drive.speed, speed, design);
  return [cap(nice(drive.joint)), motion, said(drive[effort], slides ? "N" : "N*m", design)].filter(Boolean).join(", ");
}

export function loadSummary(loadcase, design = null) {
  if (loadcase?.no_external_load) return "nothing pushes on it";
  return (loadcase?.load ?? []).map((load, i) => {
    const kind = "moment" in load ? "moment" : "force";
    return [cap(load.name ?? `load ${i + 1}`), said(load[kind], kind === "force" ? "N" : "N*m", design)].filter(Boolean).join(" ");
  }).join(", ");
}

export function dutySummary(duty = {}) {
  const unit = /min/.test(duty.life ?? "") ? "min" : "h";
  return [said(duty.life, unit), said(duty.ambient, "degC")].filter(Boolean).join(", ");
}
