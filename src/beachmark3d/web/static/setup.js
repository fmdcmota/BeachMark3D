// The fields of the test setup, built from app.state.schema and editing app.state.loadcase. The
// Properties pane (properties.js) puts them on its pages; here is what each of them does.

import { icon } from "./icons.js";
import { HELD, alike, matched, origin, usual } from "./inputs.js";
import { numberFields } from "./number-field.js";
import { STILL_WORDS, standsStill } from "./planned.js";
import {
  KINDS, display, gearSizes, gearsOn, getPath, impossible, isSweep, isToothed, joinPath, linkProblem, parseQuantity, problemText,
  progress, resolveRef, runsSaid, said, setPath, shownText, splitPath, storedText, unitDims, isSpread, keepBound, switchKind,
  SERVO_SPEED, TORQUE_UNITS, asMotor, isServo, retorqued, torqueUnit,
} from "./setup-fields.js";
import { beltFields } from "./belts.js";
import { cap, esc, fmt, nice, unit as shownUnit } from "./text.js";
import { sizeName } from "./tree.js";
import { fieldName } from "./words.js";

import { springFields } from "./setup-springs.js";
export * from "./setup-fields.js";
export { fieldName, problemList } from "./words.js";

export const MOVABLE = ["revolute", "cylindrical", "prismatic"];
const AXES = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
const DIRECTIONS = ["-z", "+z", "-x", "+x", "-y", "+y"];
const axisWords = (axis) => axis.replace("-", "\u2212").toUpperCase();

const axisName = (v) => {
  const i = v.findIndex((x) => Number(x) !== 0);
  if (i < 0 || v.some((x, k) => k !== i && Number(x) !== 0) || Math.abs(v[i]) !== 1) return null;
  return `${Number(v[i]) < 0 ? "-" : "+"}${"xyz"[i]}`;
};
const axisVector = (name) => AXES[name[1]].map((x) => (name[0] === "-" && x ? -x : x));
const sameDims = (a, b) => a && b && a.every((e, i) => e === b[i]);
export const within = (path, key) => path === key || path.startsWith(`${key}.`);
/** The number beside the name of a pane on its tab: how many values are missing. */
export function countOn(root, n) {
  // The frame looks at every change of these, so they are only set when they differ.
  for (const [key, value] of Object.entries({ count: n ? String(n) : "", mark: n ? "near" : "" })) {
    if ((root.dataset[key] ?? "") !== value) root.dataset[key] = value;
  }
}
export const filled = (v) => v !== undefined && v !== null && v !== "";
export const named = (name) => (name === "world" ? "Ground" : cap(nice(name)));

// The rows have room for a word or two. The full name of a field is the tip of its label.
const SHORT = {
  clearance: "Clearance", print_loss: "Lost in printing", clearance_of: "Clearance is", side: "Support width", gap: "Gap to support",
  h: "Cooling", friction: "Friction", wear_limit: "Worn out at", support: "Held at", pin_fixed_to: "Pin fixed in", element: "Rolls on",
  thrust_od: "Thrust face", thrust_id: "Its hole", C: "Dynamic rating", C0: "Static rating", f0: "Factor f0", lead: "Travel per turn", free_length: "Free length", end_factor: "End factor",
  must_hold: "Holds unpowered", preload: "Tightened to", count: "Screws", thread_factor: "Thread factor", thread_friction: "Thread friction",
  clamp_friction: "Face friction", pull: "Pulled along", hub_od: "Hub outside", interference: "Too big by", relaxation: "Grip kept", roughness_shaft: "Shaft Rz", roughness_hub: "Bore Rz",
  teeth_a: "First teeth", teeth_b: "Second teeth", module: "Module", face_width: "Tooth width", fillet_factor: "Root factor",
  eye_width: "Width at hole", edge: "Beyond the hole", k_across: "Buckling factor", imperfection: "Crookedness", eye_stress_factor: "Hole factor",
  surface_factor: "Finish factor", layer_factor: "Layer factor", finish: "Finish", stress_factor: "Step factor",
};
const WORDS = {
  ...HELD, drawing: "As drawn", parts: "As measured on the parts", yes: "Yes", no: "No",
  positive: "Along the axis", negative: "Against the axis",
};
const FIT = ["clearance", "print_loss", "clearance_of", "backlash"];
const WEAR = ["lubrication", "friction", "wear_rate", "wear_limit", "h"];
const FRONT = ["support", "pin_fixed_to", "element", "must_hold", "count", "preload", "teeth_a", "teeth_b", "module", "pressure_angle"];
// One plain sentence each, for what many leave open without knowing what hangs on it.
const WHY = {
  plain_pin: "What printing leaves of the clearance decides whether the joint can turn at all.",
  slider: "What printing leaves of the clearance decides whether the slide can move at all.",
  gear: "How much thinner the teeth are than standard. Without it, teeth set a little too close count as wedged.",
  at: "A push beside the guide twists the slide. Far enough out it jams, however strong the motor.",
  output: "The test then says whether this joint gets there. Without it, the test only sees that everything moves with the motor.",
};

/**
 * The fields under `root`. `draw` draws the pane again; `size(el)` takes a number field that is a size
 * of a part and says whether it was one; `grouped()` says whether alike joints change together.
 */
export function setupForm(root, app, { draw, size, grouped }) {
  const fresh = () => ({ edited: new Set(), sweep: null, custom: new Set(), loads: null, ends: null, ranges: new Set(),
    runs: false, lifeUnit: null, flash: new Set(), kinds: {}, moving: [], motor: null, torque: null, travel: undefined, gravity: undefined });
  const ui = { ...fresh(), open: {}, pick: false };
  let missing = new Set(); // paths still to be answered, as of this drawing
  let wrong = new Set(); // paths with a value that cannot be used
  let faults = new Map(); // path -> problem sentences not yet placed at a field

  const lc = () => app.state.loadcase ?? {};
  const schema = () => app.state.schema ?? {};
  const design = () => app.state.design;
  const joints = () => design()?.joints ?? [];
  const bodies = () => design()?.bodies ?? [];
  const joint = (name) => joints().find((j) => j.name === name);
  const sweeping = () => (isSweep(lc().drive) ? true : (ui.sweep ?? false));

  // ---------------------------------------------------------------- writing

  /** The same change for the alike ones, as places for app.change; null if it is for this one alone. */
  function copies(path, value) {
    const [table, name, key] = splitPath(path);
    if (!["joint", "gear", "part"].includes(table) || !grouped()) return null;
    if (table === "gear" && (!key || /^(joint|part)_[ab]$/.test(key))) return null;
    const twins = alike(app.state, table, name);
    if (!twins) return null;
    const rest = splitPath(path).slice(2);
    const places = twins.names.map((other) => {
      const own = (v) => (v && typeof v === "object" && !Array.isArray(v)
        ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, own(x)])) : matched(app.state, table, name, other, v));
      return { path: [table, other, ...rest], value: own(value) };
    }).filter((p) => JSON.stringify(getPath(lc(), joinPath(p.path))) !== JSON.stringify(p.value));
    const what = key ? fieldName(path, design(), schema(), lc()).replace(/^.*, /, "") : "kind";
    return { places, label: `${cap(twins.words)}, ${what}` };
  }

  function set(path, value) {
    const all = copies(path, value);
    if (all) {
      for (const p of all.places) ui.edited.add(joinPath(p.path));
      if (all.places.length) app.change(all.places, all.label, path);
      return draw();
    }
    // The same value again would be a step of its own to undo.
    if (JSON.stringify(getPath(lc(), path)) === JSON.stringify(value)) return;
    ui.edited.add(path);
    app.setLoadcase(path, value);
    draw();
  }

  /** Back to what the design or its files say, or to what is assumed. */
  function back(path) {
    if (path === "gravity.direction" && lc().gravity === false) return app.takeBack(["gravity"]);
    if (path.startsWith("load.")) return write(path, getPath(app.state.draft, path));
    const all = copies(path);
    const paths = all ? all.places.map((p) => joinPath(p.path)) : [path];
    for (const p of paths) ui.edited.delete(p);
    if (path === "drive.sweep") ui.ends = null;
    app.takeBack(paths.length ? paths : [path], all?.label);
    draw();
  }

  // ---------------------------------------------------------------- pieces

  const question = (path) =>
    missing.has(path) ? (app.state.asks ?? []).find((a) => a.path === path)?.question ?? "" : "";
  const small = (text, cls = "quiet") => `<span class="pf-line ${cls}">${esc(text)}</span>`;
  const why = (key, id = key) => `<p class="pf-why" data-key="why-${id}">${esc(WHY[key])}</p>`;
  const button = (act, value, html, attrs = "") =>
    `<button type="button" data-act="${act}" data-value="${esc(value)}" data-key="${esc(`${act}-${value}`)}" ${attrs}>${html}</button>`;
  const tip = (words) => `aria-label="${esc(words)}" data-tip="${esc(words)}"`;

  /** The problems that name this path, as text under its field, less what `heard` already says. */
  function fault(path, heard = "") {
    const found = faults.get(path) ?? [];
    faults.delete(path);
    return [...new Set(found.map((text) => problemText(text, sweeping())))].filter((text) => text !== heard)
      .map((text) => small(text, "pf-error")).join("");
  }

  const SIGN = { design: "=", assumed: "\u2248", missing: "!" };
  /** The mark at the left of a field: where its value comes from, or the way back once it was typed over. */
  function mark(path, found) {
    if (found.back) {
      return `<button type="button" class="from back" data-key="from" data-act="back" data-value="${esc(path)}" tabindex="-1"
        data-keys="Alt+Backspace" ${tip(found.back.words)}>${icon("undo")}</button>`;
    }
    const sign = SIGN[found.from];
    return sign ? `<span class="from of-${found.from}" data-key="from" data-tip="${esc(found.words)}" aria-hidden="true">${sign}</span>`
      : '<span class="from" data-key="from"></span>';
  }
  /** The same for a reader of the screen, on the control itself. */
  const told = (found) => (found.words || found.back ? `aria-description="${esc(found.words || `Typed. ${found.back.words} with Alt and Backspace`)}"` : "");

  // One line: the label at the left, the control and what is said about it at the right.
  function row(path, title, control, { under = "", scrub = false, heard = "", hint = question(path), id = `pf-${path}` } = {}) {
    return `<div class="pf" data-key="${esc(path)}">
      <label for="${esc(id)}" class="clip" ${scrub ? "data-scrub" : ""} ${hint ? `data-tip="${esc(hint)}"` : ""}>${esc(title)}</label>
      <div class="pf-val">${control}</div>${fault(path, heard)}${under}</div>`;
  }
  const fact = (title, html, key = title) => `<div class="pf fact" data-key="${esc(key)}"><span class="pf-label clip">${esc(title)}</span>
    <div class="pf-val"><span class="clip">${html}</span></div></div>`;

  /** Attributes of the control that answers `path`. */
  const needs = (path, wanted = missing.has(path)) => (wanted ? 'aria-required="true" data-missing' : "");

  /** The well with a number in it, or a reference to a size of the design. */
  function well(path, unit, stored, opts = {}) {
    const shown = display(stored, unit, design());
    const read = parseQuantity(shown.full, unit);
    const lost = read.kind === "ref" && !resolveRef(design(), read.ref);
    const bad = read.kind === "bad" || lost;
    if (bad) wrong.add(path);
    const wanted = !shown.full && (opts.missing ?? missing.has(path));
    const u = shown.unit === SERVO_SPEED ? "s/60\u00b0" : shownUnit(shown.unit);
    const found = opts.bare ? null : opts.found ?? (wanted ? { from: "missing", words: question(path) || "Needed before the test" }
      : origin(app.state, path, { unit, given: opts.given !== undefined }));
    // A blank field shows the value the test will use as if it were written there.
    const usually = found && usual(app.state, path);
    const used = shown.full || wanted ? "" : opts.used ?? (shownText(opts.given ?? usually?.used, unit).text || usually?.words || "");
    // A size that was typed and is another in the drawing is worth a look.
    const other = opts.drawn && read.kind === "number" && !shown.ref && Math.abs(read.number / opts.drawn - 1) > 0.005 ? `drawn ${fmt(opts.drawn)}` : "";
    const spread = shown.spread || other || (shown.full && opts.either ? `\u00b1${opts.either}` : "");
    const range = opts.range ? button("range", path, "±", `class="pf-range" tabindex="-1" aria-expanded="${ui.ranges.has(path)}" ${tip("Give a range")}`) : "";
    const id = `pf-${path}`;
    return {
      shown, read, lost, unit: u,
      html: `<span class="field ${ui.flash.has(path) ? "pf-flash" : ""}" data-key="well-${esc(path)}">
        ${opts.prefix ? `<span class="pf-axis">${esc(opts.prefix)}</span>` : found ? mark(path, found) : ""}${range}
        ${spread ? `<span class="pf-spread clip num" data-key="spread" ${shown.spread || other ? "" : `data-tip="No range is given, so ${opts.either} more or less is taken"`}>${esc(spread)}</span>` : ""}
        <input id="${esc(id)}" data-path="${esc(path)}" ${numbers.attrs(id, unit, bad || faults.has(path))} ${opts.bare ? "data-bare" : ""}
          ${opts.list ? `list="${esc(opts.list)}"` : ""} ${opts.label ? `aria-label="${esc(opts.label)}"` : ""} ${found ? told(found) : ""}
          autocomplete="off" spellcheck="false" inputmode="text" value="${esc(shown.rest)}" data-full="${esc(shown.full)}"
          placeholder="${esc(wanted ? "Needed" : used || (opts.fallback ?? "not given"))}" ${needs(path, wanted)}
          ${used ? 'class="pf-used"' : ""} ${shown.ref ? "data-ref" : ""}>
        ${opts.units ?? (opts.prefix || (opts.bare && !u) ? "" : `<span class="unit">${used && usually?.words && opts.used === undefined && opts.given === undefined ? "" : esc(u)}</span>`)}</span>`,
    };
  }

  /** A row with a number. `opts.under` is what is said below it. */
  function quantity(path, title, unit = "", opts = {}) {
    const stored = opts.stored === undefined ? getPath(lc(), path) : opts.stored;
    const { shown, read, lost, html } = well(path, unit, stored, opts);
    const message = read.kind === "bad" ? read.message : "";
    const under = `${numbers.line(`pf-${path}`, message)}${lost ? small(`No size called ${read.ref} in the design`, "pf-error") : ""}${opts.under ?? ""}`;
    const bounds = opts.range && ui.ranges.has(path) ? boundsRow(path, unit, stored) : "";
    return row(path, title, html, { under, heard: message, scrub: !shown.ref && !shown.spread && !!shown.rest,
      hint: question(path) || (opts.full && opts.full !== title ? opts.full : "") }) + bounds;
  }

  // The least and the most a value may be, for those who do not write "25 (15 to 35)".
  function boundsRow(path, unit, stored) {
    const ends = ["low", "high"].map((side) => {
      const value = typeof stored === "object" ? stored?.[side] : undefined;
      const id = `pf-${path}-${side}`;
      return `<span class="field" data-key="${side}"><span class="pf-axis">${side === "low" ? "min" : "max"}</span>
        <input id="${esc(id)}" data-bound="${side}" data-of="${esc(path)}" ${numbers.attrs(id, unit)} autocomplete="off"
          aria-label="${side === "low" ? "Least" : "Most"}" value="${esc(shownText(value, unit).text)}"></span>`;
    }).join("");
    const lines = ["low", "high"].map((side) => numbers.line(`pf-${path}-${side}`)).join("");
    return `<div class="pf" data-key="${esc(`bounds-${path}`)}"><span class="pf-label quiet">From, to</span>
      <div class="pf-val pf-two">${ends}</div>${lines}</div>`;
  }

  // Three numbers of a point or a direction, side by side.
  function triple(path, title, values, unit) {
    let lines = "";
    const wells = [..."xyz"].map((axis, k) => {
      const out = well(`${path}.${k}`, unit, String(values[k] ?? ""),
        { bare: true, prefix: axis, label: `${title} ${axis}`, fallback: "" });
      lines += numbers.line(`pf-${path}.${k}`, out.read.message);
      return out.html;
    }).join("");
    const errors = [0, 1, 2].map((k) => fault(`${path}.${k}`)).join("");
    return `<div class="pf" data-key="${esc(path)}-three"><span class="pf-label">${esc(title)}${unit ? `, ${esc(unit)}` : ""}</span>
      <div class="pf-val pf-three">${wells}</div>${lines}${errors}</div>`;
  }

  /** A few choices side by side. A second press of an optional one takes it back. */
  function seg(name, act, items, current, attrs = "") {
    const buttons = items.map(([v, text, words]) => button(act, v, esc(text),
      `aria-pressed="${v === current}" ${words ? tip(words) : ""} ${attrs}`)).join("");
    return `<div class="seg" role="group" aria-label="${esc(name)}">${buttons}</div>`;
  }
  const segRow = (key, title, control) => `<div class="pf" data-key="${esc(key)}"><span class="pf-label">${esc(title)}</span><div class="pf-val">${control}</div></div>`;

  const option = (value, text, current) =>
    `<option value="${esc(value)}" ${value === current ? "selected" : ""}>${esc(text)}</option>`;

  /** A list to choose from, with the mark in it. `inside` is the options as HTML where they are grouped. */
  function choice(path, options, { blank = "Choose", attrs = "", inside, value = getPath(lc(), path) ?? "", found } = {}) {
    const wanted = missing.has(path) && !value;
    const usually = usual(app.state, path);
    const at = value || usually?.value || "";
    const known = !at || inside || options.some(([v]) => v === at);
    found ??= wanted ? { from: "missing", words: question(path) || "Needed before the test" } : origin(app.state, path);
    const empty = wanted ? "Needed" : !usually?.value && usually?.words ? usually.words : blank;
    const all = [...(empty === null ? [] : [["", empty]]), ...options, ...(known ? [] : [[at, nice(at)]])];
    return `<span class="pick ${ui.flash.has(path) ? "pf-flash" : ""}" data-key="pick">${mark(path, found)}
      <select class="select ${wanted ? "near" : at || usually ? "" : "none"}" id="pf-${esc(path)}" data-path="${esc(path)}" ${attrs} ${needs(path)} ${told(found)}
        ${faults.has(path) ? 'aria-invalid="true"' : ""}>${inside ? `${option("", empty, at)}${inside(at)}` : all.map(([v, t]) => option(v, t, at)).join("")}</select></span>`;
  }
  const select = (path, title, options, opts = {}) => row(path, title, choice(path, options, opts), { hint: question(path) || (opts.full ?? ""), under: opts.under });

  const toggle = (path, title, on, attrs) => `<label class="pf-toggle" data-key="${esc(`toggle-${path}`)}">
    <input type="checkbox" role="switch" class="switch" data-path="${esc(path)}" ${attrs} ${on ? "checked" : ""}><span>${esc(title)}</span></label>`;

  const adding = (act, text, attrs = "") =>
    `<div class="pf-add" data-key="${act}"><button type="button" class="btn plain" data-act="${act}" ${attrs}>${icon("plus")}${esc(text)}</button></div>`;

  // Sizes of the named parts that fit a unit, offered while typing "=".
  function datalists(prefix, names, units) {
    return [...new Set(units)].map((unit) => {
      const rows = bodies().filter((b) => names.includes(b.name)).flatMap((b) =>
        (b.params ?? []).filter((p) => sameDims(unitDims(p.unit), unitDims(unit))).map((p) =>
          `<option value="=${esc(b.name)}.${esc(p.name)}">${esc(cap(sizeName(app, b.name, p.name)))}: ${
            esc(p.value)} ${esc(shownUnit(p.unit ?? ""))}</option>`));
      return `<datalist id="${esc(`${prefix}-${unit}`)}" data-key="${esc(`dl-${unit}`)}">${rows.join("")}</datalist>`;
    }).join("");
  }

  const openAt = (paths) => ({
    needed: paths.filter((p) => missing.has(p) && !wrong.has(p)).length,
    bad: paths.filter((p) => wrong.has(p)).length,
  });

  /** A group that folds and says in a phrase what it holds. `key` is shared by the pages of one kind,
   *  so that what is opened for one joint is open for the next. */
  function group(key, title, phrase, body, { open = false, paths = [] } = {}) {
    const { needed, bad } = openAt(paths);
    ui.open[key] ??= open;
    const shown = ui.open[key] || needed || bad;
    return `<details class="pf-group" data-key="${esc(key)}" ${shown ? "open" : ""}>
      <summary data-open="${esc(key)}" class="${ui.flash.has(key) ? "pf-flash" : ""}"><span>${esc(title)}</span>
        <span class="pf-phrase clip">${needed ? `<span class="near">${needed} needed</span>` : ""}${bad ? `<span class="fails">${bad} to correct</span>` : ""}${
  needed || bad ? "" : esc(phrase)}</span>${icon("chevron")}</summary>
      <div class="pf-body">${body}</div></details>`;
  }

  /** What a closed group says of its fields: "2 typed, 3 assumed". */
  function phrase(paths, given = {}) {
    const count = { typed: 0, assumed: 0 };
    for (const p of paths) {
      const { from } = origin(app.state, p, { given: splitPath(p)[2] in given });
      if (from in count) count[from] += 1;
    }
    return ["typed", "assumed"].filter((k) => count[k]).map((k) => `${count[k]} ${k}`).join(", ") || "nothing given";
  }

  // ---------------------------------------------------------------- what drives it

  const slides = () => joint(lc().drive?.joint)?.kind === "prismatic";
  /** The part that the driven joint moves. */
  function moved(j) {
    const still = ["world"];
    for (const at of still) {
      for (const f of joints()) {
        const other = f.kind !== "fixed" ? null : f.parent === at ? f.child : f.child === at ? f.parent : null;
        if (other && !still.includes(other)) still.push(other);
      }
    }
    return still.includes(j.child) ? j.parent : j.child;
  }

  function drive() {
    const held = lc().drive ?? {};
    const chosen = joint(held.joint);
    const straight = slides();
    const sweep = sweeping();
    const [speed, span] = straight ? ["mm/s", "mm"] : ["rpm", "deg"];
    const names = chosen ? [chosen.parent, chosen.child] : bodies().map((b) => b.name);
    const list = (unit) => ({ list: `pf-drive-${unit}` });
    let motion;
    if (sweep) {
      const ends = held.sweep ?? ui.ends ?? [];
      const wells = [0, 1].map((i) => well(`drive.sweep.${i}`, span, ends[i],
        { bare: true, prefix: i ? "to" : "from", label: i ? "To" : "From", missing: missing.has("drive.sweep") }));
      motion = `<div class="pf" data-key="drive.sweep" data-path="drive.sweep"><span class="pf-label">Ends, ${esc(shownUnit(span))}</span>
          <div class="pf-val pf-two">${wells.map((x) => x.html).join("")}</div>${wells.map((x, i) => numbers.line(`pf-drive.sweep.${i}`, x.read.message)).join("")}${fault("drive.sweep")}</div>
        ${quantity("drive.stroke_time", "One stroke in", "s", { ...list("s"), full: "Time for one stroke" })}`;
    } else motion = quantity("drive.speed", "Speed", speed, list(speed));
    const pick = button("pick", "", icon("target"),
      `class="btn square pf-pick" aria-pressed="${ui.pick}" ${tip("Pick the joint in the model")}`);
    const options = joints().filter((j) => MOVABLE.includes(j.kind)).map((j) => [j.name, `${named(j.name)}${j.kind === "prismatic" ? " (slides)" : ""}`]);
    return `${fault("drive")}${row("drive.joint", "Driven joint", `${choice("drive.joint", options, { blank: "Choose a joint", attrs: 'data-act="drive-joint"' })}${pick}`)}
      ${segRow("mode", "It moves", seg("How it moves", "mode", [["speed", straight ? "One way" : "Round"], ["sweep", "Back and forth"]], sweep ? "sweep" : "speed"))}
      ${motion}${straight ? pushRows(chosen) : ""}
      ${motorRows(held, chosen, list)}
      ${datalists("pf-drive", names, [speed, "s", straight ? "N" : "N*m"])}`;
  }

  // Where on the part the motor pushes: this decides whether the slide jams.
  function pushRows(chosen) {
    const path = "drive.at";
    const at = lc().drive?.at;
    const frames = (bodies().find((b) => b.name === moved(chosen))?.frames ?? []).map((f) => [f.name, `At ${nice(f.name)}`]);
    const point = Array.isArray(at);
    return `${select(path, "Pushes at", [...frames, ["point", "A point"]], { value: point ? "point" : (at ?? ""), blank: "On the joint's axis",
      attrs: 'data-act="push-at"', full: `Where on ${nice(moved(chosen))} the motor pushes` })}
      ${point ? triple(path, "Point", at, "mm") : ""}${why("at")}`;
  }

  const servoNow = () => (ui.motor ? ui.motor === "servo" : isServo(lc().drive, joint(lc().drive?.joint)));

  // What the data sheet of a motor or a servo says; what few sheets say is folded away.
  function motorRows(held, chosen, list) {
    const straight = slides();
    const effort = straight ? "motor_force" : "motor_torque";
    const servo = servoNow();
    const path = `drive.${effort}`;
    const unit = straight ? "N" : ui.torque ?? torqueUnit(held[effort], servo);
    const spec = schema().drive ?? {};
    const seldom = [["static_friction", "At rest", ""], ["continuous_share", "All the time", ""], ["warm_up", "Warm after", "min"],
      ...(straight ? [] : [["gearbox_steady", "Gearbox holds", "N*m"], ["gearbox_peak", "For a moment", "N*m"]])].filter(([name]) => name in spec);
    const table = !straight && app.has?.("motors")
      ? row("drive.motor", "Motor", `<span class="grow clip">${esc(held.motor ?? "Typed in")}</span>${button("motors", "", "Choose", 'class="btn"')}`) : "";
    const units = straight ? undefined : `<select class="select pf-unit" id="pf-torque-unit" data-act="torque-unit" aria-label="Unit of torque" tabindex="-1">${
      TORQUE_UNITS.map((u) => option(u, shownUnit(u), unit)).join("")}</select>`;
    const given = held[effort] !== undefined;
    return `<div class="pf-part" data-key="motor">${table}${segRow("motor", "Driven by", seg("Motor or servo", "motor",
      [["motor", "Motor"], ["servo", "Servo"]], servo ? "servo" : "motor"))}
      ${quantity(path, straight ? "Stall force" : "Stall torque", unit, { range: true, units, either: "10%", ...list(straight ? "N" : "N*m"),
        under: given ? "" : small("Without it, stalling is not checked") })}
      ${servo && !straight ? quantity("drive.motor_speed", "60\u00b0 takes", SERVO_SPEED, { full: "Time to turn 60\u00b0 with no load" })
        : quantity("drive.motor_speed", "Free speed", straight ? "mm/s" : "rpm", { full: "Speed with no load" })}
      ${servo ? quantity("drive.motor_travel", "Travel", straight ? "mm" : "deg", { full: "How far the servo can go" }) : ""}
      ${group("drive:more", "More about the motor", phrase(seldom.map(([n]) => `drive.${n}`)),
        seldom.map(([name, title, u]) => quantity(`drive.${name}`, title, u, { full: spec[name].label })).join(""), { paths: seldom.map(([n]) => `drive.${n}`) })}</div>`;
  }

  // What the machine is for: the joint that should get somewhere.
  function output() {
    const held = lc().output ?? {};
    const chosen = joint(held.joint);
    const options = joints().filter((j) => !["fixed", "ball", "rides"].includes(j.kind)).map((j) => [j.name, named(j.name)]);
    return `${fault("output")}${select("output.joint", "Should move", options, { blank: "Not said", attrs: 'data-act="output-joint"', full: "The joint whose motion the machine is for" })}
      ${chosen ? quantity("output.travel", "How far", chosen.kind === "prismatic" ? "mm" : "deg", { full: "How far it should move" }) : ""}
      ${why("output")}`;
  }

  // ---------------------------------------------------------------- the room

  function down() {
    const gravity = lc().gravity;
    const d = gravity?.direction;
    const path = "gravity.direction";
    const options = [...DIRECTIONS.map((a) => [a, axisWords(a)]), ["custom", "Own direction"], ["none", "No weight"]];
    const none = gravity === false;
    const current = none ? "none" : d ? axisName(d) ?? "custom" : "";
    const found = none ? { from: "typed", words: "", back: { words: "Back to \u2212Z, assumed" } } : undefined;
    return select(path, "Down is", options, { value: current, found, attrs: 'data-act="down"', full: "Which way is down, along the axes of the design" });
  }

  const ambient = (title) => quantity("duty.ambient", title, "degC", { range: true, full: "Air temperature round the machine" });

  function room() {
    const gravity = lc().gravity;
    const none = gravity === false;
    const own = gravity?.direction && !axisName(gravity.direction);
    return `${ambient("Temperature")}${fault("gravity")}
      ${down()}${own ? triple("gravity.direction", "Along", gravity.direction, "") : ""}
      ${none ? "" : quantity("gravity.strength", "Gravity", "m/s2", { full: "Strength of gravity" })}`;
  }

  // ---------------------------------------------------------------- how long

  function life() {
    const unit = /min/.test(lc().duty?.life ?? "") ? "min" : (ui.lifeUnit ?? "h");
    const units = `<select class="select pf-unit" id="pf-life-unit" data-act="life-unit" aria-label="Unit of running time" tabindex="-1">${
      option("h", "h", unit)}${option("min", "min", unit)}</select>`;
    return quantity("duty.life", "Running time", unit, { units, full: "How long it should run, all runs together" });
  }

  function duty() {
    const held = lc().duty ?? {};
    // Runs with rests between them, where the program can work them out.
    if (!schema().duty?.runs_for) return `${fault("duty")}${life()}`;
    const rests = ui.runs || filled(held.runs_for) || filled(held.rests_for);
    const comes = rests ? runsSaid(held) : "";
    return `${fault("duty")}${life()}
      ${segRow("runs", "It runs", seg("How it runs", "runs", [["all", "All the time"], ["rests", "With rests"]], rests ? "rests" : "all"))}
      ${rests ? `${quantity("duty.runs_for", "Runs for", "s", { missing: !filled(held.runs_for) })}
        ${quantity("duty.rests_for", "Then rests for", "min", { missing: !filled(held.rests_for) })}` : ""}
      ${comes ? `<p class="pf-why" data-key="comes">${esc(comes)}</p>` : ""}`;
  }

  // ---------------------------------------------------------------- loads

  function directionValue(load, i) {
    const d = load.direction;
    if (ui.custom.has(i)) return "custom";
    if (d === "against_motion") return d;
    const v = d?.part ?? d;
    return Array.isArray(v) ? axisName(v) ?? "custom" : "";
  }

  function directionRows(load, i) {
    const path = `load.${i}.direction`;
    const current = directionValue(load, i);
    const onPart = !!load.direction?.part;
    const words = (a) => (onPart || !["-z", "+z"].includes(a) ? `Along ${axisWords(a)}` : `${a === "-z" ? "Down" : "Up"}, ${axisWords(a)}`);
    const options = [["against_motion", "Against the motion"], ...DIRECTIONS.map((a) => [a, words(a)]), ["custom", "Own direction"]];
    const vector = load.direction?.part ?? (Array.isArray(load.direction) ? load.direction : []);
    return `${select(path, "Direction", options, { value: current, attrs: `data-act="direction" data-load="${i}"` })}
      ${standsStill(design(), design()?.motion, load) ? small(STILL_WORDS, "near pf-lone") : ""}
      ${current === "custom" ? triple(onPart ? `${path}.part` : path, "Along", vector, "") : ""}
      ${current && current !== "against_motion" ? `<div class="pf" data-key="${path}-frame"><span></span><label class="check pf-val">
        <input type="checkbox" data-act="frame" data-load="${i}" ${onPart ? "checked" : ""}>Turns with the part</label></div>` : ""}`;
  }

  function load(i) {
    const held = lc().load?.[i] ?? {};
    const p = `load.${i}`;
    const body = bodies().find((b) => b.name === held.body);
    const kind = "moment" in held ? "moment" : "force";
    const at = Array.isArray(held.at) ? "point" : (held.at ?? "");
    const frames = (body?.frames ?? []).map((f) => [f.name, `At ${nice(f.name)}`]);
    return `${fault(p)}${row(`${p}.name`, "Name", `<input class="input" id="pf-${p}.name" data-path="${p}.name" data-text value="${esc(held.name && cap(nice(held.name)))}"
        placeholder="Load ${i + 1}" autocomplete="off" spellcheck="false">`)}
      ${select(`${p}.body`, "Acts on", bodies().map((b) => [b.name, named(b.name)]), { blank: "Choose a part", attrs: 'data-act="load-body"' })}
      ${kind === "moment" && !at ? "" : whereRow(p, i, kind, [...frames, ["point", "A point"]], at)}
      ${at === "point" ? triple(`${p}.at`, "Point", held.at, "mm") : ""}
      ${segRow(`${p}.kind`, "Kind", seg("Force or moment", "load-kind", [["force", "Force"], ["moment", "Moment", "A twisting moment"]], kind, `data-load="${i}"`))}
      ${quantity(`${p}.${kind}`, cap(kind), kind === "force" ? "N" : "N*m", { range: true, either: "20%" })}
      ${directionRows(held, i)}${held.schedule ? courseRow(held, i) : ""}`;
  }

  // Where a force acts can also be clicked on the model.
  function whereRow(p, i, kind, options, value) {
    const path = `${p}.at`;
    const pick = kind === "force" ? button("push", i, icon("target"), `class="btn square pf-pick" ${tip("Click the place in the model")}`) : "";
    return row(path, "Where", `${choice(path, options, { value, attrs: 'data-act="load-at"' })}${pick}`, { hint: question(path) });
  }

  // A load that acts for part of the cycle only: the file says when, and here it can be seen.
  function courseRow(held, i) {
    const points = held.schedule.map(([at, scale]) => [Number(at), Number(scale)]);
    const most = Math.max(...points.map(([, scale]) => Math.abs(scale)), 1);
    const line = points.map(([at, scale]) => `${(100 * at).toFixed(1)},${(23 - (20 * Math.abs(scale)) / most).toFixed(1)}`);
    return `<div class="pf" data-key="load.${i}.schedule"><span class="pf-label">Course</span><div class="pf-val pf-stack">
      <svg class="pf-course" viewBox="0 0 100 24" preserveAspectRatio="none" role="img" aria-label="Changes through the cycle, ${points.length} points"><polyline points="${line.join(" ")}"/></svg>
      <span class="small quiet">${points.length} points over the cycle</span>${button("steady", i, "Let it act all the time", 'class="link small"')}</div></div>`;
  }

  /** All loads as a list, with the two ways to answer: one is added, or nothing pushes on it. */
  function loads(link) {
    const none = !!lc().no_external_load;
    const items = none ? "" : (lc().load ?? []).map((l, i) => link(`load.${i}`, "load", cap(nice(l.name ?? `load ${i + 1}`)), loadWords(l))).join("");
    const wanted = missing.has("load");
    return `${fault("load")}${wanted ? small("Say what pushes on it, or that nothing does", "near pf-lone") : ""}${items}
      ${none ? "" : adding("add-load", "Add a load", `data-path="load" ${wanted ? "data-missing" : ""}`)}
      ${toggle("no_external_load", "Nothing pushes on it", none, 'data-act="none"')}
      ${springs.list()}`;
  }
  const loadWords = (l) => {
    const kind = "moment" in l ? "moment" : "force";
    return [said(l[kind], kind === "force" ? "N" : "N*m", design()), l.body && `on ${nice(l.body)}`].filter(Boolean).join(" ") || "not said yet";
  };

  // ---------------------------------------------------------------- joints, gear pairs, parts

  const allowed = (j) => Object.entries(schema().interfaces ?? {}).filter(([, s]) => s.joints?.includes(j.kind));

  /** The materials by family, those of a kind together. `words` names one. */
  const materials = (words = nice) => (current) => {
    const table = schema().materials ?? [];
    const families = {};
    for (const m of table) (families[m.family] ??= []).push(m.name);
    const strange = current && !table.some((m) => m.name === current) ? option(current, `${cap(words(current))}, not in the table`, current) : "";
    return `${strange}${Object.entries(families).map(([family, names]) => `<optgroup label="${esc(cap(nice(family)))}">
      ${names.map((n) => option(n, cap(words(n)), current)).join("")}</optgroup>`).join("")}`;
  };

  function optionField(path, key, spec, j) {
    const title = SHORT[key] ?? spec.label ?? cap(nice(key));
    const full = spec.label === title ? "" : spec.label;
    let current = getPath(lc(), path);
    if (!spec.choices) {
      return row(path, title, `<input class="input" id="pf-${esc(path)}" data-path="${esc(path)}" data-text value="${esc(current)}"
        placeholder="${esc(spec.default ?? "not given")}" ${needs(path)}>`, { hint: full });
    }
    // Only "yes" changes anything, so this is a switch.
    if (key === "must_hold") return `${toggle(path, "Must hold its place unpowered", current === "yes", 'data-act="hold"')}${fault(path)}`;
    let options = spec.choices.map((c) => [c, WORDS[c] ?? cap(nice(c))]);
    if (key === "pin_fixed_to" && j) {
      options = [["parent", named(j.parent)], ["child", named(j.child)]];
      if (current === j.parent) current = "parent";
      if (current === j.child) current = "child";
    }
    return select(path, title, options, { value: current ?? "", blank: key === "pull" ? "Either way" : "not given", full });
  }

  /**
   * The sizes, materials and choices of a joint, a gear pair or a checked part. What is needed or was
   * drafted stands in front; then the fit, then friction, wear and heat, then the rest.
   */
  function sizeFields(base, kind, spec, roles, names, j = null, given = {}) {
    const [table] = splitPath(base);
    const list = `pf-${base}`;
    const parts = { front: [], fit: [], wear: [], more: [] };
    const paths = { front: [], fit: [], wear: [], more: [] };
    const drafted = (path) => [...(app.state.asks ?? []), ...(app.state.notes ?? [])].some((n) => n.path === path);
    const put = (key, required, html) => {
      const path = `${base}.${key}`;
      const place = FIT.includes(key) ? "fit" : WEAR.includes(key) ? "wear"
        : required || FRONT.includes(key) || drafted(path) ? "front" : "more";
      parts[place].push([key, html]);
      paths[place].push(path);
    };
    for (const [key, dim] of Object.entries(spec.dims ?? {})) {
      const path = `${base}.${key}`;
      const label = dim.label ?? cap(nice(key));
      const single = kind === "link" && key === "d"; // only a round bar has one
      put(key, dim.required, quantity(path, SHORT[key] ?? label, dim.unit ?? "", {
        list: `${list}-${dim.unit ?? ""}`, range: !/^teeth/.test(key), full: label, drawn: j?.measured?.[key],
        ...(key in given ? { given: given[key] ?? "", missing: false, fallback: "from the parts" } : {}),
        fallback: key in given ? "from the parts" : single ? "if it is round" : "not given",
      }));
    }
    for (const role of roles) {
      const title = table === "gear" ? { a: "First gear", b: "Second gear" }[role] : cap(nice(role));
      parts.front.push([role, select(`${base}.${role}`, title, [], { inside: materials(), blank: "Choose a material", full: table === "gear" ? `Material of the ${role === "a" ? "first" : "second"} gear` : `Material of the ${nice(role)}` })]);
      paths.front.push(`${base}.${role}`);
    }
    const played = filled(getPath(lc(), `${base}.clearance`));
    for (const [key, option_] of Object.entries(spec.options ?? {})) {
      // How the clearance was found out is asked once there is one.
      if (key !== "clearance_of" || played || filled(getPath(lc(), `${base}.${key}`))) put(key, option_.required, optionField(`${base}.${key}`, key, option_, j));
    }
    const html = (place, order = []) => [...parts[place]].sort(([a], [b]) => order.indexOf(a) - order.indexOf(b)).map(([, h]) => h).join("");
    const fold = (place, title, text, opts = {}) => (parts[place].length
      ? group(`${table}:${place}`, title, text, `${html(place, { fit: FIT, wear: WEAR }[place])}${opts.under ?? ""}`, { ...opts, paths: paths[place] }) : "");
    const fit = said(getPath(lc(), `${base}.${table === "gear" ? "backlash" : "clearance"}`), "mm", design());
    return `${html("front")}
      ${fold("fit", "Fit", fit || (table === "gear" ? "no backlash" : "no clearance given"), { open: true, under: WHY[kind] ? why(kind) : "" })}
      ${fold("wear", "Friction, wear and heat", phrase(paths.wear, given), { open: !!app.layout?.tall })}
      ${fold("more", "More", phrase(paths.more, given))}
      ${datalists(list, names, Object.values(spec.dims ?? {}).map((d) => d.unit ?? ""))}`;
  }

  function jointFields(j) {
    const base = joinPath(["joint", j.name]);
    const held = lc().joint?.[j.name];
    const spec = schema().interfaces?.[held?.type];
    const kinds = allowed(j);
    if (!kinds.length) return small("This kind of joint cannot be assessed yet", "quiet pf-lone");
    const fixed = j.kind === "fixed";
    const kind = select(`${base}.type`, fixed ? "Held by" : "Kind", kinds.map(([v, s]) => [v, fixed ? { screw: "Screws", press_fit: "A press fit" }[v] ?? s.label : KINDS[v] ?? s.label ?? cap(nice(v))]),
      { value: held?.type ?? "", blank: "Not said", attrs: `data-act="type" data-joint="${esc(j.name)}"`,
        under: spec ? "" : small("Until this is said, the joint is not assessed", "quiet") });
    const standard = `<div class="pf-add" data-key="standard">${held?.standard ? `<span class="small quiet">From the parts table: ${esc(held.standard)}</span>` : ""}
      <button type="button" class="btn plain" data-do="stdparts">${icon("part")}Standard parts</button></div>`;
    return `${fault(base)}${kind}${standard}${spec ? sizeFields(base, held.type, spec, spec.roles ?? [], [j.parent, j.child], j) : ""}`;
  }

  function gearFields(name) {
    const base = joinPath(["gear", name]);
    const held = lc().gear[name];
    const turning = joints().filter((j) => (MOVABLE.includes(j.kind) && j.kind !== "prismatic") || [held.joint_a, held.joint_b].includes(j.name))
      .map((j) => [j.name, `${named(j.name)}, ${nice(j.child)}`]);
    const ends = ["a", "b"].map((side) => {
      const which = side === "a" ? "first" : "second";
      const gears = gearsOn(design(), held[`joint_${side}`]);
      const one = gears.length > 1 ? select(`${base}.part_${side}`, `${cap(which)} is`, gears.map((b) => [b.name, named(b.name)])) : "";
      return `${select(`${base}.joint_${side}`, `${cap(which)} turns at`, turning, { full: `The joint that the ${which} gear turns with` })}${one}`;
    }).join("");
    const toothed = bodies().filter(isToothed).map((b) => b.name);
    // What the toothed parts say need not be typed again.
    return `${fault(base)}${ends}${sizeFields(base, "gear", schema().gears ?? {}, ["a", "b"], toothed, null, gearSizes(design(), held, name))}`;
  }

  /** How a part is checked for strength: as a bar, as a shaft, or not at all. */
  function strength(name) {
    const base = joinPath(["part", name]);
    const held = lc().part?.[name] ?? {};
    const spec = schema().members?.[held.type];
    const kinds = Object.entries(schema().members ?? {});
    if (!kinds.length) return "";
    const touching = joints().filter((j) => j.parent === name || j.child === name).map((j) => [j.name, named(j.name)]);
    const body = `${fault(base)}${select(`${base}.type`, "Checked as", kinds.map(([k, s]) => [k, KINDS[k] ?? s.label]),
      { value: held.type ?? "", blank: "Not checked", attrs: `data-act="check" data-part="${esc(name)}"` })}
      ${spec ? `${select(`${base}.from`, "From", touching, { full: "Joint at one end" })}${select(`${base}.to`, "To", touching, { full: "Joint at the other end" })}
        ${sizeFields(base, held.type, spec, [], [name])}` : ""}`;
    const paths = ["type", "from", "to", ...Object.keys(spec?.dims ?? {}), ...Object.keys(spec?.options ?? {})].map((k) => `${base}.${k}`);
    return group("body:strength", "Strength", held.type ? `as a ${(KINDS[held.type] ?? held.type).toLowerCase()}` : "not checked", body, { open: true, paths });
  }

  // ---------------------------------------------------------------- each drawing

  /** Work out what is missing and wrong, before the fields of a page are drawn. Returns the counts. */
  function begin() {
    faults = new Map();
    // What was refused when the motion was drawn counts until the setup changes.
    for (const text of [...(app.state.problems ?? []), ...ui.moving]) {
      // A file that was not used says nothing about the fields as they are now.
      const path = text.includes("was not used:") ? null : linkProblem(text);
      if (path) faults.set(path, [...(faults.get(path) ?? []), text]);
    }
    for (const { path, text } of impossible(lc(), schema())) if (!faults.has(path)) faults.set(path, [text]);
    // The server's words for a range here do not say that the range is what is wrong.
    if (faults.has("drive.speed") && isSpread(lc().drive?.speed)) {
      faults.set("drive.speed", ["The speed takes one value, without a range or a spread"]);
    }
    if (isSpread(lc().duty?.life)) faults.set("duty.life", ["The running time takes one value, without a range or a spread"]);
    missing = new Set(progress(app.state.asks, lc(), schema(), sweeping(), design()).open);
    wrong = new Set(faults.keys());
    // An empty field is needed, not wrong; a word where a number belongs is to be corrected.
    for (const path of missing) {
      const value = path === "load" ? undefined : getPath(lc(), path);
      if (!filled(value)) {
        wrong.delete(path);
        faults.delete(path);
      } else if (!Array.isArray(value)) wrong.add(path);
    }
    return { missing: [...missing].filter((p) => !wrong.has(p)), wrong: [...wrong] };
  }

  // ---------------------------------------------------------------- actions

  const setLoads = (list) => set("load", list.length ? list : undefined);
  const editLoad = (i, change) => setLoads((lc().load ?? []).map((l, k) => (k === i ? change(l) : l)));
  const loadIndex = (path) => Number(splitPath(path)[1]);

  function chooseType(name, type) {
    const spec = schema().interfaces[type];
    const old = lc().joint?.[name] ?? {};
    const keep = new Set([...Object.keys(spec?.dims ?? {}), ...Object.keys(spec?.options ?? {}), ...(spec?.roles ?? [])]);
    const kept = Object.entries(old).filter(([k]) => keep.has(k));
    set(joinPath(["joint", name]), spec ? { type, ...Object.fromEntries(kept) } : undefined);
  }

  /** Start or stop checking a part. Its mass, material and print direction are not about that. */
  function check(name, type) {
    const own = ["mass", "com", "inertia", "material", "layers"];
    const held = lc().part?.[name] ?? {};
    const spec = schema().members?.[type];
    const keep = new Set([...own, ...(spec ? ["from", "to", ...Object.keys(spec.dims), ...Object.keys(spec.options)] : [])]);
    const rest = Object.fromEntries(Object.entries(held).filter(([k]) => keep.has(k)));
    if (spec) {
      rest.type = type;
      // A part with two joints leaves no choice of its ends.
      const ends = joints().filter((j) => j.kind !== "fixed" && (j.parent === name || j.child === name)).map((j) => j.name);
      if (ends.length === 2) [rest.from, rest.to] = [rest.from ?? ends[0], rest.to ?? ends[1]];
    }
    set(joinPath(["part", name]), Object.keys(rest).length ? rest : undefined);
  }

  function driveJoint(name) {
    const straight = joint(name)?.kind === "prismatic";
    const was = joint(lc().drive?.joint);
    const places = [];
    // Speeds and efforts of a turning joint mean nothing on a sliding one, nor a point on another part.
    const gone = was && straight !== (was.kind === "prismatic") ? ["speed", "sweep", "motor_torque", "motor_force", "motor_speed", "motor_travel"] : [];
    for (const key of [...gone, ...(was?.name !== name ? ["at"] : [])]) {
      if (lc().drive?.[key] !== undefined) places.push({ path: ["drive", key], value: undefined });
    }
    if (!places.length) return set("drive.joint", name || undefined);
    ui.edited.add("drive.joint");
    app.change([{ path: ["drive", "joint"], value: name || undefined }, ...places], name ? `${named(name)} driven` : "Nothing driven", "drive.joint");
    draw();
  }

  /** Several values of one table as one step. Those that are undefined are taken out. */
  function setAll(table, values, label) {
    const places = Object.entries(values).filter(([k, v]) => JSON.stringify(lc()[table]?.[k]) !== JSON.stringify(v)).map(([k, value]) => ({ path: [table, k], value }));
    if (places.length) app.change(places, label, table);
    draw();
  }

  function direct(i, choose) {
    ui.custom.delete(i);
    editLoad(i, ({ direction, ...rest }) => {
      const onPart = !!direction?.part;
      const vector = direction?.part ?? (Array.isArray(direction) ? direction : null);
      return { ...rest, direction: choose(vector, onPart) };
    });
  }

  const clicks = {
    motors: () => app.do("motors"),
    back: (el) => back(el.dataset.value),
    motor: (el) => {
      const held = lc().drive ?? {};
      ui.motor = el.dataset.value;
      ui.travel = held.motor_travel ?? ui.travel; // kept for the way back
      set("drive", asMotor(held, ui.motor, !slides(), ui.travel));
    },
    // Asked a second time, the stage drops the question and calls the first `done`.
    pick: () => {
      ui.pick = true;
      app.emit("pick", {
        want: "joint",
        done: (ref) => {
          ui.pick = false;
          if (ref && MOVABLE.includes(joint(ref.name)?.kind)) driveJoint(ref.name);
          draw();
        },
      });
    },
    mode: (el) => {
      ui.sweep = el.dataset.value === "sweep";
      setAll("drive", ui.sweep ? { speed: undefined } : { sweep: undefined, stroke_time: undefined }, ui.sweep ? "Back and forth" : "One way");
    },
    runs: (el) => {
      ui.runs = el.dataset.value === "rests";
      if (!ui.runs) setAll("duty", { runs_for: undefined, rests_for: undefined }, "Runs all the time");
    },
    "load-kind": (el) => editLoad(Number(el.dataset.load), (held) =>
      switchKind(held, el.dataset.value, (ui.kinds[held.name ?? el.dataset.load] ??= {}))),
    range: (el) => {
      const path = el.dataset.value;
      if (!ui.ranges.delete(path)) ui.ranges.add(path);
    },
    steady: (el) => editLoad(Number(el.dataset.value), ({ schedule, ...rest }) => rest),
    "add-load": () => app.do("load"),
    push: (el) => app.emit("push", { index: Number(el.dataset.value) }),
  };

  const changes = {
    "torque-unit": (el) => {
      ui.torque = el.value;
      const stored = lc().drive?.motor_torque;
      if (stored !== undefined) set("drive.motor_torque", retorqued(stored, ui.torque));
    },
    "life-unit": (el) => {
      ui.lifeUnit = el.value;
      const read = parseQuantity(lc().duty?.life, "h");
      // The number stays as typed and takes the newly chosen unit.
      if (read.kind === "number") set("duty.life", `${parseFloat(lc().duty.life)} ${ui.lifeUnit}`);
    },
    "drive-joint": (el) => driveJoint(el.value),
    "push-at": (el) => set("drive.at", el.value === "point" ? ["0 mm", "0 mm", "0 mm"] : el.value || undefined),
    "output-joint": (el) => {
      const was = joint(lc().output?.joint)?.kind === "prismatic";
      // A travel in degrees means nothing on a slide.
      const travel = joint(el.value) && was === (joint(el.value).kind === "prismatic") ? lc().output?.travel : undefined;
      set("output", el.value ? { joint: el.value, ...(travel === undefined ? {} : { travel }) } : undefined);
    },
    down: (el) => {
      // What was said before the weight was taken away comes back with it.
      const held = lc().gravity || (lc().gravity === false && ui.gravity) || {};
      const custom = el.value === "custom";
      if (el.value === "none") {
        ui.gravity = lc().gravity;
        set("gravity", false);
      } else if (!el.value) set("gravity", undefined);
      // An own direction starts a little off the axis it had, or it would be read as that axis.
      else set("gravity", { ...held, direction: custom ? (held.direction ?? [0, 0, -1]).map((x, k) => (k === 0 && !Number(x) ? 0.1 : Number(x))) : axisVector(el.value) });
    },
    direction: (el) => {
      const i = Number(el.dataset.load);
      const value = el.value;
      direct(i, (vector, onPart) => {
        if (!value || value === "against_motion") return value || undefined;
        const v = value === "custom" ? vector ?? [0, 0, -1] : axisVector(value);
        return onPart ? { part: v } : v;
      });
      if (value === "custom") ui.custom.add(i);
    },
    type: (el) => chooseType(el.dataset.joint, el.value),
    check: (el) => check(el.dataset.part, el.value),
    hold: (el) => set(el.dataset.path, el.checked ? "yes" : undefined),
    frame: (el) => {
      const i = Number(el.dataset.load);
      const custom = directionValue(lc().load[i], i) === "custom";
      direct(i, (vector) => (el.checked ? { part: vector } : vector));
      if (custom) ui.custom.add(i);
    },
    none: (el) => {
      if (el.checked) ui.loads = lc().load ?? null;
      const list = el.checked ? undefined : ui.loads ?? undefined;
      app.change([{ path: ["load"], value: list }, { path: ["no_external_load"], value: el.checked || undefined }],
        el.checked ? "Nothing pushes on it" : "Loads are back");
    },
    // Frames belong to one part, so a new part starts again at its origin.
    "load-body": (el) => editLoad(loadIndex(el.dataset.path), ({ at, ...rest }) => ({ ...rest, body: el.value || undefined })),
    "load-at": (el) => editLoad(loadIndex(el.dataset.path), ({ at, ...rest }) => {
      if (el.value === "point") return { ...rest, at: ["0 mm", "0 mm", "0 mm"] };
      return el.value ? { ...rest, at: el.value } : rest;
    }),
  };

  function write(path, value) {
    if (springs.write(path, value)) return;
    if (!path.startsWith("load.")) return set(path, value);
    const [, i, ...rest] = splitPath(path);
    ui.edited.add(path);
    setLoads(setPath(lc().load, joinPath([i, ...rest]), value));
  }

  function commit(el) {
    const path = el.dataset.path;
    // A strength alone is refused: without a direction the usual one is written with it.
    if (path === "gravity.strength" && !lc().gravity?.direction && el.value.trim()) set("gravity.direction", [0, 0, -1]);
    const unit = el.dataset.unit;
    let value = el.value.trim() || undefined;
    if (unit !== undefined) value = storedText(el.value, unit);
    // Vector parts are plain numbers in a list.
    if (value !== undefined && unit === "" && el.dataset.bare !== undefined && !Number.isNaN(Number(value))) value = Number(value);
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
    write(path, keepBound(getPath(lc(), path), value));
  }

  function bound(el) {
    const { of: path, bound: side, unit } = el.dataset;
    const stored = getPath(lc(), path);
    const range = typeof stored === "object" && stored ? { ...stored } : { value: stored ?? storedText(usual(app.state, path)?.used, unit) };
    if (!range.value) return;
    range[side] = storedText(el.value, unit);
    for (const key of ["low", "high"]) if (range[key] === undefined) delete range[key];
    write(path, range.low ?? range.high ? range : range.value);
  }

  const springs = springFields({ select, quantity, triple, group, fault }, app);
  Object.assign(clicks, springs.clicks);
  Object.assign(changes, springs.changes);

  root.addEventListener("click", (event) => {
    const summary = event.target.closest("summary[data-open]");
    if (summary) {
      // The fold is drawn from here, so that a redraw cannot shut what was just opened.
      event.preventDefault();
      ui.open[summary.dataset.open] = !summary.parentElement.open;
      return draw();
    }
    const el = event.target.closest("button[data-act]");
    if (!el || el.disabled || !clicks[el.dataset.act]) return;
    clicks[el.dataset.act](el);
    draw();
  });
  const numbers = numberFields(root, (el) => {
    if (size(el)) return;
    if (el.dataset.bound) bound(el);
    else commit(el);
    draw(true);
  }, () => draw());
  root.addEventListener("change", (event) => {
    const el = event.target;
    if (el.dataset.number !== undefined) return; // number-field.js takes these
    if (changes[el.dataset.act]) changes[el.dataset.act](el);
    else if (el.dataset.path) commit(el);
    else return;
    draw();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key !== "Backspace" || !event.altKey) return;
    const undo = event.target.closest(".field, .pick")?.querySelector(".from.back");
    if (!undo) return;
    event.preventDefault();
    event.stopPropagation();
    const at = event.target.id;
    undo.click();
    // What is shown now is what the field holds, for Escape and for the next change.
    setTimeout(() => {
      const el = document.getElementById(at);
      if (el?.dataset.full !== undefined && document.activeElement === el) el.value = el.dataset.full;
    });
  });

  return {
    ui, numbers, begin, clicks, changes, row, fact, quantity, select, choice, group, mark, small, materials, option, tip, fault,
    drive, output, load, loads, loadWords, duty, life, room, ambient, down, joint: jointFields, gear: gearFields, strength,
    belt: (name) => beltFields({ select, quantity, fault, small }, lc(), schema(), joints(), name),
    sweeping, allowed, check, driveJoint, setLoads,
    /** What was chosen here and not yet written would hide what the setup says now. */
    forget() {
      Object.assign(ui, { sweep: null, ends: null, motor: null, torque: null, runs: false });
      ui.custom.clear();
    },
    /** Another design. */
    restart() {
      Object.assign(ui, fresh());
      numbers.clear();
    },
  };
}
