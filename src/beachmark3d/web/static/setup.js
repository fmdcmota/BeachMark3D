// The test setup panel, built from app.state.schema and editing app.state.loadcase.
// The exported functions above `mount` are plain logic and need no page.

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
  return splitPath(path).reduce((at, key) => (at == null ? undefined : at[key]), object);
}

/** A copy of `object` with `value` at `path`; undefined removes the key. */
export function setPath(object, path, value) {
  const [key, ...rest] = splitPath(path);
  const copy = Array.isArray(object) ? [...object] : { ...object };
  if (rest.length) {
    const child = copy[key] ?? (/^\d+$/.test(rest[0]) ? [] : {});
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

// ---- Drawing helpers, shared with the tree ----

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);

export const svg = (body, cls = "icon") =>
  `<svg class="${cls}" viewBox="0 0 20 20" aria-hidden="true" focusable="false">${body}</svg>`;

const keyOf = (n) => (n.nodeType === 1 ? `${n.nodeName} ${n.dataset.key ?? ""}` : n.nodeName);

// Patch the page towards `next` so that focus, typing and scrolling survive a redraw.
function patch(old, next) {
  if (old.nodeType !== 1) {
    if (old.data !== next.data) old.data = next.data;
    return;
  }
  for (const { name } of [...old.attributes]) {
    if (!next.hasAttribute(name)) old.removeAttribute(name);
  }
  for (const { name, value } of [...next.attributes]) {
    if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  }
  patchChildren(old, next);
  if (old.nodeName === "INPUT" && old !== old.ownerDocument.activeElement) {
    old.value = next.getAttribute("value") ?? "";
    old.checked = next.hasAttribute("checked");
  }
  if (old.nodeName === "SELECT") {
    const picked = next.querySelector("option[selected]") ?? next.querySelector("option");
    old.value = picked?.getAttribute("value") ?? "";
  }
}

function patchChildren(old, next) {
  const pool = new Map();
  for (const child of old.childNodes) {
    const key = keyOf(child);
    if (!pool.has(key)) pool.set(key, []);
    pool.get(key).push(child);
  }
  let cursor = old.firstChild;
  for (const want of [...next.childNodes]) {
    const have = pool.get(keyOf(want))?.shift();
    if (have) patch(have, want);
    const node = have ?? want;
    if (node === cursor) cursor = cursor.nextSibling;
    else old.insertBefore(node, cursor);
  }
  for (const rest of pool.values()) rest.forEach((n) => n.remove());
}

export function morph(element, html) {
  const template = element.ownerDocument.createElement("template");
  template.innerHTML = html;
  const doc = element.ownerDocument;
  const focused = element.contains(doc.activeElement) ? doc.activeElement : null;
  patchChildren(element, template.content);
  if (focused?.isConnected && doc.activeElement !== focused) focused.focus({ preventScroll: true });
}

/** Bring `element` into sight by scrolling its own list, so that the app's frame stays put. */
export function reveal(element, centre = false) {
  const list = element.closest(".scroll");
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const behavior = calm ? "auto" : "smooth";
  // On a narrow screen the list does not scroll; the page does.
  if (!list || list.scrollHeight <= list.clientHeight) {
    element.scrollIntoView({ block: "nearest", behavior });
    return;
  }
  const box = element.getBoundingClientRect();
  const frame = list.getBoundingClientRect();
  let by = 0;
  if (centre) by = box.top + box.height / 2 - (frame.top + frame.height / 2);
  else if (box.top < frame.top) by = box.top - frame.top;
  else if (box.bottom > frame.bottom) by = box.bottom - frame.bottom;
  list.scrollBy({ top: by, behavior });
}

export function useStyles() {
  if (document.querySelector('link[href$="setup.css"]')) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = new URL("./setup.css", import.meta.url).href;
  document.head.append(link);
}

// ---- The panel ----

const PICTURES = {
  plain_pin: '<circle cx="10" cy="10" r="7"/><circle cx="10" cy="10" r="3.5"/>',
  slider: '<path d="M2 14h16M2 17h16"/><rect x="6" y="6" width="8" height="8" rx="1"/>',
  rolling_bearing:
    '<circle cx="10" cy="10" r="8"/><circle cx="10" cy="10" r="3"/>' +
    '<circle cx="10" cy="4.5" r="1.5"/><circle cx="15" cy="13" r="1.5"/>' +
    '<circle cx="5" cy="13" r="1.5"/>',
  power_screw:
    '<path d="M2 7h16M2 13h16M4 7l3 6M8 7l3 6M14 7l3 6"/><rect x="9" y="4" width="5" height="12"/>',
  screw: '<path d="M6 3h8v3H6zM8 6v11l2 1 2-1V6M8 9l4 1M8 12l4 1M8 15l4 1"/>',
  press_fit: '<path d="M7 5h11v10H7zM2 8h9v4H2M14 2v3M14 15v3"/>',
};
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
const TAGS = { design: "from design", measured: "measured", guess: "guess, check it" };
const MOVABLE = ["revolute", "cylindrical", "prismatic"];
const AXES = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
const WORLD = { "+x": "Along +X", "-x": "Along -X", "+y": "Along +Y", "-y": "Along -Y",
  "+z": "Up (+Z)", "-z": "Down (-Z)" };
const PICK = '<path d="M5 3l11 6-5 1.5L9 16z"/>';
const CHECK = '<path d="M4 10.5l4 4 8-9"/>';
const CROSS = '<path d="M5 5l10 10M15 5L5 15"/>';

const axisName = (v) => {
  const i = v.findIndex((x) => Number(x) !== 0);
  if (i < 0 || v.some((x, k) => k !== i && Number(x) !== 0) || Math.abs(v[i]) !== 1) return null;
  return `${Number(v[i]) < 0 ? "-" : "+"}${"xyz"[i]}`;
};
const axisVector = (name) => AXES[name[1]].map((x) => (name[0] === "-" && x ? -x : x));
const label = (s) => String(s).replace(/_/g, " ");
const capital = (s) => label(s).replace(/^./, (c) => c.toUpperCase());

export function mount(root, app) {
  useStyles();
  const ui = { open: {}, edited: new Set(), design: null, sweep: null, custom: new Set(),
    loads: null, pick: false };
  let pending = null;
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
    ui.edited.has(path) ? null : (app.state.notes ?? []).find((n) => n.path === path);

  function tag(path) {
    const n = note(path);
    if (!n) return "";
    return `<span class="su-tag ${esc(n.from)}" title="${esc(n.why)}">${TAGS[n.from] ?? ""}</span>`;
  }

  function below(path, extra = "") {
    const n = note(path);
    const ask = (app.state.asks ?? []).find((a) => a.path === path);
    const lines = [extra];
    if (n?.why) lines.push(`<span class="su-why">${esc(n.why)}</span>`);
    if (ask && !isAnswered(lc(), path)) lines.push(`<span class="su-ask">${esc(ask.question)}</span>`);
    return lines.join("");
  }

  function field(path, title, control, extra = "") {
    const id = `su-${path}`;
    return `<div class="field" data-key="${esc(path)}">
      <div class="su-label"><label for="${esc(id)}">${esc(title)}</label>${tag(path)}</div>
      ${control}${below(path, extra)}</div>`;
  }

  // A number with a unit, or a reference to a size of the design.
  function quantity(path, title, unit = "", opts = {}) {
    const stored = getPath(lc(), path) ?? opts.value;
    const { text, suffix } = shownText(stored, unit);
    const read = parseQuantity(text, unit);
    let extra = "";
    if (read.kind === "ref") {
      const found = resolveRef(design(), read.ref);
      extra = found
        ? `<span class="chip su-ref" title="Follows the design">= ${esc(found.value)} ${esc(found.unit)}</span>`
        : `<span class="su-error">No size called ${esc(read.ref)} in the design</span>`;
    }
    if (stored && typeof stored === "object" && (stored.low ?? stored.high) != null) {
      extra += `<span class="su-why">Range ${esc(stored.low)} to ${esc(stored.high)}</span>`;
    }
    const message = read.kind === "bad" ? read.message : "";
    extra += `<span class="su-error" data-key="live" role="status">${esc(message)}</span>`;
    const hint = opts.placeholder ?? "";
    const list = opts.list ? `list="${esc(opts.list)}"` : "";
    return field(path, title,
      `<div class="su-q"><input class="input num" id="su-${esc(path)}" data-path="${esc(path)}"
        data-unit="${esc(unit)}" ${opts.bare ? "data-bare" : ""} ${list} autocomplete="off"
        spellcheck="false" value="${esc(text)}" placeholder="${esc(hint)}"
        ${read.kind === "bad" ? 'aria-invalid="true"' : ""}>
        ${suffix ? `<span class="su-unit">${esc(suffix)}</span>` : ""}</div>`, extra);
  }

  const option = (value, text, current) =>
    `<option value="${esc(value)}" ${value === current ? "selected" : ""}>${esc(text)}</option>`;

  function select(path, title, options, current, blank = "Choose", act = "") {
    const value = current ?? "";
    const known = !value || options.some(([v]) => v === value);
    const all = [["", blank], ...options, ...(known ? [] : [[value, value]])];
    return field(path, title,
      `<select class="select" id="su-${esc(path)}" data-path="${esc(path)}" ${act ? `data-act="${act}"` : ""}>
        ${all.map(([v, t]) => option(v, t, value)).join("")}</select>`);
  }

  const seg = (name, act, items, current) =>
    `<div class="seg" role="group" aria-label="${esc(name)}">${items.map(([v, t, data = ""]) =>
      `<button type="button" data-act="${act}" data-value="${esc(v)}" ${data}
        aria-pressed="${v === current}">${esc(t)}</button>`).join("")}</div>`;

  // Sizes of the named parts that fit a unit, offered while typing "=".
  function datalists(prefix, names, units) {
    return [...new Set(units)].map((unit) => {
      const rows = bodies().filter((b) => names.includes(b.name)).flatMap((b) =>
        (b.params ?? []).filter((p) => sameDims(unitDims(p.unit), unitDims(unit))).map((p) =>
          `<option value="=${esc(b.name)}.${esc(p.name)}">${esc(p.label)}: ${esc(p.value)} ${esc(p.unit)}</option>`));
      return `<datalist id="${esc(`${prefix}-${unit}`)}" data-key="${esc(`dl-${unit}`)}">${rows.join("")}</datalist>`;
    }).join("");
  }

  function mark(state) {
    if (state === "done") return `<span class="su-mark done">${svg(CHECK)}Done</span>`;
    if (state === "needs") return `<span class="su-mark needs"><i></i>Needs an answer</span>`;
    return `<span class="su-mark"><i></i>Optional</span>`;
  }

  const stateOf = (open, prefix, fallback = "done") =>
    open.some((p) => p === prefix || p.startsWith(`${prefix}.`)) ? "needs" : fallback;

  function details(key, summary, body, openByDefault, cls = "") {
    const open = ui.open[key] ?? openByDefault;
    return `<details class="${cls}" data-key="${esc(key)}" data-card="${esc(key)}" data-open="${esc(key)}" ${open ? "open" : ""}>
      <summary>${summary}</summary><div class="su-body">${body}</div></details>`;
  }

  const card = (key, number, title, state, body) =>
    `<section class="card su-card" data-key="${key}" data-card="${key}">
      <header><span class="su-num">${number}</span><h3>${title}</h3>${mark(state)}</header>
      <div class="su-body">${body}</div></section>`;

  const foldCard = (key, number, title, state, body) =>
    details(key, `<span class="su-num">${number}</span><h3>${title}</h3>${mark(state)}`, body,
      false, "card su-card");

  // ---- 1. What drives it ----

  function driveCard(open) {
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
      motion = `<div class="su-two" data-card="drive.sweep">
        ${quantity("drive.sweep.0", "From", span, { value: ends[0], bare: true })}
        ${quantity("drive.sweep.1", "To", span, { value: ends[1], bare: true })}</div>
        ${quantity("drive.stroke_time", "Time for one stroke", "s", list("s"))}`;
    } else motion = quantity("drive.speed", "Speed", speed, list(speed));
    const picker = `<div class="su-pick">
      <div class="grow">${select("drive.joint", "Joint the motor moves",
        movable.map((j) => [j.name, `${label(j.name)} (${j.kind === "prismatic" ? "slides" : "turns"})`]),
        drive.joint, "Choose a joint", "drive-joint")}</div>
      <button type="button" class="btn" data-act="pick" aria-pressed="${ui.pick}"
        aria-label="Pick the joint in the model" title="Pick the joint in the model">
        ${svg(PICK)}${ui.pick ? "Click it" : "Pick"}</button></div>`;
    return card("drive", 1, "What drives it", stateOf(open, "drive"), `${picker}
      ${seg("How it moves", "mode", [["speed", slides ? "Runs one way" : "Turns at a speed"],
        ["sweep", "Sweeps back and forth"]], sweep ? "sweep" : "speed")}
      ${motion}
      ${quantity(`drive.${effortKey}`, slides ? "Motor force" : "Motor torque", effortUnit,
        { placeholder: "optional", ...list(effortUnit) })}
      ${drive[effortKey] === undefined
        ? '<p class="su-why">Left blank, stalling cannot be assessed.</p>' : ""}
      ${datalists("su-drive", names, [speed, "s", effortUnit])}`);
  }

  // ---- 2. What it works against ----

  function directionValue(load, i) {
    const d = load.direction;
    if (ui.custom.has(i)) return "custom";
    if (d === "against_motion") return d;
    if (Array.isArray(d)) return axisName(d) ? `world${axisName(d)}` : "custom";
    if (d?.part) return axisName(d.part) ? `part${axisName(d.part)}` : "custom";
    return "";
  }

  function vectorFields(path, values, unit) {
    return `<div class="su-three">${"XYZ".split("").map((axis, k) =>
      quantity(`${path}.${k}`, axis, unit, { value: String(values[k] ?? ""), bare: true })).join("")}</div>`;
  }

  function loadItem(load, i) {
    const p = `load.${i}`;
    const body = bodies().find((b) => b.name === load.body);
    const kind = "moment" in load ? "moment" : "force";
    const unit = kind === "force" ? "N" : "N*m";
    const at = Array.isArray(load.at) ? "point" : (load.at ?? "");
    const frames = (body?.frames ?? []).map((f) => [f.name, `At ${label(f.name)}`]);
    const current = directionValue(load, i);
    const directions = [["against_motion", "Against motion"],
      ...Object.entries(WORLD).map(([k, t]) => [`world${k}`, t]),
      ...Object.keys(WORLD).map((k) => [`part${k}`, `Along the part's ${k.toUpperCase()}`]),
      ["custom", "Custom direction"]];
    const vector = load.direction?.part ?? (Array.isArray(load.direction) ? load.direction : []);
    return `<div class="su-item" data-key="${p}">
      <div class="su-head">
        <input class="input su-name" aria-label="Name of load ${i + 1}" data-path="${p}.name"
          data-text value="${esc(load.name)}" placeholder="load ${i + 1}">
        <button type="button" class="btn ghost icon" data-act="remove-load" data-value="${i}"
          aria-label="Remove ${esc(load.name ?? `load ${i + 1}`)}">${svg(CROSS)}</button></div>
      <div class="su-two">
        ${select(`${p}.body`, "Acts on", bodies().map((b) => [b.name, label(b.name)]), load.body,
          "Choose a part", "load-body")}
        ${select(`${p}.at`, "Where", [...frames, ["point", "A point"]], at, "Part's origin", "load-at")}
      </div>
      ${at === "point" ? vectorFields(`${p}.at`, load.at, "mm") : ""}
      ${seg("Force or moment", "load-kind",
        [["force", "Force", `data-load="${i}"`], ["moment", "Moment", `data-load="${i}"`]], kind)}
      <div class="su-two">
        ${quantity(`${p}.${kind}`, kind === "force" ? "Force" : "Moment", unit)}
        ${select(`${p}.direction`, "Direction", directions, current, "Choose", "load-direction")}
      </div>
      ${current === "custom" ? vectorFields(`${p}.direction${load.direction?.part ? ".part" : ""}`, vector, "") : ""}
    </div>`;
  }

  function loadsCard(open) {
    const none = !!lc().no_external_load;
    const loads = lc().load ?? [];
    const state = open.some((p) => p === "load" || p.startsWith("load.")) ? "needs" : "done";
    return card("load", 2, "What it works against", state, `
      ${none ? "" : loads.map(loadItem).join("")}
      ${none ? "" : `<button type="button" class="btn su-add" data-act="add-load" data-path="load">
        + Add a load</button>${below("load")}`}
      <label class="su-switch" data-key="none"><input type="checkbox" role="switch" data-act="none"
        data-path="no_external_load" ${none ? "checked" : ""}><span></span>Nothing pushes on it</label>`);
  }

  // ---- 3. How long ----

  function dutyCard(open) {
    const life = lc().duty?.life;
    const unit = /min/.test(life ?? "") ? "min" : (ui.lifeUnit ?? "h");
    return card("duty", 3, "How long it must last", stateOf(open, "duty"), `
      <div class="su-pick"><div class="grow">${quantity("duty.life", "Running time wanted", unit)}</div>
        ${seg("Unit of life", "life-unit", [["h", "Hours"], ["min", "Minutes"]], unit)}</div>
      ${quantity("duty.ambient", "Room temperature", "degC", { placeholder: "25 (15 to 35)" })}`);
  }

  // ---- 4. Joints ----

  function allowed(j) {
    return Object.entries(schema().interfaces ?? {}).filter(([, s]) => s.joints?.includes(j.kind));
  }

  function materialSelect(path, role, title = `${capital(role)} material`) {
    const families = {};
    for (const m of schema().materials ?? []) (families[m.family] ??= []).push(m.name);
    const current = getPath(lc(), path) ?? "";
    const known = !current || (schema().materials ?? []).some((m) => m.name === current);
    return field(path, title,
      `<select class="select" id="su-${esc(path)}" data-path="${esc(path)}">
        ${option("", "Choose a material", current)}${known ? "" : option(current, current, current)}
        ${Object.entries(families).map(([family, names]) => `<optgroup label="${esc(capital(family))}">
          ${names.map((n) => option(n, n, current)).join("")}</optgroup>`).join("")}</select>`);
  }

  function optionField(path, key, spec, j) {
    let current = getPath(lc(), path);
    const title = spec.label ?? capital(key);
    const blank = filled(spec.default) ? `Default: ${label(spec.default)}` : "Not set";
    if (!spec.choices) return quantityText(path, title, filled(spec.default) ? spec.default : "");
    let choices = spec.choices.map((c) => [c, capital(c)]);
    if (key === "pin_fixed_to" && j) {
      choices = choices.map(([c]) => [c, c === "parent" ? label(j.parent) : label(j.child)]);
      if (current === j.parent) current = "parent";
      if (current === j.child) current = "child";
    }
    return select(path, title, choices, current, blank);
  }

  function quantityText(path, title, placeholder) {
    return field(path, title, `<input class="input" id="su-${esc(path)}" data-path="${esc(path)}" data-text
      value="${esc(getPath(lc(), path))}" placeholder="${esc(placeholder)}">`);
  }

  // Required and drafted fields up front, the rest under "More".
  function sizeFields(base, dims, options, roles, names, j) {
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
      place(path, quantity(path, dim.label ?? capital(key), dim.unit ?? "", {
        list: `${list}-${dim.unit ?? ""}`,
        placeholder: filled(dim.default) ? String(dim.default) : dim.required ? "" : "optional",
      }), dim.required);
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
      ? details(`more.${base}`, `More${filledMore ? ` (${filledMore} set)` : ""}`,
        `<div class="su-grid">${more.join("")}</div>`, false, "su-more")
      : "";
    return `<div class="su-grid">${main.join("")}</div>${rest}
      ${datalists(list, names, Object.values(dims ?? {}).map((d) => d.unit ?? ""))}`;
  }

  function jointItem(j, open) {
    const base = joinPath(["joint", j.name]);
    const key = esc(base); // a name from a file may hold anything
    const chosen = lc().joint?.[j.name]?.type;
    const spec = schema().interfaces?.[chosen];
    const kinds = allowed(j);
    const state = stateOf(open, base, spec ? "done" : "none");
    const tiles = kinds.map(([kind, s]) => `<button type="button" class="su-tile" data-act="type"
      data-joint="${esc(j.name)}" data-value="${esc(kind)}" data-path="${key}.type"
      aria-pressed="${kind === chosen}">${svg(PICTURES[kind] ?? '<circle cx="10" cy="10" r="6"/>')}
      <span>${esc(WORDS[kind] ?? s.label ?? capital(kind))}</span></button>`).join("");
    const body = kinds.length
      ? `<div class="su-tiles" role="group" aria-label="Type of ${esc(j.name)}">${tiles}</div>
        ${tag(`${base}.type`)}${below(`${base}.type`)}
        ${spec ? sizeFields(base, spec.dims, spec.options, spec.roles, [j.parent, j.child], j)
          : '<p class="su-why">Choose what is in this joint. Without it, the joint is not assessed.</p>'}`
      : '<p class="su-why">This kind of joint cannot be assessed yet.</p>';
    const badge = state === "needs" ? mark("needs")
      : state === "done" ? mark("done") : '<span class="chip unknown">not checked</span>';
    const summary = `<span class="grow"><b class="clip">${esc(label(j.name))}</b>
      <span class="su-why clip">${esc(label(j.parent))} and ${esc(label(j.child))}</span></span>${badge}`;
    return `<div class="su-joint" data-key="${key}" data-card="${key}" data-hover="${esc(j.name)}">
      ${details(base, summary, body, state === "needs", "su-fold")}</div>`;
  }

  function jointList() {
    const order = (app.state.asks ?? []).map((a) => splitPath(a.path))
      .filter((p) => p[0] === "joint").map((p) => p[1]);
    const rank = (j) => (order.includes(j.name) ? order.indexOf(j.name) : order.length);
    return joints().filter((j) => j.kind !== "fixed" || lc().joint?.[j.name])
      .sort((a, b) => rank(a) - rank(b));
  }

  function jointsCard(open) {
    const shown = jointList();
    const spare = joints().filter((j) => j.kind === "fixed" && !lc().joint?.[j.name] && allowed(j).length);
    const add = spare.length
      ? `<select class="select" data-key="add-fixed" data-act="add-fixed" aria-label="Check a fixed joint">
          ${option("", "+ Check a fixed joint (screws, press fit)", "")}
          ${spare.map((j) => option(j.name, label(j.name), "")).join("")}</select>`
      : "";
    const state = stateOf(open, "joint", Object.keys(lc().joint ?? {}).length ? "done" : "optional");
    return card("joint", 4, "Joints", state, shown.map((j) => jointItem(j, open)).join("") + add);
  }

  // ---- 5 and 6. Gears, strength ----

  const toothed = () => bodies().filter(isToothed);

  function gearsCard(number, open) {
    const meshes = Object.entries(lc().gear ?? {});
    const spec = schema().gears;
    const turning = joints().filter((j) => MOVABLE.includes(j.kind) && j.kind !== "prismatic")
      .map((j) => [j.name, `${label(j.name)} (${label(j.child)})`]);
    const items = meshes.map(([name, table]) => {
      const base = joinPath(["gear", name]);
      const given = gearSizes(design(), table, name);
      // What the toothed parts say need not be typed again.
      const dims = Object.fromEntries(Object.entries(spec?.dims ?? {}).map(([key, dim]) =>
        [key, key in given
          ? { ...dim, required: false, default: given[key] == null ? "from the part"
            : `${given[key]} from the design` }
          : dim]));
      const which = ["a", "b"].map((side) => {
        const gears = gearsOn(design(), table[`joint_${side}`]);
        if (gears.length < 2) return "";
        return select(`${base}.part_${side}`, `Which gear, ${side === "a" ? "first" : "second"}`,
          gears.map((b) => [b.name, label(b.name)]), table[`part_${side}`]);
      }).join("");
      return `<div class="su-item" data-key="${esc(base)}" data-card="${esc(base)}">
        <div class="su-head"><b class="grow clip">${esc(label(name))}</b>
          <button type="button" class="btn ghost icon" data-act="remove" data-value="${esc(base)}"
            aria-label="Remove gear mesh ${esc(name)}">${svg(CROSS)}</button></div>
        <div class="su-two">
          ${select(`${base}.joint_a`, "First gear turns with", turning, table.joint_a)}
          ${select(`${base}.joint_b`, "Second gear turns with", turning, table.joint_b)}
          ${which}
        </div>
        ${sizeFields(base, dims, spec?.options, ["a", "b"], toothed().map((b) => b.name))}</div>`;
    }).join("");
    return foldCard("gear", number, "Gears", stateOf(open, "gear", meshes.length ? "done" : "optional"),
      `${items}<button type="button" class="btn su-add" data-act="add-gear">+ Add a gear mesh</button>`);
  }

  function partsCard(number, open) {
    const kinds = schema().members ?? {};
    const parts = Object.entries(lc().part ?? {}).filter(([, t]) => t.type);
    const items = parts.map(([name, t]) => {
      const base = joinPath(["part", name]);
      const touching = joints().filter((j) => j.parent === name || j.child === name)
        .map((j) => [j.name, label(j.name)]);
      const spec = kinds[t.type] ?? {};
      return `<div class="su-item" data-key="${esc(base)}" data-card="${esc(base)}">
        <div class="su-head"><b class="grow clip">${esc(label(name))}</b>
          <span class="chip">${esc(WORDS[t.type] ?? t.type)}</span>
          <button type="button" class="btn ghost icon" data-act="remove" data-value="${esc(base)}"
            aria-label="Stop checking ${esc(name)}">${svg(CROSS)}</button></div>
        <div class="su-two">${select(`${base}.from`, "Joint at one end", touching, t.from)}
          ${select(`${base}.to`, "Joint at the other", touching, t.to)}</div>
        ${sizeFields(base, spec.dims, spec.options, [], [name])}</div>`;
    }).join("");
    const spare = bodies().filter((b) => !lc().part?.[b.name]?.type);
    const add = Object.entries(kinds).map(([kind, spec]) =>
      `<select class="select" data-key="add-${esc(kind)}" data-act="add-part" data-value="${esc(kind)}"
        aria-label="Check a part as a ${esc(spec.label ?? kind)}">
        ${option("", `+ Check a part as a ${(WORDS[kind] ?? spec.label ?? kind).toLowerCase()}`, "")}
        ${spare.map((b) => option(b.name, label(b.name), "")).join("")}</select>`).join("");
    return foldCard("part", number, "Parts to check for strength",
      stateOf(open, "part", parts.length ? "done" : "optional"),
      `${items}${spare.length ? add : ""}`);
  }

  // ---- Top and bottom ----

  function problems() {
    const { error, problems: found = [] } = app.state;
    const list = found.length ? found : error ? [error] : [];
    if (!list.length) return "";
    const title = error && found.length ? error : error ? "Something went wrong" : "Check these";
    return `<div class="su-problems" data-key="problems" role="alert"><h3>${esc(title)}</h3><ul>
      ${list.map((text) => {
        const to = linkProblem(text);
        return `<li>${to ? `<button type="button" data-act="goto" data-value="${esc(to)}">${esc(text)}</button>`
          : esc(text)}</li>`;
      }).join("")}</ul></div>`;
  }

  function render() {
    clearTimeout(pending);
    pending = null;
    if (design()?.name !== ui.design) {
      Object.assign(ui, { design: design()?.name, open: {}, edited: new Set(), sweep: null,
        custom: new Set(), loads: null, ends: null });
    }
    if (!design() || !app.state.schema) {
      morph(root, '<p class="su-empty muted" data-key="empty">Open a mechanism to set up a test.</p>');
      return;
    }
    const { done, total, open } = status();
    const samples = app.state.view?.samples ?? 400;
    const gears = toothed().length > 1 || Object.keys(lc().gear ?? {}).length > 0;
    const members = Object.keys(schema().members ?? {}).length;
    const busy = !!app.state.busy;
    const testing = app.state.busy === "Testing";
    morph(root, `
      <div class="su-top" data-key="top">
        <div class="grow"><div class="su-count num" role="status">${done} of ${total} answered</div>
          <div class="bar"><i style="width:${total ? (100 * done) / total : 100}%"></i></div></div>
        <button type="button" class="btn" data-act="next" ${open.length ? "" : "disabled"}>Next question</button>
      </div>
      <div class="scroll su-scroll" data-key="scroll">
        ${problems()}
        ${driveCard(open)}${loadsCard(open)}${dutyCard(open)}${jointsCard(open)}
        ${gears ? gearsCard(5, open) : ""}
        ${members ? partsCard(gears ? 6 : 5, open) : ""}
      </div>
      <div class="su-run" data-key="run">
        ${app.state.stale && app.state.result
          ? '<p class="su-why" data-key="stale">The setup changed. Run the test again to update results.</p>' : ""}
        <button type="button" class="btn primary" data-act="run" ${busy ? "disabled" : ""}>
          ${testing ? "Testing..." : "Run test"}</button>
        <div class="row">
          ${seg("Detail of the test", "samples", [["200", "Quick", 'title="200 samples"'],
            ["400", "Normal", 'title="400 samples"'], ["1000", "Thorough", 'title="1000 samples"']],
            String(samples))}
          <span class="grow"></span>
          <button type="button" class="btn ghost" data-act="save">Save setup</button>
        </div>
      </div>`);
  }

  // ---- Actions ----

  function goto(path) {
    const parts = splitPath(path);
    // Open every section on the way to the field before looking for it.
    const group = joinPath(parts.slice(0, 2));
    for (const key of [parts[0], group, `more.${group}`]) {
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
    for (let e = target.parentElement; e && e !== root; e = e.parentElement) {
      if (e.tagName === "DETAILS") e.open = true;
    }
    reveal(target, true);
    target.focus({ preventScroll: true });
  }

  function next() {
    const open = status().open;
    const order = (p) => (app.state.asks ?? []).findIndex((a) => a.path === p) >>> 0;
    const queue = [...open].sort((a, b) => order(a) - order(b));
    if (!queue.length) return;
    ui.last = queue[(queue.indexOf(ui.last) + 1) % queue.length];
    goto(ui.last);
  }

  const setLoads = (loads) => set("load", loads.length ? loads : undefined);
  const editLoad = (i, change) => setLoads((lc().load ?? []).map((l, k) => (k === i ? change(l) : l)));
  const loadIndex = (path) => Number(splitPath(path)[1]);

  function chooseType(name, type) {
    const spec = schema().interfaces[type];
    const old = lc().joint?.[name] ?? {};
    const keep = new Set([...Object.keys(spec.dims ?? {}), ...Object.keys(spec.options ?? {}),
      ...(spec.roles ?? [])]);
    const kept = Object.entries(old).filter(([k]) => keep.has(k));
    const base = joinPath(["joint", name]);
    set(base, old.type === type ? undefined : { type, ...Object.fromEntries(kept) });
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
    run: () => app.run(),
    save: () => app.exportToml(),
    samples: (el) => {
      app.state.view.samples = Number(el.dataset.value);
      app.emit("view", app.state.view);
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
    mode: (el) => {
      ui.sweep = el.dataset.value === "sweep";
      for (const key of ui.sweep ? ["speed"] : ["sweep", "stroke_time"]) {
        if (lc().drive?.[key] !== undefined) set(`drive.${key}`, undefined);
      }
    },
    "life-unit": (el) => {
      ui.lifeUnit = el.dataset.value;
      const read = parseQuantity(lc().duty?.life, "h");
      // The number stays as typed and takes the newly chosen unit.
      if (read.kind === "number") set("duty.life", `${read.number} ${ui.lifeUnit}`);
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
    "load-kind": (el) => editLoad(Number(el.dataset.load), ({ force, moment, ...rest }) => {
      const kind = el.dataset.value;
      return { ...rest, [kind]: kind === "force" ? force : moment };
    }),
    type: (el) => chooseType(el.dataset.joint, el.dataset.value),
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
      if (!j) return;
      const base = joinPath(["joint", j.name]);
      set(base, {});
      ui.open[base] = true;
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
    const live = el.closest(".field").querySelector('[data-key="live"]');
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
    for (const el of root.querySelectorAll("[data-hover]")) {
      el.classList.toggle("lit", ref?.kind === "joint" && ref.name === el.dataset.hover);
    }
  });
  app.on("design", (change) => {
    if (change?.fresh) ui.design = ui.lifeUnit = null;
    later();
  });
  app.on("ask", ({ path }) => goto(path));
  for (const event of ["loadcase", "result", "busy", "view", "error"]) app.on(event, later);
  render();
}
