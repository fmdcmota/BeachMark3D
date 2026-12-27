// The test setup panel, built from app.state.schema and editing app.state.loadcase.
// The exported functions above `mount` are plain logic and need no page.

import { morph, reveal } from "./dom.js";
import { icon } from "./icons.js";
import { cap, esc, nice, unit as shownUnit } from "./text.js";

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

/**
 * Read what was typed into a field whose unit is `unit`.
 * Returns {kind: "empty"|"number"|"ref"|"bad", number, unit, ref, message}.
 */
export function parseQuantity(text, unit = "") {
  const raw = String(text ?? "").trim();
  if (!raw) return { kind: "empty" };
  const [main, spread, extra] = raw.split(/\+\/-|±/).map((s) => s.trim());
  if (extra !== undefined) return { kind: "bad", message: "Give one +/- spread" };
  if (main.startsWith("=")) {
    const ref = main.slice(1).trim();
    return ref.includes(".")
      ? { kind: "ref", ref }
      : { kind: "bad", message: "Write =part.size, such as =rod.thick" };
  }
  const m = main.match(new RegExp(`^(${NUMBER})\\s*(.*)$`));
  if (!m) return { kind: "bad", message: `Write a number${unit ? ` in ${unit}` : ""}` };
  const [, number, given] = m;
  if (/^[\d,_]/.test(given)) {
    return { kind: "bad", message: "Write one number with a decimal point, then the unit" };
  }
  if (given) {
    if (SLIPS[given]) return { kind: "bad", message: `Write ${SLIPS[given]} instead of ${given}` };
    const dims = unitDims(given);
    if (!dims) return { kind: "bad", message: `Unknown unit ${given}` };
    if (!sameDims(dims, unitDims(unit))) {
      return { kind: "bad", message: unit ? `Needs a unit like ${unit}` : "Takes no unit" };
    }
  }
  return { kind: "number", number: Number(number), unit: given || unit };
}

/** The text to keep in the load case: a bare number gets the unit shown beside the field. */
export function storedText(text, unit = "") {
  const raw = String(text ?? "").trim();
  if (!raw) return undefined;
  const bare = new RegExp(`^(${NUMBER})(\\s*(?:\\+/-|±).*)?$`);
  const m = raw.match(bare);
  return m && unit ? `${m[1]} ${unit}${m[2] ?? ""}` : raw;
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
const isToothed = (body) =>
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

/** What a problem sentence says, without the name of the table it starts with. */
export const problemText = (text) => /\bno_external_load\b/.test(text)
  ? "No load given. Add one, or tick Nothing pushes on it"
  : cap(nice(text.replace(/^(?:\[\[load\]\](?: \d+)?(?: \([^)]*\))?(?:\.\w+)?|\[[^\]]*\](?:\.[\w.]+)?):\s*/, "")));

// ---- The panel ----

const WORDS = {
  plain_pin: "Pin in a bush",
  slider: "Slide on a rail",
  rolling_bearing: "Ball or roller bearing",
  power_screw: "Lead screw and nut",
  screw: "Held by screws",
  press_fit: "Pressed fit",
  link: "Link or bar",
  shaft: "Shaft",
};
const FROM = { design: "from the design", measured: "measured", guess: "guess, check it" };
const MOVABLE = ["revolute", "cylindrical", "prismatic"];
const AXES = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
const WORLD = { "+x": "Along +X", "-x": "Along -X", "+y": "Along +Y", "-y": "Along -Y",
  "+z": "Up (+Z)", "-z": "Down (-Z)" };

const axisName = (v) => {
  const i = v.findIndex((x) => Number(x) !== 0);
  if (i < 0 || v.some((x, k) => k !== i && Number(x) !== 0) || Math.abs(v[i]) !== 1) return null;
  return `${Number(v[i]) < 0 ? "-" : "+"}${"xyz"[i]}`;
};
const axisVector = (name) => AXES[name[1]].map((x) => (name[0] === "-" && x ? -x : x));

export function mount(root, app) {
  const ui = { open: {}, edited: new Set(), design: null, sweep: null, custom: new Set(),
    loads: null, pick: false };
  let pending = null;
  let missing = new Set(); // paths still to be answered, as of this drawing
  let faults = new Map(); // path -> problem sentences not yet placed at a field
  root.classList.add("su");

  const lc = () => app.state.loadcase ?? {};
  const schema = () => app.state.schema ?? {};
  const design = () => app.state.design;
  const joints = () => design()?.joints ?? [];
  const bodies = () => design()?.bodies ?? [];
  const joint = (name) => joints().find((j) => j.name === name);
  const sweeping = () => (isSweep(lc().drive) ? true : (ui.sweep ?? false));
  const status = () => progress(app.state.asks, lc(), schema(), sweeping(), design());

  const later = () => {
    pending ??= setTimeout(render);
  };

  function set(path, value) {
    ui.edited.add(path);
    app.setLoadcase(path, value);
    later();
  }

  // ---- Pieces ----

  const note = (path) =>
    ui.edited.has(path) || app.state.typed.has(path) ? null : (app.state.notes ?? []).find((n) => n.path === path);
  const question = (path) =>
    missing.has(path) ? (app.state.asks ?? []).find((a) => a.path === path)?.question ?? "" : "";
  const small = (text, cls = "quiet", title = "") =>
    `<span class="su-note small ${cls}" ${title ? `title="${esc(title)}"` : ""}>${esc(text)}</span>`;

  /** The problems that name this path, as text under its field. */
  function fault(path) {
    const found = faults.get(path) ?? [];
    faults.delete(path);
    return found.map((text) => `<span class="su-note small su-error">${esc(problemText(text))}</span>`).join("");
  }

  // What stands under a field: what is wrong, where the value comes from, and what
  // the question says beyond the label.
  function under(path, extra = "") {
    const n = note(path);
    const from = n && FROM[n.from]
      ? small(FROM[n.from], n.from === "guess" ? "near" : "quiet", n.why) : "";
    const why = n?.from === "guess" && n.why ? small(n.why) : "";
    const more = question(path).replace(/^[^?]*\??/, "").trim();
    return `${extra}${from}${why}${more ? small(more) : ""}`;
  }

  // One line: the label at the left, the field and what is said about it at the right.
  function row(path, title, control, extra = "") {
    const hint = question(path);
    return `<div class="su-row ${ui.found === path ? "found" : ""}" data-key="${esc(path)}">
      <label for="su-${esc(path)}" ${hint ? `title="${esc(hint)}"` : ""}>${esc(title)}</label>
      <div class="su-val">${control}${fault(path)}${under(path, extra)}</div></div>`;
  }

  /** Attributes of the control that answers `path`. */
  const needs = (path, wanted = missing.has(path)) =>
    wanted ? 'aria-required="true" data-missing' : "";

  // A number with a unit, or a reference to a size of the design.
  function quantity(path, title, unit = "", opts = {}) {
    const stored = getPath(lc(), path) ?? opts.value;
    const { text, suffix } = shownText(stored, unit);
    const read = parseQuantity(text, unit);
    let extra = "";
    if (read.kind === "ref") {
      const found = resolveRef(design(), read.ref);
      extra = found
        ? small(`Follows the design: ${found.value} ${shownUnit(found.unit ?? "")}`)
        : small(`No size called ${read.ref} in the design`, "su-error");
    }
    if (stored && typeof stored === "object" && (stored.low ?? stored.high) != null) {
      extra += small(`Range ${stored.low} to ${stored.high}`);
    }
    const bad = read.kind === "bad" || faults.has(path);
    extra = `<span class="su-note small su-error" data-key="live" role="status">${
      esc(read.kind === "bad" ? read.message : "")}</span>${extra}${opts.note ?? ""}`;
    const wanted = !text && (opts.missing ?? missing.has(path));
    const list = opts.list ? `list="${esc(opts.list)}"` : "";
    const shown = shownUnit(suffix);
    return row(path, title,
      `<span class="su-q ${shown.length > 4 ? "long" : ""}"><input class="input num" id="su-${esc(path)}"
        data-path="${esc(path)}" data-unit="${esc(unit)}" ${opts.bare ? "data-bare" : ""} ${list}
        autocomplete="off" spellcheck="false" value="${esc(text)}"
        placeholder="${esc(wanted ? "Needed" : (opts.placeholder ?? ""))}"
        ${needs(path, wanted)} ${bad ? 'aria-invalid="true"' : ""}>
        ${shown ? `<span class="su-unit small quiet">${esc(shown)}</span>` : ""}</span>`, extra);
  }

  const option = (value, text, current) =>
    `<option value="${esc(value)}" ${value === current ? "selected" : ""}>${esc(text)}</option>`;

  function choice(path, options, current, blank = "Choose", attrs = "") {
    const value = current ?? "";
    const known = !value || options.some(([v]) => v === value);
    const all = [["", missing.has(path) ? "Needed" : blank], ...options,
      ...(known ? [] : [[value, value]])];
    return `<select class="select ${missing.has(path) && !value ? "near" : ""}" id="su-${esc(path)}"
      data-path="${esc(path)}" ${attrs} ${needs(path)} ${faults.has(path) ? 'aria-invalid="true"' : ""}>
      ${all.map(([v, t]) => option(v, t, value)).join("")}</select>`;
  }

  const select = (path, title, options, current, blank, act = "") =>
    row(path, title, choice(path, options, current, blank, act ? `data-act="${act}"` : ""));

  const radios = (name, act, items, current, data = "") => items.map(([v, t]) =>
    `<label class="check"><input type="radio" name="${esc(name)}" value="${esc(v)}" data-act="${act}"
      ${data} ${v === current ? "checked" : ""}>${esc(t)}</label>`).join("");

  const group = (key, name, buttons, title = "") => title
    ? `<div class="su-row" data-key="${key}"><span class="su-caption">${title}</span>
        <div class="su-radios" role="radiogroup" aria-label="${esc(name)}">${buttons}</div></div>`
    : `<div class="su-radios" data-key="${key}" role="radiogroup" aria-label="${esc(name)}">${buttons}</div>`;

  const action = (act, text, attrs = "") =>
    `<button type="button" class="btn plain su-action" data-act="${act}" ${attrs}>${esc(text)}</button>`;

  const remove = (act, value, label) =>
    `<button type="button" class="btn plain square" data-act="${act}" data-value="${esc(value)}"
      aria-label="${esc(label)}" title="${esc(label)}">${icon("close")}</button>`;

  // Sizes of the named parts that fit a unit, offered while typing "=".
  function datalists(prefix, names, units) {
    return [...new Set(units)].map((unit) => {
      const rows = bodies().filter((b) => names.includes(b.name)).flatMap((b) =>
        (b.params ?? []).filter((p) => sameDims(unitDims(p.unit), unitDims(unit))).map((p) =>
          `<option value="=${esc(b.name)}.${esc(p.name)}">${esc(p.label)}: ${esc(p.value)} ${esc(shownUnit(p.unit ?? ""))}</option>`));
      return `<datalist id="${esc(`${prefix}-${unit}`)}" data-key="${esc(`dl-${unit}`)}">${rows.join("")}</datalist>`;
    }).join("");
  }

  function disclosure(key, summary, body, openByDefault, cls) {
    const open = ui.open[key] ?? openByDefault;
    return `<details class="${cls}" data-key="${esc(key)}" data-card="${esc(key)}" data-open="${esc(key)}" ${open ? "open" : ""}>
      <summary>${summary}</summary><div class="su-body">${body}</div></details>`;
  }

  /** A folding section whose heading says how much of it is still to be answered. */
  function section(key, title, content) {
    const body = `${fault(key)}${content}`; // a problem with the table as a whole
    const count = [...missing].filter((p) => p === key || p.startsWith(`${key}.`)).length;
    return disclosure(key,
      `<h3 class="grow">${title}</h3>${count ? `<span class="near">${count} needed</span>` : ""}`,
      body, true, "su-sec");
  }

  // ---- What drives it ----

  function driveSection() {
    const drive = lc().drive ?? {};
    const movable = joints().filter((j) => MOVABLE.includes(j.kind));
    const chosen = joint(drive.joint);
    const slides = chosen?.kind === "prismatic";
    const sweep = sweeping();
    const [speed, span, effortKey, effortUnit] = slides
      ? ["mm/s", "mm", "motor_force", "N"]
      : ["rpm", "deg", "motor_torque", "N*m"];
    const names = chosen ? [chosen.parent, chosen.child] : bodies().map((b) => b.name);
    const list = (unit) => ({ list: `su-drive-${unit}` });
    let motion;
    if (sweep) {
      const ends = drive.sweep ?? ui.ends ?? [];
      const end = (i, title) => quantity(`drive.sweep.${i}`, title, span,
        { value: ends[i], bare: true, missing: missing.has("drive.sweep") });
      motion = `${end(0, "From")}${end(1, "To")}${fault("drive.sweep")}
        ${quantity("drive.stroke_time", "Time for one stroke", "s", list("s"))}`;
    } else motion = quantity("drive.speed", "Speed", speed, list(speed));
    const pick = `<button type="button" class="btn" data-act="pick" aria-pressed="${ui.pick}"
      aria-label="Pick the joint in the model" title="Pick the joint in the model">
      ${ui.pick ? "Click it" : "Pick"}</button>`;
    return section("drive", "What drives it", `
      ${row("drive.joint", "Joint the motor moves", `<span class="su-pick">${choice("drive.joint",
        movable.map((j) => [j.name, `${nice(j.name)}${j.kind === "prismatic" ? " (slides)" : ""}`]),
        drive.joint, "Choose a joint", 'data-act="drive-joint"')}${pick}</span>`)}
      ${group("mode", "How it moves", radios("su-mode", "mode",
        [["speed", slides ? "Runs one way" : "Turns at a speed"], ["sweep", "Sweeps back and forth"]],
        sweep ? "sweep" : "speed"))}
      ${motion}
      ${quantity(`drive.${effortKey}`, slides ? "Motor force" : "Motor torque", effortUnit, {
        placeholder: "optional", ...list(effortUnit),
        note: drive[effortKey] === undefined ? small("Left blank, stalling cannot be assessed") : "" })}
      ${datalists("su-drive", names, [speed, "s", effortUnit])}`);
  }

  // ---- Loads ----

  function directionValue(load, i) {
    const d = load.direction;
    if (ui.custom.has(i)) return "custom";
    if (d === "against_motion") return d;
    if (Array.isArray(d)) return axisName(d) ? `world${axisName(d)}` : "custom";
    if (d?.part) return axisName(d.part) ? `part${axisName(d.part)}` : "custom";
    return "";
  }

  const vectorFields = (path, title, values, unit) => [..."XYZ"].map((axis, k) =>
    quantity(`${path}.${k}`, `${title} ${axis}`, unit, { value: String(values[k] ?? ""), bare: true })).join("");

  function loadItem(load, i) {
    const p = `load.${i}`;
    const body = bodies().find((b) => b.name === load.body);
    const kind = "moment" in load ? "moment" : "force";
    const at = Array.isArray(load.at) ? "point" : (load.at ?? "");
    const frames = (body?.frames ?? []).map((f) => [f.name, `At ${nice(f.name)}`]);
    const current = directionValue(load, i);
    const directions = [["against_motion", "Against motion"],
      ...Object.entries(WORLD).map(([k, t]) => [`world${k}`, t]),
      ...Object.keys(WORLD).map((k) => [`part${k}`, `Along the part's ${k.toUpperCase()}`]),
      ["custom", "Custom direction"]];
    const vector = load.direction?.part ?? (Array.isArray(load.direction) ? load.direction : []);
    return `<div class="su-item" data-key="${p}" data-card="${p}">
      <div class="su-head"><h4 class="grow clip">Load ${i + 1}</h4>
        ${remove("remove-load", i, `Remove ${load.name ?? `load ${i + 1}`}`)}</div>
      ${fault(p)}
      ${row(`${p}.name`, "Name", `<input class="input" id="su-${p}.name" data-path="${p}.name" data-text
        value="${esc(load.name)}" placeholder="load ${i + 1}">`)}
      ${select(`${p}.body`, "Acts on", bodies().map((b) => [b.name, nice(b.name)]), load.body,
        "Choose a part", "load-body")}
      ${select(`${p}.at`, "Where", [...frames, ["point", "A point"]], at, "Part's origin", "load-at")}
      ${at === "point" ? vectorFields(`${p}.at`, "Point", load.at, "mm") : ""}
      ${group(`${p}.kind`, "Force or moment", radios(`su-kind-${i}`, "load-kind",
        [["force", "Force"], ["moment", "Moment"]], kind, `data-load="${i}"`), "Kind")}
      ${quantity(`${p}.${kind}`, cap(kind), kind === "force" ? "N" : "N*m")}
      ${select(`${p}.direction`, "Direction", directions, current, "Choose", "load-direction")}
      ${current === "custom"
        ? vectorFields(`${p}.direction${load.direction?.part ? ".part" : ""}`, "Direction", vector, "") : ""}
    </div>`;
  }

  function loadSection() {
    const none = !!lc().no_external_load;
    const loads = lc().load ?? [];
    const items = none ? "" : loads.map(loadItem).join("");
    const add = none ? "" : `<div class="su-add" data-key="add">
      ${action("add-load", "Add a load", `data-path="load" ${missing.has("load") ? "data-missing" : ""}`)}
      ${missing.has("load") ? '<span class="near">Needed</span>' : ""}</div>`;
    return section("load", "What it works against", `${items}${add}
      <label class="check" data-key="none"><input type="checkbox" data-act="none"
        data-path="no_external_load" ${none ? "checked" : ""}>Nothing pushes on it</label>`);
  }

  // ---- How long ----

  function dutySection() {
    const life = lc().duty?.life;
    const unit = /min/.test(life ?? "") ? "min" : (ui.lifeUnit ?? "h");
    return section("duty", "How long it must last", `
      ${quantity("duty.life", "Running time wanted", unit)}
      ${group("unit", "Unit of running time", radios("su-life", "life-unit",
        [["h", "Hours"], ["min", "Minutes"]], unit), "Time unit")}
      ${quantity("duty.ambient", "Room temperature", "degC", { placeholder: "25 (15 to 35)" })}`);
  }

  // ---- Joints ----

  function allowed(j) {
    return Object.entries(schema().interfaces ?? {}).filter(([, s]) => s.joints?.includes(j.kind));
  }

  function materialSelect(path, role, title = `${cap(nice(role))} material`) {
    const families = {};
    for (const m of schema().materials ?? []) (families[m.family] ??= []).push(m.name);
    const current = getPath(lc(), path) ?? "";
    const known = !current || (schema().materials ?? []).some((m) => m.name === current);
    const blank = missing.has(path) ? "Needed" : "Choose a material";
    return row(path, title,
      `<select class="select ${missing.has(path) && !current ? "near" : ""}" id="su-${esc(path)}"
        data-path="${esc(path)}" ${needs(path)}>
        ${option("", blank, current)}${known ? "" : option(current, current, current)}
        ${Object.entries(families).map(([family, names]) => `<optgroup label="${esc(cap(nice(family)))}">
          ${names.map((n) => option(n, n, current)).join("")}</optgroup>`).join("")}</select>`);
  }

  function optionField(path, key, spec, j) {
    let current = getPath(lc(), path);
    const title = spec.label ?? cap(nice(key));
    const blank = filled(spec.default) ? `Default: ${nice(spec.default)}` : "Not set";
    if (!spec.choices) {
      return row(path, title, `<input class="input" id="su-${esc(path)}" data-path="${esc(path)}" data-text
        value="${esc(current)}" placeholder="${esc(filled(spec.default) ? spec.default : "")}" ${needs(path)}>`);
    }
    let choices = spec.choices.map((c) => [c, cap(nice(c))]);
    if (key === "pin_fixed_to" && j) {
      choices = choices.map(([c]) => [c, c === "parent" ? nice(j.parent) : nice(j.child)]);
      if (current === j.parent) current = "parent";
      if (current === j.child) current = "child";
    }
    return select(path, title, choices, current, blank);
  }

  // Required and drafted fields up front, the rest under "More".
  function sizeFields(base, dims, options, roles, names, j, given = {}) {
    const main = [], more = [];
    let filledMore = 0;
    const asked = (path) => (app.state.asks ?? []).some((a) => a.path === path);
    const place = (path, html, required) => {
      const front = required || asked(path) || (app.state.notes ?? []).some((n) => n.path === path);
      (front ? main : more).push(html);
      if (!front && getPath(lc(), path) !== undefined) filledMore += 1;
    };
    const list = `su-${base}`;
    for (const [key, dim] of Object.entries(dims ?? {})) {
      const path = `${base}.${key}`;
      const fromPart = key in given;
      const value = fromPart ? given[key] : dim.default;
      const placeholder = filled(value) ? shownText(value, dim.unit ?? "").text
        : fromPart ? "from the part" : dim.required ? "" : "optional";
      place(path, quantity(path, dim.label ?? cap(nice(key)), dim.unit ?? "", {
        list: `${list}-${dim.unit ?? ""}`,
        placeholder,
        note: fromPart && getPath(lc(), path) === undefined ? small("from the design") : "",
      }), dim.required && !fromPart);
    }
    for (const role of roles ?? []) {
      const gear = base.startsWith("gear.") && { a: "First gear material", b: "Second gear material" };
      main.push(materialSelect(`${base}.${role}`, role, gear ? gear[role] : undefined));
    }
    for (const [key, spec] of Object.entries(options ?? {})) {
      const path = `${base}.${key}`;
      place(path, optionField(path, key, spec, j), spec.required);
    }
    const rest = more.length
      ? disclosure(`more.${base}`, `More${filledMore ? ` (${filledMore} set)` : ""}`,
        more.join(""), false, "su-more")
      : "";
    return `${main.join("")}${rest}
      ${datalists(list, names, Object.values(dims ?? {}).map((d) => d.unit ?? ""))}`;
  }

  function jointItem(j) {
    const base = joinPath(["joint", j.name]);
    const key = esc(base); // a name from a file may hold anything
    const table = lc().joint?.[j.name];
    const spec = schema().interfaces?.[table?.type];
    const kinds = allowed(j);
    const selected = app.state.selected?.kind === "joint" && app.state.selected.name === j.name;
    const state = [selected ? "selected" : "", ui.hovered === j.name ? "lit" : ""].join(" ");
    const parts = `${nice(j.parent)} and ${nice(j.child)}`;
    const kind = kinds.length
      ? row(`${base}.type`, "Kind", choice(`${base}.type`,
        kinds.map(([v, s]) => [v, WORDS[v] ?? s.label ?? cap(nice(v))]), table?.type, "Choose",
        `data-act="type" data-joint="${esc(j.name)}"`),
      spec ? "" : small("Without a kind, this joint is not assessed"))
      : '<p class="small quiet">This kind of joint cannot be assessed yet</p>';
    return `<div class="su-item ${state}" data-key="${key}" data-card="${key}" data-hover="${esc(j.name)}">
      <div class="su-head"><h4 class="grow"><button type="button" class="su-name" data-act="select"
          data-value="${esc(j.name)}" aria-pressed="${selected}" title="${esc(`Between ${parts}`)}">
          ${esc(nice(j.name))} <span class="quiet">${esc(parts)}</span></button></h4>
        ${j.kind === "fixed" ? remove("remove", base, `Stop checking ${j.name}`) : ""}</div>
      ${fault(base)}${kind}
      ${spec ? sizeFields(base, spec.dims, spec.options, spec.roles, [j.parent, j.child], j) : ""}</div>`;
  }

  function jointList() {
    const order = (app.state.asks ?? []).map((a) => splitPath(a.path))
      .filter((p) => p[0] === "joint").map((p) => p[1]);
    const rank = (j) => (order.includes(j.name) ? order.indexOf(j.name) : order.length);
    return joints().filter((j) => j.kind !== "fixed" || lc().joint?.[j.name])
      .sort((a, b) => rank(a) - rank(b));
  }

  /** A row whose list adds something: choosing from it is the whole action. */
  const adder = (key, title, names, attrs) => `<div class="su-row" data-key="${esc(key)}">
    <label for="su-${esc(key)}">${esc(title)}</label><div class="su-val">
    <select class="select" id="su-${esc(key)}" ${attrs}>${option("", "Choose", "")}
      ${names.map((n) => option(n, nice(n), "")).join("")}</select></div></div>`;

  function jointSection() {
    const spare = joints().filter((j) => j.kind === "fixed" && !lc().joint?.[j.name] && allowed(j).length);
    const add = spare.length
      ? adder("add-fixed", "Check a fixed joint", spare.map((j) => j.name),
        'data-act="add-fixed" title="Screws or a pressed fit"')
      : "";
    return section("joint", "Joints",
      `${jointList().map(jointItem).join("")}${add ? `<div class="su-adds" data-key="adds">${add}</div>` : ""}`);
  }

  // ---- Gears, strength ----

  const toothed = () => bodies().filter(isToothed);

  function gearSection() {
    const spec = schema().gears;
    const turning = joints().filter((j) => MOVABLE.includes(j.kind) && j.kind !== "prismatic")
      .map((j) => [j.name, `${nice(j.name)} (${nice(j.child)})`]);
    const items = Object.entries(lc().gear ?? {}).map(([name, table]) => {
      const base = joinPath(["gear", name]);
      const which = ["a", "b"].map((side) => {
        const gears = gearsOn(design(), table[`joint_${side}`]);
        if (gears.length < 2) return "";
        return select(`${base}.part_${side}`, `Which gear, ${side === "a" ? "first" : "second"}`,
          gears.map((b) => [b.name, nice(b.name)]), table[`part_${side}`]);
      }).join("");
      return `<div class="su-item" data-key="${esc(base)}" data-card="${esc(base)}">
        <div class="su-head"><h4 class="grow clip">Gear pair
            <span class="quiet">${/^mesh(_\d+)?$/.test(name) ? "" : esc(nice(name))}</span></h4>
          ${remove("remove", base, `Remove gear pair ${name}`)}</div>
        ${fault(base)}
        ${select(`${base}.joint_a`, "First gear turns with", turning, table.joint_a)}
        ${select(`${base}.joint_b`, "Second gear turns with", turning, table.joint_b)}
        ${which}
        ${sizeFields(base, spec?.dims, spec?.options, ["a", "b"], toothed().map((b) => b.name), null,
          // What the toothed parts say need not be typed again.
          gearSizes(design(), table, name))}</div>`;
    }).join("");
    return section("gear", "Gears",
      `${items}<div class="su-add" data-key="add">${action("add-gear", "Add a gear pair")}</div>`);
  }

  function partSection() {
    const kinds = schema().members ?? {};
    const items = Object.entries(lc().part ?? {}).filter(([, t]) => t.type).map(([name, t]) => {
      const base = joinPath(["part", name]);
      const touching = joints().filter((j) => j.parent === name || j.child === name)
        .map((j) => [j.name, nice(j.name)]);
      const spec = kinds[t.type] ?? {};
      return `<div class="su-item" data-key="${esc(base)}" data-card="${esc(base)}">
        <div class="su-head"><h4 class="grow clip">${esc(nice(name))}
            <span class="quiet">${esc(WORDS[t.type] ?? t.type)}</span></h4>
          ${remove("remove", base, `Stop checking ${name}`)}</div>
        ${fault(base)}
        ${select(`${base}.from`, "Joint at one end", touching, t.from)}
        ${select(`${base}.to`, "Joint at the other", touching, t.to)}
        ${sizeFields(base, spec.dims, spec.options, [], [name])}</div>`;
    }).join("");
    const spare = bodies().filter((b) => !lc().part?.[b.name]?.type).map((b) => b.name);
    const add = spare.length ? Object.entries(kinds).map(([kind, spec]) => {
      const word = (WORDS[kind] ?? spec.label ?? kind).toLowerCase();
      return adder(`add-${kind}`, `Check a ${word}`, spare, `data-act="add-part" data-value="${esc(kind)}"`);
    }).join("") : "";
    return section("part", "Parts to check for strength",
      `${items}${add ? `<div class="su-adds" data-key="adds">${add}</div>` : ""}`);
  }

  // ---- The sheet ----

  // Problems that no field has taken are listed at the top, the others counted there.
  function problems(placed) {
    const { error, problems: found = [] } = app.state;
    if (!found.length && !error) return "";
    const rest = [...faults.values()].flat();
    const lines = [error, ...rest.filter((text) => text !== error)].filter(Boolean)
      .map((text) => `<p>${esc(text)}</p>`).join("");
    const link = placed.length
      ? `<button type="button" class="link" data-act="goto" data-value="${esc(placed[0])}">Show the field${
        placed.length > 1 ? "s" : ""} to correct</button>` : "";
    return `<div class="su-problems" data-key="problems" role="alert">${lines}${link}</div>`;
  }

  function placeFaults() {
    faults = new Map();
    for (const text of app.state.problems ?? []) {
      // A file that was not used says nothing about the fields as they are now.
      const path = text.includes("was not used:") ? null : linkProblem(text);
      faults.set(path ?? "", [...(faults.get(path ?? "") ?? []), text]);
    }
  }

  const head = (count) => `<div class="pane-head" data-key="head"><h2 class="grow">Setup</h2>
    <span role="status">${count ? `<button type="button" class="link near" data-act="next">${count} value${
      count > 1 ? "s" : ""} needed</button>` : ""}</span></div>`;

  function render() {
    clearTimeout(pending);
    pending = null;
    if (design()?.name !== ui.design) {
      Object.assign(ui, { design: design()?.name, open: {}, edited: new Set(), sweep: null,
        custom: new Set(), loads: null, ends: null });
    }
    if (!design() || !app.state.schema) {
      morph(root, `${head(0)}<p class="quiet" data-key="empty">Open a mechanism to set up a test.</p>`);
      return;
    }
    const { open } = status();
    missing = new Set(open);
    placeFaults();
    const all = [...faults.keys()];
    const gears = toothed().length > 1 || Object.keys(lc().gear ?? {}).length > 0;
    const sections = [driveSection(), loadSection(), dutySection(), jointSection(),
      gears ? gearSection() : "", Object.keys(schema().members ?? {}).length ? partSection() : ""].join("");
    const placed = all.filter((path) => !faults.has(path));
    morph(root, `${head(open.length)}
      <div class="scroll su-sheet" data-key="scroll">${problems(placed)}${sections}</div>`);
  }

  // ---- Actions ----

  function goto(path) {
    const parts = splitPath(path);
    // Open every section on the way to the field before looking for it.
    const table = joinPath(parts.slice(0, 2));
    for (const key of [parts[0], table, `more.${table}`]) {
      ui.open[key] = true;
    }
    render();
    let target = null;
    for (let n = parts.length; n > 0 && !target; n--) {
      const at = CSS.escape(joinPath(parts.slice(0, n)));
      target = root.querySelector(`[data-path="${at}"], [data-card="${at}"]`);
    }
    if (!target) return;
    if (!target.matches("input, select, button")) {
      target = target.querySelector("input, select, button, summary") ?? target;
    }
    flash(target.closest(".su-row")?.dataset.key);
    const list = target.closest(".scroll");
    // In one column the page scrolls, and the header lies over its top edge.
    if (list && list.scrollHeight <= list.clientHeight) target.scrollIntoView({ block: "center" });
    else reveal(target, true);
    target.focus({ preventScroll: true });
  }

  // Show for a moment which line was jumped to.
  function flash(path) {
    clearTimeout(ui.fading);
    ui.found = path;
    render();
    ui.fading = setTimeout(() => {
      ui.found = null;
      render();
    }, 1500);
  }

  function next() {
    const first = root.querySelector("[data-missing]");
    if (first) goto(first.dataset.path);
  }

  const setLoads = (loads) => set("load", loads.length ? loads : undefined);
  const editLoad = (i, change) => setLoads((lc().load ?? []).map((l, k) => (k === i ? change(l) : l)));
  const loadIndex = (path) => Number(splitPath(path)[1]);

  function chooseType(name, type) {
    const spec = schema().interfaces[type];
    const old = lc().joint?.[name] ?? {};
    const keep = new Set([...Object.keys(spec?.dims ?? {}), ...Object.keys(spec?.options ?? {}),
      ...(spec?.roles ?? [])]);
    const kept = Object.entries(old).filter(([k]) => keep.has(k));
    const base = joinPath(["joint", name]);
    set(base, spec ? { type, ...Object.fromEntries(kept) } : undefined);
    ui.edited.add(`${base}.type`);
  }

  function driveJoint(name) {
    const slides = joint(name)?.kind === "prismatic";
    const was = joint(lc().drive?.joint);
    // Speeds and efforts of a turning joint mean nothing on a sliding one.
    if (was && slides !== (was.kind === "prismatic")) {
      for (const key of ["speed", "sweep", "motor_torque", "motor_force"]) {
        if (lc().drive?.[key] !== undefined) set(`drive.${key}`, undefined);
      }
    }
    set("drive.joint", name || undefined);
  }

  const clicks = {
    next,
    goto: (el) => goto(el.dataset.value),
    select: (el) => {
      const name = el.dataset.value;
      const same = app.state.selected?.kind === "joint" && app.state.selected.name === name;
      app.select(same ? null : { kind: "joint", name });
    },
    pick: () => {
      ui.pick = true;
      app.emit("pick", {
        want: "joint",
        done: (ref) => {
          ui.pick = false;
          if (ref && MOVABLE.includes(joint(ref.name)?.kind)) driveJoint(ref.name);
          later();
        },
      });
    },
    "add-load": () => {
      const loads = lc().load ?? [];
      let n = loads.length + 1;
      while (loads.some((l) => l.name === `load ${n}`)) n++;
      setLoads([...loads, { name: `load ${n}` }]);
    },
    "remove-load": (el) => {
      ui.custom.clear();
      setLoads((lc().load ?? []).filter((_, k) => k !== Number(el.dataset.value)));
    },
    "add-gear": () => {
      let name = "mesh";
      for (let n = 2; lc().gear?.[name]; n++) name = `mesh_${n}`;
      set(`gear.${name}`, {});
    },
    remove: (el) => {
      const [head, name] = splitPath(el.dataset.value);
      if (head !== "part") return set(el.dataset.value, undefined);
      // Mass, material and print direction of the part are not about this check.
      const own = ["mass", "com", "inertia", "material", "layers"];
      const rest = Object.entries(lc().part[name]).filter(([k]) => own.includes(k));
      set(el.dataset.value, rest.length ? Object.fromEntries(rest) : undefined);
    },
  };

  const changes = {
    "drive-joint": (el) => driveJoint(el.value),
    type: (el) => chooseType(el.dataset.joint, el.value),
    mode: (el) => {
      ui.sweep = el.value === "sweep";
      for (const key of ui.sweep ? ["speed"] : ["sweep", "stroke_time"]) {
        if (lc().drive?.[key] !== undefined) set(`drive.${key}`, undefined);
      }
    },
    "life-unit": (el) => {
      ui.lifeUnit = el.value;
      const read = parseQuantity(lc().duty?.life, "h");
      // The number stays as typed and takes the newly chosen unit.
      if (read.kind === "number") set("duty.life", `${read.number} ${ui.lifeUnit}`);
    },
    "load-kind": (el) => editLoad(Number(el.dataset.load), ({ force, moment, ...rest }) =>
      ({ ...rest, [el.value]: el.value === "force" ? force : moment })),
    none: (el) => {
      if (el.checked) {
        ui.loads = lc().load ?? null;
        if (lc().load) set("load", undefined);
        set("no_external_load", true);
      } else {
        set("no_external_load", undefined);
        if (ui.loads) set("load", ui.loads);
      }
    },
    "add-fixed": (el) => {
      const j = joint(el.value);
      if (j) set(joinPath(["joint", j.name]), {});
      el.value = "";
    },
    "add-part": (el) => {
      if (el.value) set(joinPath(["part", el.value, "type"]), el.dataset.value);
      el.value = "";
    },
    // Frames belong to one part, so a new part starts again at its origin.
    "load-body": (el) => editLoad(loadIndex(el.dataset.path), ({ at, ...load }) =>
      ({ ...load, body: el.value || undefined })),
    "load-at": (el) => editLoad(loadIndex(el.dataset.path), ({ at, ...load }) => {
      if (el.value === "point") return { ...load, at: ["0 mm", "0 mm", "0 mm"] };
      return el.value ? { ...load, at: el.value } : load;
    }),
    "load-direction": (el) => {
      const i = loadIndex(el.dataset.path);
      const choice = el.value;
      ui.custom.delete(i);
      editLoad(i, ({ direction, ...load }) => {
        if (choice === "against_motion") return { ...load, direction: choice };
        if (choice.startsWith("world")) return { ...load, direction: axisVector(choice.slice(5)) };
        if (choice.startsWith("part")) {
          return { ...load, direction: { part: axisVector(choice.slice(4)) } };
        }
        if (!choice) return load;
        ui.custom.add(i);
        const vector = Array.isArray(direction) || direction?.part ? direction : [0, 0, -1];
        return { ...load, direction: vector };
      });
    },
  };

  function commit(el) {
    const path = el.dataset.path;
    const unit = el.dataset.unit;
    let value = el.value.trim() || undefined;
    if (unit !== undefined) value = storedText(el.value, unit);
    // Vector parts are plain numbers in a list.
    if (value !== undefined && unit === "" && el.dataset.bare !== undefined && !Number.isNaN(Number(value))) {
      value = Number(value);
    }
    const sweep = path.match(/^drive\.sweep\.([01])$/);
    if (sweep) {
      const ends = [...(lc().drive?.sweep ?? ui.ends ?? [])];
      ends[Number(sweep[1])] = value;
      ui.ends = ends;
      // A sweep is written only once both ends are known.
      if (filled(ends[0]) && filled(ends[1])) set("drive.sweep", ends);
      else if (lc().drive?.sweep) set("drive.sweep", undefined);
      return;
    }
    if (path.startsWith("load.")) {
      const [, i, ...rest] = splitPath(path);
      ui.edited.add(path);
      setLoads(setPath(lc().load, [i, ...rest].join("."), value));
      return;
    }
    set(path, value);
  }

  root.addEventListener("click", (event) => {
    const el = event.target.closest("button[data-act]");
    if (!el || el.disabled) return;
    clicks[el.dataset.act]?.(el);
    later();
  });
  root.addEventListener("change", (event) => {
    const el = event.target;
    if (changes[el.dataset.act]) changes[el.dataset.act](el);
    else if (el.dataset.path) commit(el);
    later();
  });
  root.addEventListener("input", (event) => {
    const el = event.target;
    if (el.dataset.unit === undefined) return;
    const read = parseQuantity(el.value, el.dataset.unit);
    if (read.kind === "bad") el.setAttribute("aria-invalid", "true");
    else el.removeAttribute("aria-invalid");
    const live = el.closest(".su-val").querySelector('[data-key="live"]');
    if (live) live.textContent = read.kind === "bad" ? read.message : "";
  });
  root.addEventListener("toggle", (event) => {
    const key = event.target.dataset.open;
    if (key) ui.open[key] = event.target.open;
  }, true);
  const hover = (event) => {
    const name = event.target.closest?.("[data-hover]")?.dataset.hover ?? null;
    if (name === (ui.hover ?? null)) return;
    ui.hover = name;
    app.hover(name ? { kind: "joint", name } : null);
  };
  root.addEventListener("pointerover", hover);
  root.addEventListener("focusin", hover);
  root.addEventListener("pointerleave", () => {
    if (ui.hover) app.hover(null);
    ui.hover = null;
  });

  app.on("hover", (ref) => {
    ui.hovered = ref?.kind === "joint" ? ref.name : null;
    for (const el of root.querySelectorAll("[data-hover]")) {
      el.classList.toggle("lit", ui.hovered === el.dataset.hover);
    }
  });
  // A joint picked in the model brings its lines into sight.
  app.on("select", (ref) => {
    if (ref?.kind === "joint") ui.open.joint = true;
    render();
    const item = root.querySelector(".su-item.selected");
    const list = item?.closest(".scroll");
    // In one column the page would jump away from the model, so only the list moves.
    if (list && list.scrollHeight > list.clientHeight) reveal(item);
  });
  app.on("design", (change) => {
    if (change?.fresh) ui.design = ui.lifeUnit = null;
    later();
  });
  app.on("ask", ({ path }) => goto(path));
  for (const event of ["loadcase", "result", "busy", "view", "error"]) app.on(event, later);
  render();
}
