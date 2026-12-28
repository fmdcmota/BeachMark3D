// The plain logic of the setup panel: paths, quantities, what still needs an answer, and the
// words for values and problems. None of it needs a page.

import { cap, nice, unit as shownUnit } from "./text.js";
import { plain } from "./typed.js";
import { say, shown as converted, typedUnit } from "./inch.js";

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

// Each unit as [how much of the base unit it is, exponents of length, mass, time, temperature,
// angle], as units.py has them.
const G = 9.80665;
const UNITS = {
  m: [1, 1, 0, 0, 0, 0], inch: [0.0254, 1, 0, 0, 0, 0], in: [0.0254, 1, 0, 0, 0, 0], ft: [0.3048, 1, 0, 0, 0, 0],
  g: [1e-3, 0, 1, 0, 0, 0], lb: [0.45359237, 0, 1, 0, 0, 0], oz: [0.028349523125, 0, 1, 0, 0, 0], t: [1e3, 0, 1, 0, 0, 0],
  s: [1, 0, 0, 1, 0, 0], min: [60, 0, 0, 1, 0, 0], h: [3600, 0, 0, 1, 0, 0], hour: [3600, 0, 0, 1, 0, 0],
  hours: [3600, 0, 0, 1, 0, 0], day: [86400, 0, 0, 1, 0, 0], days: [86400, 0, 0, 1, 0, 0],
  year: [31557600, 0, 0, 1, 0, 0], years: [31557600, 0, 0, 1, 0, 0],
  K: [1, 0, 0, 0, 1, 0], degC: [1, 0, 0, 0, 1, 0], degF: [5 / 9, 0, 0, 0, 1, 0],
  rad: [1, 0, 0, 0, 0, 1], deg: [Math.PI / 180, 0, 0, 0, 0, 1], rev: [2 * Math.PI, 0, 0, 0, 0, 1],
  rpm: [Math.PI / 30, 0, 0, -1, 0, 1], Hz: [1, 0, 0, -1, 0, 0],
  N: [1, 1, 1, -2, 0, 0], kgf: [G, 1, 1, -2, 0, 0], lbf: [4.4482216152605, 1, 1, -2, 0, 0],
  Pa: [1, -1, 1, -2, 0, 0], psi: [6894.757293168, -1, 1, -2, 0, 0], J: [1, 2, 1, -2, 0, 0], W: [1, 2, 1, -3, 0, 0],
  "%": [0.01, 0, 0, 0, 0, 0],
};
// What a temperature of 0 in the unit is in kelvin.
const OFFSET = { degC: 273.15, degF: 273.15 - (32 * 5) / 9 };
const PREFIX = { n: 1e-9, u: 1e-6, µ: 1e-6, m: 1e-3, c: 1e-2, k: 1e3, M: 1e6, G: 1e9 };
const PREFIXABLE = new Set(["m", "g", "s", "N", "Pa", "J", "W", "Hz"]);
const SLIPS = { Nm: "N*m", Nmm: "N*mm", sec: "s", hr: "h", hrs: "h", mins: "min", C: "degC",
  RPM: "rpm", degree: "deg", degrees: "deg", Mpa: "MPa", KN: "kN" };
const NUMBER = String.raw`[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?`;
// How a servo's speed is written: the time it takes to turn 60 degrees.
const TIMED = /^s(?:ec)?\s*\/\s*60\s*(?:deg|°)$/;
export const SERVO_SPEED = "s/60 deg";

const sameDims = (a, b) => a && b && a.every((e, i) => e === b[i]);

/** {factor, dims} of a unit such as "N*m" or "mm3/N/m", or null if it is not one. */
function unitOf(unit) {
  const dims = [0, 0, 0, 0, 0];
  let factor = 1;
  const text = String(unit).trim();
  if (!text) return { factor, dims };
  if (TIMED.test(text)) return { factor, dims: [0, 0, -1, 0, 1], timed: true };
  const token = /\s*([*/·-]?)\s*([A-Za-zµ%]+)(?:\^?(\d))?/y;
  while (token.lastIndex < text.length) {
    const m = token.exec(text);
    if (!m) return null;
    const [, op, name, power] = m;
    const short = name.slice(1);
    const own = Object.hasOwn(UNITS, name) ? UNITS[name] : null;
    const base = own ?? (PREFIXABLE.has(short) && Object.hasOwn(PREFIX, name[0]) ? UNITS[short] : null);
    if (!base) return null;
    const p = Number(power ?? 1) * (op === "/" ? -1 : 1);
    factor *= (own ? base[0] : PREFIX[name[0]] * base[0]) ** p;
    base.slice(1).forEach((e, i) => (dims[i] += e * p));
  }
  // Servo makers write kg*cm and oz*in for the torque of that weight on that arm.
  if (sameDims(dims, [1, 1, 0, 0, 0])) return { factor: factor * G, dims: [2, 1, -2, 0, 0] };
  return { factor, dims };
}

export const unitDims = (unit) => unitOf(unit)?.dims ?? null;

const round = (x) => Number(x.toPrecision(6));
const fail = (message) => {
  throw new Error(message);
};

/** A sum such as "1 in + 5", as a number of the unit of the field. */
function evaluate(text, unit) {
  const field = unitOf(unit);
  const part = new RegExp(String.raw`\s*(?:((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(\s*${WORDS})?|([-+*/()]))`, "y");
  const parts = [];
  const source = text.trim();
  while (part.lastIndex < source.length) {
    const m = part.exec(source) ?? fail(`Cannot read '${source}'`);
    parts.push(m[3] ?? { x: Number(m[1]), unit: m[2]?.trim() });
  }
  let at = 0;
  // A number without a unit is a plain factor, and takes the unit of the field when added.
  const value = ({ x, unit: given }) => {
    if (!given) return { x, dims: null };
    if (SLIPS[given]) fail(`Write ${SLIPS[given]} instead of ${given}`);
    const u = unitOf(given) ?? fail(`'${given}' is not a unit`);
    if (given in OFFSET && parts.length > 1) fail("Write one temperature, without a sum");
    return { x: x * u.factor + (OFFSET[given] ?? 0), dims: u.dims };
  };
  const atom = () => {
    const next = parts[at++];
    if (next === "-" || next === "+") {
      const inner = atom();
      return { ...inner, x: next === "-" ? -inner.x : inner.x };
    }
    if (next === "(") {
      const inner = sum();
      if (parts[at++] !== ")") fail("A bracket is not closed");
      return inner;
    }
    return typeof next === "object" ? value(next) : fail(`Cannot read '${source}'`);
  };
  const product = () => {
    let out = atom();
    while (parts[at] === "*" || parts[at] === "/") {
      const times = parts[at++] === "*";
      const below = parts[at];
      const b = atom();
      if (!times && !out.dims && below.unit && b.dims) {
        // A fraction with its unit behind it, as in "3/8 in".
        out = { x: (out.x / below.x) * (b.x / below.x), dims: b.dims };
      } else if (times) {
        if (out.dims && b.dims) fail("Two values with units cannot be multiplied");
        out = { x: out.x * b.x, dims: out.dims ?? b.dims };
      } else {
        if (b.dims && !sameDims(out.dims, b.dims)) fail("Cannot divide by that unit");
        out = { x: out.x / b.x, dims: b.dims ? null : out.dims };
      }
    }
    return out;
  };
  const inField = (v) => (v.dims ? v.x : v.x * field.factor + (OFFSET[unit] ?? 0));
  function sum() {
    let out = product();
    while (parts[at] === "+" || parts[at] === "-") {
      const sign = parts[at++] === "+" ? 1 : -1;
      const b = product();
      if (!out.dims && !b.dims) out = { x: out.x + sign * b.x, dims: null };
      else {
        if (out.dims && b.dims && !sameDims(out.dims, b.dims)) fail("Cannot add different kinds of unit");
        out = { x: inField(out) + sign * inField(b), dims: out.dims ?? b.dims };
      }
    }
    return out;
  }
  const out = sum();
  if (at < parts.length) fail(`Cannot read '${source}'`);
  if (!Number.isFinite(out.x)) fail("Cannot divide by zero");
  if (!out.dims) return round(out.x);
  if (!sameDims(out.dims, field.dims)) fail(unit ? `Needs a unit like ${unit}` : "Takes no unit");
  return round((out.x - (OFFSET[unit] ?? 0)) / field.factor);
}

// A value with the least and the most it may be: "25 (15 to 35)".
const RANGE = /^([^()]+?)\s*\(\s*([^()]+?)\s+to\s+([^()]+?)\s*\)$/;
// A unit, or units joined by * / - as in N*m: what may stand behind one number.
const WORDS = String.raw`[A-Za-zµ%]+\^?\d?(?:(?:\s*[*/·]\s*|-)[A-Za-zµ%]+\^?\d?)*`;
const SINGLE = new RegExp(`^(${NUMBER})\\s*(s(?:ec)?\\s*/\\s*60\\s*(?:deg|°)|${WORDS})?$`);

/**
 * Read what was typed into a field whose unit is `unit`.
 * Returns {kind: "empty"|"number"|"ref"|"bad", number, unit, ref, message}, the number in `unit`.
 */
export function parseQuantity(text, unit = "") {
  // In inch units a bare number is of the unit shown beside the field. What comes back is in `unit`.
  const other = typedUnit(unit);
  if (other === unit) return parseSi(text, unit);
  const typed = plain(String(text ?? "").trim());
  if (new RegExp(`^${NUMBER}\\s*(?:${WORDS})$`).test(typed)) return parseSi(text, unit);
  const read = parseSi(text, other);
  if (read.kind !== "number") return read;
  const back = (x) => (x === undefined ? x : round(x / converted(1, unit)));
  return { ...read, number: back(read.number), unit,
    ...(read.low === undefined ? {} : { low: back(read.low), high: back(read.high) }) };
}

function parseSi(text, unit) {
  const raw = plain(String(text ?? "").trim());
  if (!raw) return { kind: "empty" };
  const range = raw.match(RANGE);
  if (range) {
    const [value, low, high] = range.slice(1).map((s) => parseSi(s, unit));
    const bad = [value, low, high].find((read) => read.kind === "bad");
    return bad ?? { ...value, low: low.number, high: high.number };
  }
  const [main, spread, extra] = raw.split(/\+\/-|±/).map((s) => s.trim());
  if (extra !== undefined) return { kind: "bad", message: "Give one +/- spread" };
  if (main.startsWith("=")) {
    const ref = main.slice(1).trim();
    return ref.includes(".")
      ? { kind: "ref", ref }
      : { kind: "bad", message: "Write =part.size, such as =rod.thick" };
  }
  if (/\d,\d/.test(main)) return { kind: "bad", message: `Write ${main.replace(",", ".")}` };
  const [, number, given] = main.match(SINGLE) ?? [];
  // A servo's speed stays as the data sheet has it, or turns a speed into that time.
  const timed = TIMED.test(given ?? "");
  if (number !== undefined && (timed || unit === SERVO_SPEED)) {
    const speed = given && !timed ? unitOf(given) : null;
    if (spread !== undefined) return { kind: "bad", message: "Takes one value, without a spread" };
    if (given && !timed && !sameDims(speed?.dims, unitDims("rpm"))) return { kind: "bad", message: "Needs a time for 60 degrees" };
    if (timed && !sameDims(unitDims(unit), unitDims("rpm"))) return { kind: "bad", message: `Needs a unit like ${unit}` };
    // 60 degrees in t seconds is 10 / t revolutions a minute, and back again.
    const turned = speed || (timed && unit !== SERVO_SPEED);
    const n = turned ? round(10 / (Number(number) * (speed ? speed.factor / UNITS.rpm[0] : 1))) : Number(number);
    return { kind: "number", number: n, unit: unit || SERVO_SPEED };
  }
  try {
    if (number !== undefined && (!given || given.trim() === unit)) return { kind: "number", number: Number(number), unit };
    return { kind: "number", number: evaluate(main, unit), unit };
  } catch (error) {
    return { kind: "bad", message: error.message };
  }
}

// Units of torque that stay as written, as a data sheet has them.
const KEPT = new Set(["N*m", "kg*cm", "oz*in"]);

/** What to keep in the load case: a bare number gets the unit shown beside the field. */
export function storedText(text, unit = "") {
  const raw = plain(String(text ?? "").trim());
  if (!raw) return undefined;
  const range = raw.match(RANGE);
  if (range) {
    const [value, low, high] = range.slice(1).map((s) => storedText(s, unit));
    return { value, low, high };
  }
  const [main, spread] = raw.split(/\s*(?:\+\/-|±)\s*/);
  const bare = new RegExp(`^${NUMBER}$`);
  const beside = typedUnit(unit);
  let value = main;
  if (bare.test(main)) value = unit ? `${main} ${beside}` : main;
  else {
    const [, number, given] = main.match(SINGLE) ?? [];
    // One number with its unit stays as written; a sum is worked out. A servo's speed and the
    // units of a data sheet are spelled one way, so that the field knows them again.
    const named = given?.replace(/[·-]/, "*");
    const read = parseQuantity(main, unit);
    if (KEPT.has(unit) && KEPT.has(named)) value = `${number} ${named}`;
    else if (read.kind === "number" && (!given || unit === SERVO_SPEED)) {
      value = unit ? `${read.number} ${unit}` : String(read.number);
    }
  }
  if (spread === undefined) return value;
  return `${value} +/- ${bare.test(spread) && unit ? `${spread} ${beside}` : spread}`;
}

const decimals = (text) => (/\.(\d+)/.exec(text)?.[1].length ?? 0);

/** A field after `by` steps of the arrows: each one in the second figure, or `step` if given. */
export function stepped(text, unit, by, step) {
  const raw = String(text).trim();
  // Only the number itself moves; a range or a spread behind it stays.
  let [, lead, tail = ""] = new RegExp(`^(${NUMBER})(\\s*(?:\\(.*|±.*|\\+\\/-.*|[A-Za-zµ%].*))?$`).exec(raw) ?? [];
  if (lead === undefined) {
    const read = parseQuantity(raw, typedUnit(unit));
    if (read.kind !== "number") return text;
    lead = String(read.number);
  }
  const start = Number(lead);
  const size = step ?? 10 ** (start ? Math.floor(Math.log10(Math.abs(start)) - 1) : -1);
  const next = start + by * size;
  const places = Math.max(decimals(lead), decimals(String(round(size * Math.min(1, Math.abs(by))))));
  return `${Number(next.toFixed(places))}${tail}`;
}

/** How a stored value is shown: the number alone when it is in the field's own unit. */
export function shownText(stored, unit = "") {
  const out = writtenText(stored, unit);
  const other = typedUnit(unit);
  if (other === unit) return out;
  const suffix = out.suffix === unit ? other : out.suffix;
  if (stored == null || !out.text || out.text.startsWith("=")) return { ...out, suffix };
  const read = parseSi(out.text, unit);
  if (read.kind !== "number") return { ...out, suffix };
  return { text: String(Number(converted(read.number, unit).toPrecision(4))), suffix: other };
}

function writtenText(stored, unit) {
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
  const rest = own ? shownText(String(found.value), unit).text : say(`${found.value} ${found.unit}`);
  return { ...out, rest, unit: own ? typedUnit(unit) : "", ref: shown.text.slice(1).trim() };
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

/** Which way is down, in a few words: "-Z, assumed". */
export function gravitySummary(gravity) {
  if (gravity === false) return "no weight";
  const d = gravity?.direction;
  if (!d) return "\u2212Z, assumed";
  const at = d.findIndex((x) => Number(x) !== 0);
  const axis = d.filter((x) => Number(x) !== 0).length === 1 ? `${Number(d[at]) < 0 ? "\u2212" : "+"}${"XYZ"[at]}` : "own direction";
  return [axis, said(gravity.strength, "m/s2")].filter(Boolean).join(", ");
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
  return `${rest}${u && u !== "°" ? " " : ""}${u}`.replace(/\b(N|kg|oz)\*(m|cm|in)\b/g, "$1·$2");
}

export function resolveRef(design, ref) {
  for (const body of design?.bodies ?? []) {
    if (!ref.startsWith(`${body.name}.`)) continue;
    const param = body.params?.find((p) => p.name === ref.slice(body.name.length + 1));
    if (param) return param;
  }
  return null;
}

// ---- Motor or servo ----

export const TORQUE_UNITS = ["N*m", "kg*cm", "oz*in"];
const timedText = (v) => typeof v === "string" && /\/\s*60\s*(?:deg|°)/.test(v);

/** Whether the drive is shown as a servo: it says so the way the engine reads it. */
export const isServo = (drive, joint) => drive?.motor_travel !== undefined || timedText(drive?.motor_speed) ||
  /servo/i.test(`${joint?.name ?? ""} ${joint?.child ?? ""}`);

/** The unit of the torque as it was last written, or what a data sheet of this kind has. */
export function torqueUnit(stored, servo) {
  const text = String((typeof stored === "object" ? stored?.value : stored) ?? "");
  return TORQUE_UNITS.find((u) => text.includes(u)) ?? (servo ? "kg*cm" : "N*m");
}

/** The torque with `unit` in place of the unit it was written in; the numbers stay. */
export function retorqued(stored, unit) {
  if (typeof stored === "object" && stored) {
    return Object.fromEntries(Object.entries(stored).map(([k, v]) => [k, retorqued(v, unit)]));
  }
  return typeof stored === "string" ? stored.replace(/N[*·.]m|kg[*·]cm|oz[*·]in/g, unit) : stored;
}

/** The drive as a motor or as a servo: the speed said the other way, the travel only of a servo. */
export function asMotor(drive, kind, turns, travel) {
  const out = { ...drive };
  const speed = typeof out.motor_speed === "string" ? out.motor_speed : "";
  const want = kind === "servo" ? SERVO_SPEED : "rpm";
  const read = parseQuantity(speed, want);
  if (turns && speed && read.kind === "number") out.motor_speed = `${read.number} ${want}`;
  if (kind === "motor") delete out.motor_travel;
  else if (travel !== undefined) out.motor_travel ??= travel;
  return out;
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
  // One of the two says nothing without the other.
  if (filled(loadcase?.duty?.runs_for) || filled(loadcase?.duty?.rests_for)) {
    paths.push("duty.runs_for", "duty.rests_for");
  }
  if (!loadcase?.no_external_load) {
    const loads = loadcase?.load ?? [];
    if (!loads.length && !filled(loadcase?.spring)) paths.push("load");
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
    ...Object.entries(loadcase?.belt ?? {}).map(([n, t]) =>
      [joinPath(["belt", n]), ["type", "joint_a", "joint_b"], schema?.belts?.dims]),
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
    return !!loadcase?.no_external_load || filled(loadcase?.load) || filled(loadcase?.spring);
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

// The test runs without these, and checks less.
const USEFUL = /^(drive\.motor_|joint\..*\.type$)/;

/** {done, total, open, useful}: the asks and the required fields, which of them the test cannot
 *  run without and are still blank, and which it could use. */
export function progress(asks, loadcase, schema, sweep = isSweep(loadcase?.drive), design = null) {
  const asked = (asks ?? []).map((a) => a.path).filter((p) => applies(loadcase, schema, p, sweep));
  const all = [...new Set([...asked, ...requiredPaths(loadcase, schema, sweep, design)])];
  const blank = all.filter((p) => !isAnswered(loadcase, p));
  const useful = blank.filter((p) => USEFUL.test(p));
  return { done: all.length - blank.length, total: all.length, open: blank.filter((p) => !USEFUL.test(p)), useful };
}

// What the test refuses unless it is above zero. The sizes of a joint say it in the schema.
const ABOVE_ZERO = ["drive.stroke_time", "drive.motor_torque", "drive.motor_force", "drive.motor_speed", "drive.motor_travel",
  "drive.gearbox_steady", "drive.gearbox_peak", "drive.warm_up", "output.travel", "duty.life", "duty.runs_for", "duty.rests_for", "gravity.strength"];

/** The values that can never be right, whatever the design: [{path, text}]. */
export function impossible(loadcase, schema) {
  const out = [];
  const look = (path, sign) => {
    const stored = getPath(loadcase, path);
    if (!["string", "number"].includes(typeof (stored?.value ?? stored))) return;
    const found = /^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)/i.exec(String(stored?.value ?? stored));
    if (!found) return;
    const n = Number(found[1]);
    if (sign === "+" && !(n > 0)) out.push({ path, text: "Must be above zero" });
    else if (sign === "0+" && n < 0) out.push({ path, text: "Must not be below zero" });
  };
  for (const path of ABOVE_ZERO) look(path, "+");
  if (!loadcase?.no_external_load) (loadcase?.load ?? []).forEach((_, i) => ["force", "moment"].forEach((k) => look(`load.${i}.${k}`, "+")));
  const kinds = { joint: schema?.interfaces, part: schema?.members };
  for (const [table, specs] of Object.entries(kinds)) {
    for (const [name, held] of Object.entries(loadcase?.[table] ?? {})) {
      for (const [key, { sign }] of Object.entries(specs?.[held?.type]?.dims ?? {})) look(joinPath([table, name, key]), sign);
    }
  }
  for (const name of Object.keys(loadcase?.belt ?? {})) {
    for (const [key, { sign }] of Object.entries(schema?.belts?.dims ?? {})) look(joinPath(["belt", name, key]), sign);
  }
  for (const name of Object.keys(loadcase?.gear ?? {})) {
    for (const [key, { sign }] of Object.entries(schema?.gears?.dims ?? {})) look(joinPath(["gear", name, key]), sign);
  }
  return out;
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
  [/^give either speed, or sweep.*/, "give the speed"],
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
export function problemText(text, sweep = false) {
  if (/\bno_external_load\b/.test(text)) return "No load given. Add one, or switch on Nothing pushes on it";
  const bare = text.replace(/^(?:\[\[load\]\](?: \d+)?(?: \([^)]*\))?(?:\.\w+)?|\[[^\]]*\](?:\.[\w.]+)?):\s*/, "");
  if (sweep && /^give either speed/.test(bare)) return "Give both ends and the time for one stroke";
  const [pattern, words] = SAID.find(([p]) => p.test(bare)) ?? [];
  return cap(nice(pattern ? bare.replace(pattern, words) : bare));
}

// ---- What a field is called ----

export const KINDS = {
  plain_pin: "Pin in a bush",
  slider: "Slide on a rail",
  ball_joint: "Ball and socket",
  rolling_bearing: "Ball or roller bearing",
  power_screw: "Lead screw and nut",
  screw: "Held by screws",
  press_fit: "Pressed fit",
  link: "Link or bar",
  shaft: "Shaft",
  shape: "Part from its shape",
};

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
  const runs = duty.runs_for && duty.rests_for
    ? `${said(duty.runs_for, "s")} on, ${said(duty.rests_for, "min")} off` : "";
  return [said(duty.life, unit), runs, said(duty.ambient, "degC")].filter(Boolean).join(", ");
}

const SECONDS = { s: 1, min: 60, h: 3600 };
function seconds(text, unit) {
  const found = /^\s*(\d*\.?\d+(?:e\d+)?)\s*(s|min|h)?\s*$/.exec(text ?? "");
  return found ? Number(found[1]) * SECONDS[found[2] ?? unit] : 0;
}

/** What runs and rests come to: how many runs the wanted life is, and how long they take. */
export function runsSaid(duty = {}) {
  const life = seconds(duty.life, "h");
  const on = seconds(duty.runs_for, "s");
  const off = seconds(duty.rests_for, "min");
  if (!(life > 0 && on > 0 && off > 0 && on <= life)) return "";
  const count = (x) => Math.round(x).toLocaleString("en-GB");
  const unit = /min/.test(duty.life) ? "min" : "h";
  return `${said(duty.life, unit)} of running is ${count(life / on)} runs, spread over ${
    count(life / on * (on + off) / SECONDS[unit])} ${unit}.`;
}
