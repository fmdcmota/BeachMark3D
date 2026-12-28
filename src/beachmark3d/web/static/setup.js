// The test setup panel, built from app.state.schema and editing app.state.loadcase.

import { morph, reveal } from "./dom.js";
import { icon } from "./icons.js";
import { open as chooseMotor } from "./motors.js";
import { numberFields } from "./number-field.js";
import {
  KINDS, display, driveSummary, dutySummary, runsSaid, gearSizes, gearsOn, getPath, isSweep, isToothed, joinPath,
  linkProblem, loadSummary, parseQuantity, problemText, progress, resolveRef, setPath, shownText,
  splitPath, storedText, unitDims, isSpread, keepBound, switchKind,
  SERVO_SPEED, TORQUE_UNITS, asMotor, gravitySummary, isServo, retorqued, torqueUnit,
} from "./setup-fields.js";
import { cap, esc, nice, unit as shownUnit } from "./text.js";
import { sizeName } from "./tree.js";
import { fieldName } from "./words.js";

export * from "./setup-fields.js";
export { fieldName, problemList } from "./words.js";

const FROM = { design: "from the design", measured: "measured", guess: "guess, check it" };
// Sizes that a check takes from the material table when they are left blank.
const TABLED = ["friction", "wear_rate"];
const MOVABLE = ["revolute", "cylindrical", "prismatic"];
const JOINT_ICONS = { revolute: "turn", prismatic: "slide", cylindrical: "turn-slide", fixed: "fixed" };
const AXES = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
const DIRECTIONS = ["+x", "-x", "+y", "-y", "+z", "-z"];
const minus = (axis) => axis.replace("-", "\u2212");

const axisName = (v) => {
  const i = v.findIndex((x) => Number(x) !== 0);
  if (i < 0 || v.some((x, k) => k !== i && Number(x) !== 0) || Math.abs(v[i]) !== 1) return null;
  return `${Number(v[i]) < 0 ? "-" : "+"}${"xyz"[i]}`;
};
const axisVector = (name) => AXES[name[1]].map((x) => (name[0] === "-" && x ? -x : x));
const sameDims = (a, b) => a && b && a.every((e, i) => e === b[i]);
const within = (path, key) => path === key || path.startsWith(`${key}.`);
const filled = (v) => v !== undefined && v !== null && v !== "";
const named = (name) => (name === "world" ? "Ground" : cap(nice(name)));
const mentioned = (name) => (name === "world" ? "the ground" : nice(name));

export function mount(root, app) {
  const fresh = () => ({ open: {}, edited: new Set(), sweep: null, custom: new Set(), loads: null,
    ends: null, ranges: new Set(), lifeUnit: null, flash: new Set(), kinds: {},
    moving: [], runs: false, motor: null, torque: null, travel: undefined, gravity: undefined });
  const ui = { ...fresh(), design: null, pick: false, hovered: null };
  let pending = null;
  let missing = new Set(); // paths still to be answered, as of this drawing
  let wrong = new Set(); // paths with a value that cannot be used
  let faults = new Map(); // path -> problem sentences not yet placed at a field
  root.classList.add("su");

  const lc = () => app.state.loadcase ?? {};
  const schema = () => app.state.schema ?? {};
  const design = () => app.state.design;
  const joints = () => design()?.joints ?? [];
  const bodies = () => design()?.bodies ?? [];
  const joint = (name) => joints().find((j) => j.name === name);
  const sweeping = () => (isSweep(lc().drive) ? true : (ui.sweep ?? false));

  const later = () => {
    pending ??= setTimeout(render);
  };

  function set(path, value) {
    // The same value again would be a step of its own to undo.
    if (JSON.stringify(getPath(lc(), path)) === JSON.stringify(value)) return;
    ui.edited.add(path);
    app.setLoadcase(path, value);
    later();
  }

  // ---- Pieces ----

  const note = (path) =>
    ui.edited.has(path) || app.state.typed?.has(path) ? null : (app.state.notes ?? []).find((n) => n.path === path);
  const question = (path) =>
    missing.has(path) ? (app.state.asks ?? []).find((a) => a.path === path)?.question ?? "" : "";
  const small = (text, cls = "quiet") => `<span class="su-note ${cls}">${esc(text)}</span>`;
  const button = (act, value, html, attrs = "") =>
    `<button type="button" data-act="${act}" data-value="${esc(value)}" data-key="${esc(`${act}-${value}`)}" ${attrs}>${html}</button>`;
  const tip = (words) => `aria-label="${esc(words)}" data-tip="${esc(words)}"`;

  /** The problems that name this path, as text under its field, less what `said` already says. */
  function fault(path, said = "") {
    const found = faults.get(path) ?? [];
    faults.delete(path);
    return [...new Set(found.map((text) => problemText(text, sweeping())))].filter((text) => text !== said).map((text) => small(text, "su-error")).join("");
  }

  // Where the value comes from, and what the question says beyond the label.
  function source(path, quietToo = true) {
    const n = note(path);
    if (n?.from === "guess") {
      return `${small(FROM.guess, "su-guess")}${n.why ? small(n.why, "quiet su-why") : ""}`;
    }
    const more = question(path).replace(/^[^?]*\??/, "").trim();
    return `${n && quietToo && FROM[n.from] ? small(FROM[n.from]) : ""}${more ? small(more) : ""}`;
  }

  // One line: the label at the left, the control and what is said about it at the right.
  function row(path, title, control, { under = source(path, false), scrub = false, said = "" } = {}) {
    const hint = question(path);
    return `<div class="su-row" data-key="${esc(path)}">
      <label for="su-${esc(path)}" ${scrub ? "data-scrub" : ""} ${hint ? `data-tip="${esc(hint)}"` : ""}>${esc(title)}</label>
      <div class="su-val">${control}${fault(path, said)}${under}</div></div>`;
  }

  /** Attributes of the control that answers `path`. */
  const needs = (path, wanted = missing.has(path)) =>
    wanted ? 'aria-required="true" data-missing' : "";

  /** The well with a number in it, or a reference to a size of the design. */
  function well(path, unit, stored, opts = {}) {
    const shown = display(stored, unit, design());
    const read = parseQuantity(shown.full, unit);
    const lost = read.kind === "ref" && !resolveRef(design(), read.ref);
    const bad = read.kind === "bad" || lost;
    if (bad) wrong.add(path);
    const wanted = !shown.full && (opts.missing ?? missing.has(path));
    const u = shown.unit === SERVO_SPEED ? "s/60\u00b0" : shownUnit(shown.unit);
    // A blank field shows the value the test will use as if it were written there.
    const used = !shown.full && !wanted && filled(opts.used) ? shownText(opts.used, unit).text : "";
    const range = opts.range
      ? button("range", path, "±", `class="su-range" aria-expanded="${ui.ranges.has(path)}" ${tip("Give a range")}`) : "";
    const id = `su-${path}`;
    return {
      shown, read, lost, used, unit: u,
      html: `<span class="field ${ui.flash.has(path) ? "su-flash" : ""}" data-key="well-${esc(path)}">
        ${opts.prefix ? `<span class="su-axis">${esc(opts.prefix)}</span>` : ""}${range}
        <input id="${esc(id)}" data-path="${esc(path)}" ${numbers.attrs(id, unit, bad || faults.has(path))} ${opts.bare ? "data-bare" : ""}
          ${opts.list ? `list="${esc(opts.list)}"` : ""} ${opts.label ? `aria-label="${esc(opts.label)}"` : ""}
          autocomplete="off" spellcheck="false" inputmode="text" value="${esc(shown.rest)}" data-full="${esc(shown.full)}"
          placeholder="${esc(wanted ? "Needed" : used || (opts.fallback ?? ""))}" ${needs(path, wanted)}
          ${used ? 'class="su-used"' : ""} ${shown.ref ? "data-ref" : ""}>
        ${opts.units ? opts.units : opts.prefix || opts.bare && !u ? "" : `<span class="unit">${esc(u)}</span>`}</span>`,
    };
  }

  function quantity(path, title, unit = "", opts = {}) {
    const stored = getPath(lc(), path) ?? opts.value;
    const { shown, read, lost, used, unit: u, html } = well(path, unit, stored, opts);
    const message = read.kind === "bad" ? read.message : "";
    let under = numbers.line(`su-${path}`, message);
    const spread = shown.spread || (used ? opts.spread : "");
    const range = spread ? `${spread}${u && u !== "°" ? ` ${u}` : u}` : "";
    const how = [used && (opts.how ?? "assumed"), range].filter(Boolean).join(", ");
    if (how) under += small(how);
    if (shown.ref) {
      const body = bodies().find((b) => shown.ref.startsWith(`${b.name}.`)).name;
      under += small(`from the design: ${sizeName(app, body, shown.ref.slice(body.length + 1))}`);
    } else if (lost) under += small(`No size called ${read.ref} in the design`, "su-error");
    else under += `${source(path)}${opts.note ?? ""}`;
    const bounds = opts.range && ui.ranges.has(path) ? boundsRow(path, unit, stored) : "";
    return row(path, title, html, { under, said: message, scrub: !shown.ref && !shown.spread && !!shown.rest }) + bounds;
  }

  // The least and the most a value may be, for those who do not write "25 (15 to 35)".
  function boundsRow(path, unit, stored) {
    const ends = ["low", "high"].map((side) => {
      const value = typeof stored === "object" ? stored?.[side] : undefined;
      const id = `su-${path}-${side}`;
      return `<span class="field"><span class="su-axis">${side === "low" ? "min" : "max"}</span>
        <input id="${esc(id)}" data-bound="${side}" data-of="${esc(path)}" ${numbers.attrs(id, unit)} autocomplete="off"
          aria-label="${side === "low" ? "Least" : "Most"}" value="${esc(shownText(value, unit).text)}">
        <span class="unit">${esc(shownUnit(unit))}</span></span>`;
    }).join("");
    const said = ["low", "high"].map((side) => numbers.line(`su-${path}-${side}`)).join("");
    return `<div class="su-row" data-key="${esc(`bounds-${path}`)}"><span></span>
      <div class="su-val"><div class="su-two">${ends}</div>${said}</div></div>`;
  }

  // Three numbers of a point or a direction, side by side.
  function triple(path, title, values, unit) {
    let said = "";
    const wells = [..."xyz"].map((axis, k) => {
      const out = well(`${path}.${k}`, unit, String(values[k] ?? ""),
        { bare: true, prefix: axis, label: `${title} ${axis}` });
      said += numbers.line(`su-${path}.${k}`, out.read.message);
      return out.html;
    }).join("");
    const errors = [0, 1, 2].map((k) => fault(`${path}.${k}`)).join("");
    return `<div class="su-row" data-key="${esc(path)}"><span class="su-label">${esc(title)}${unit ? `, ${esc(unit)}` : ""}</span>
      <div class="su-val"><div class="su-three">${wells}</div>${said}${errors}</div></div>`;
  }

  /** A few choices side by side. A second press of an optional one takes it back. */
  function seg(name, act, items, current, attrs = "") {
    const buttons = items.map(([v, text, words]) => button(act, v, text,
      `aria-pressed="${v === current}" ${words ? tip(words) : ""} ${attrs}`)).join("");
    return `<div class="seg" role="group" aria-label="${esc(name)}">${buttons}</div>`;
  }

  const option = (value, text, current) =>
    `<option value="${esc(value)}" ${value === current ? "selected" : ""}>${esc(text)}</option>`;

  function choice(path, options, current, blank = "Choose", attrs = "") {
    const value = current ?? "";
    const known = !value || options.some(([v]) => v === value);
    const all = [["", missing.has(path) ? "Needed" : blank], ...options,
      ...(known ? [] : [[value, value]])];
    return `<select class="select ${missing.has(path) && !value ? "near" : ""} ${ui.flash.has(path) ? "su-flash" : ""}"
      id="su-${esc(path)}" data-path="${esc(path)}" ${attrs} ${needs(path)} ${faults.has(path) ? 'aria-invalid="true"' : ""}>
      ${all.map(([v, t]) => option(v, t, value)).join("")}</select>`;
  }

  const select = (path, title, options, current, blank, act = "") =>
    row(path, title, choice(path, options, current, blank, act ? `data-act="${act}"` : ""));

  const toggle = (path, title, on, attrs) => `<label class="su-toggle" data-key="${esc(path)}">
    <span>${esc(title)}</span><input type="checkbox" role="switch" class="switch" data-path="${esc(path)}" ${attrs}
    ${on ? "checked" : ""}></label>`;

  const adding = (act, text, attrs = "") =>
    `<button type="button" class="btn plain su-adding" data-act="${act}" ${attrs}>${icon("plus")}${esc(text)}</button>`;

  const remove = (act, value, words) =>
    button(act, value, icon("close"), `class="btn square su-remove" ${tip(words)}`);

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

  /** How much of what lies under `key` is still open, and how much is not readable. */
  function count(key) {
    const bad = [...wrong].filter((p) => within(p, key));
    const needed = [...missing].filter((p) => within(p, key) && !wrong.has(p));
    return (needed.length ? `<span class="near">${needed.length} needed</span>` : "") +
      (bad.length ? `<span class="fails">${bad.length} to correct</span>` : "");
  }

  // A group or a fold in it: the heading says what is set while it is closed.
  function folding({ key, cls, image, title, summary, body, open, attrs = "" }) {
    ui.open[key] ??= open;
    return `<details class="${cls}" data-key="${esc(key)}" data-card="${esc(key)}" ${ui.open[key] ? "open" : ""} ${attrs}>
      <summary data-open="${esc(key)}" class="${ui.flash.has(key) ? "su-flash" : ""}">${icon(image)}<span class="su-title clip" title="${esc(title)}">${esc(title)}</span>
      <span class="su-sum clip quiet">${esc(summary)}</span>${count(key)}</summary>
      <div class="su-body">${body}</div></details>`;
  }

  function group(key, image, title, summary, content, open = false) {
    const body = `${fault(key)}${content}`; // a problem with the table as a whole
    const unanswered = [...missing, ...wrong].some((p) => within(p, key));
    return folding({ key, cls: "group", image, title, summary, body, open: open || unanswered });
  }

  // ---- What drives it ----

  function driveGroup() {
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
    const pick = button("pick", "", icon("target"),
      `class="btn square su-pick-button" aria-pressed="${ui.pick}" ${tip("Pick the joint in the model")}`);
    return group("drive", "motor", "Drive", driveSummary(drive, design()), `
      ${row("drive.joint", "Driven joint", `<span class="su-pick">${choice("drive.joint",
        movable.map((j) => [j.name, `${named(j.name)}${j.kind === "prismatic" ? " (slides)" : ""}`]),
        drive.joint, "Choose a joint", 'data-act="drive-joint"')}${pick}</span>`)}
      <div class="su-wide" data-key="mode">${seg("How it moves", "mode",
        [["speed", slides ? "Runs one way" : "Turns"], ["sweep", "Back and forth"]],
        sweep ? "sweep" : "speed")}</div>
      ${motion}
      ${motorRows(drive, chosen, effortKey, list)}
      ${datalists("su-drive", names, [speed, "s", slides ? "N" : "N*m"])}`, true);
  }

  const servoNow = (drive, chosen) => (ui.motor ? ui.motor === "servo" : isServo(drive, chosen));

  // What the data sheet of a motor or a servo says; what few sheets say is folded away.
  function motorRows(drive, chosen, effortKey, list) {
    const slides = effortKey === "motor_force";
    const turns = !slides;
    const servo = servoNow(drive, chosen);
    const path = `drive.${effortKey}`;
    const unit = slides ? "N" : ui.torque ?? torqueUnit(drive[effortKey], servo);
    const spec = schema().drive ?? {};
    const seldom = [["static_friction", ""], ["continuous_share", ""], ["warm_up", "min"]];
    const key = "more.drive";
    const set = seldom.filter(([name]) => drive[name] !== undefined).length;
    const units = turns ? `<select class="select su-unit" id="su-torque-unit" data-act="torque-unit" aria-label="Unit of torque">${
      TORQUE_UNITS.map((u) => option(u, shownUnit(u), unit)).join("")}</select>` : "";
    const picked = !turns ? "" : row("drive.motor", "Motor", `<span class="su-pick"><span class="grow">${
      esc(drive.motor ?? "Typed in")}</span>${button("choose-motor", "", "Choose", 'class="btn"')}</span>`);
    return `${picked}<div class="su-wide su-motor" data-key="motor">${seg("Motor or servo", "motor",
        [["motor", "Motor"], ["servo", "Servo"]], servo ? "servo" : "motor")}</div>
      ${quantity(path, slides ? "Stall force" : "Stall torque", unit, {
        fallback: "not given", range: true, units, ...list(slides ? "N" : "N*m"),
        note: drive[effortKey] === undefined ? small("Without it, stalling is not checked") : "" })}
      ${!turns ? quantity("drive.motor_speed", "Speed, no load", "mm/s", { fallback: "not given" })
        : servo ? quantity("drive.motor_speed", "Time to turn 60\u00b0", SERVO_SPEED, { fallback: "not given" })
          : quantity("drive.motor_speed", "Speed, no load", "rpm", { fallback: "not given" })}
      ${servo ? quantity("drive.motor_travel", "Travel", slides ? "mm" : "deg", { fallback: "not given" }) : ""}
      <details class="su-more" data-key="${key}" ${ui.open[key] ? "open" : ""}>
        <summary data-open="${key}" class="${ui.flash.has(key) ? "su-flash" : ""}">${icon("chevron")}More${
          set ? `<span class="quiet">${set} set</span>` : ""}</summary>
        <div class="su-body">${seldom.map(([name, u]) => quantity(`drive.${name}`, spec[name]?.label ?? cap(nice(name)), u,
          { used: spec[name]?.default })).join("")}</div></details>`;
  }

  // ---- Which way is down ----

  function gravityGroup() {
    const gravity = lc().gravity;
    const none = gravity === false;
    const d = gravity?.direction;
    const current = d ? axisName(d) ?? "custom" : "";
    const axes = seg("Which way is down", "down", DIRECTIONS.map((a) => [a, minus(a.toUpperCase()),
      `Down is ${minus(a.toUpperCase())} of the design`]), current);
    const path = "gravity.direction";
    const body = none ? "" : `${row(path, "Down", `<div class="su-axes" id="su-${path}" data-path="${path}">${axes}</div>`,
        { under: d ? "" : small("Not given: \u2212Z is assumed", "su-guess") })}
      ${current === "custom" ? triple(path, "Vector", d, "") : ""}
      ${quantity("gravity.strength", "Strength", "m/s2", { used: schema().gravity?.strength?.default })}`;
    return group("gravity", "load", "Gravity", gravitySummary(gravity),
      `${body}${toggle("gravity", "No weight", none, 'data-act="weightless"')}`);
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

  function directionRows(load, i) {
    const path = `load.${i}.direction`;
    const current = directionValue(load, i);
    const onPart = !!load.direction?.part;
    const custom = current === "custom";
    const axis = custom || current === "against_motion" ? "" : current.slice(-2);
    const axes = seg("Axis", "axis", DIRECTIONS.map((a) => [a, minus(a.toUpperCase()),
      a === "+z" && !onPart ? "Up (+Z)" : a === "-z" && !onPart ? "Down (\u2212Z)" : `Along ${minus(a.toUpperCase())}`]),
      axis, `data-load="${i}"`);
    const other = seg("Other direction", "direction",
      [["against_motion", "Against motion"], ["custom", "Free"]], current, `data-load="${i}"`);
    const vector = load.direction?.part ?? (Array.isArray(load.direction) ? load.direction : []);
    const wanted = missing.has(path);
    return `${row(path, "Direction", `<div class="su-axes ${wanted ? "wanted" : ""}" id="su-${path}" data-path="${path}"
        ${needs(path)}>${axes}${other}</div>`, { under: `${wanted ? small("Needed", "su-guess") : ""}${source(path, false)}` })}
      ${axis || custom ? `<div class="su-row" data-key="${path}-frame"><span></span><label class="check">
        <input type="checkbox" data-act="frame" data-load="${i}" ${onPart ? "checked" : ""}>Turns with the part</label></div>` : ""}
      ${custom ? triple(onPart ? `${path}.part` : path, "Vector", vector, "") : ""}`;
  }

  function loadItem(load, i) {
    const p = `load.${i}`;
    const body = bodies().find((b) => b.name === load.body);
    const kind = "moment" in load ? "moment" : "force";
    const at = Array.isArray(load.at) ? "point" : (load.at ?? "");
    const frames = (body?.frames ?? []).map((f) => [f.name, `At ${nice(f.name)}`]);
    const title = cap(load.name ?? `load ${i + 1}`);
    return `<div class="su-item" data-key="${p}" data-card="${p}">
      <div class="su-head">
        <input class="su-name" id="su-${p}.name" data-path="${p}.name" data-text value="${esc(load.name && cap(load.name))}"
          placeholder="Load ${i + 1}" aria-label="Name of load ${i + 1}" title="${esc(title)}" autocomplete="off" spellcheck="false">
        ${remove("remove-load", i, `Remove ${title}`)}</div>
      ${fault(`${p}.name`)}${fault(p)}
      ${select(`${p}.body`, "Acts on", bodies().map((b) => [b.name, named(b.name)]), load.body,
        "Choose a part", "load-body")}
      ${row(`${p}.at`, "Where", choice(`${p}.at`, [...frames, ["point", "A point"]], at, "Part's origin",
        'data-act="load-at"'), { under: at ? source(`${p}.at`, false) : small("assumed") })}
      ${at === "point" ? triple(`${p}.at`, "Point", load.at, "mm") : ""}
      <div class="su-row" data-key="${p}.kind"><span class="su-label">Kind</span><div class="su-val">
        ${seg("Force or moment", "load-kind", [["force", "Force"], ["moment", "Moment"]], kind, `data-load="${i}"`)}</div></div>
      ${quantity(`${p}.${kind}`, cap(kind), kind === "force" ? "N" : "N*m", { range: true })}
      ${directionRows(load, i)}
      ${load.schedule ? courseRow(load, i) : ""}
    </div>`;
  }

  // A load that acts for part of the cycle only: the file says when, and here it can be seen.
  function courseRow(load, i) {
    const points = load.schedule.map(([at, scale]) => [Number(at), Number(scale)]);
    const most = Math.max(...points.map(([, scale]) => Math.abs(scale)), 1);
    const line = points.map(([at, scale]) => `${(100 * at).toFixed(1)},${(23 - (20 * Math.abs(scale)) / most).toFixed(1)}`);
    return `<div class="su-row" data-key="load.${i}.schedule"><span class="su-label">Course</span><div class="su-val">
      <span class="su-note">Changes through the cycle, ${points.length} points</span>
      <svg class="su-course" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true"><polyline points="${line.join(" ")}"/></svg>
      ${button("steady", i, "Acts all the time", 'class="link su-note"')}</div></div>`;
  }

  function loadGroup() {
    const none = !!lc().no_external_load;
    const items = none ? "" : (lc().load ?? []).map(loadItem).join("");
    const add = none ? "" : `<div class="su-add" data-key="add">
      ${adding("add-load", "Add a load", `data-path="load" ${missing.has("load") ? "data-missing" : ""}`)}</div>`;
    return group("load", "load", "Loads", loadSummary(lc(), design()), `${items}${add}
      ${toggle("no_external_load", "Nothing pushes on it", none, 'data-act="none"')}`);
  }

  // ---- How long ----

  function dutyGroup() {
    const unit = /min/.test(lc().duty?.life ?? "") ? "min" : (ui.lifeUnit ?? "h");
    const rests = ui.runs || filled(lc().duty?.runs_for) || filled(lc().duty?.rests_for);
    const runs = !rests ? "" : `${quantity("duty.runs_for", "Runs for", "s", { missing: !filled(lc().duty?.runs_for) })}
      ${quantity("duty.rests_for", "Then rests for", "min", { missing: !filled(lc().duty?.rests_for) })}`;
    const comes = rests ? runsSaid(lc().duty) : "";
    return group("duty", "clock", "Running time", dutySummary(lc().duty), `
      ${quantity("duty.life", "Time wanted", unit)}
      <div class="su-row" data-key="unit"><span class="su-label">Unit</span><div class="su-val">
        ${seg("Unit of running time", "life-unit", [["h", "Hours"], ["min", "Minutes"]], unit)}</div></div>
      <div class="su-row" data-key="runs"><span class="su-label">How it runs</span><div class="su-val">
        ${seg("How it runs", "runs", [["all", "All the time"], ["rests", "Runs and rests"]], rests ? "rests" : "all")}</div></div>
      ${runs}
      ${comes ? `<div class="su-row" data-key="comes"><span></span><div class="su-val"><span class="su-note">${esc(comes)}</span></div></div>` : ""}
      ${quantity("duty.ambient", "Room temperature", "degC", { used: "25 degC", spread: "15 to 35", range: true })}`);
  }

  // ---- Joints ----

  const allowed = (j) =>
    Object.entries(schema().interfaces ?? {}).filter(([, s]) => s.joints?.includes(j.kind));

  function materialSelect(path, title) {
    const families = {};
    for (const m of schema().materials ?? []) (families[m.family] ??= []).push(m.name);
    const current = getPath(lc(), path) ?? "";
    const known = !current || (schema().materials ?? []).some((m) => m.name === current);
    const blank = missing.has(path) ? "Needed" : "Choose a material";
    return row(path, title,
      `<select class="select ${missing.has(path) && !current ? "near" : ""} ${ui.flash.has(path) ? "su-flash" : ""}"
        id="su-${esc(path)}" data-path="${esc(path)}" ${needs(path)} ${faults.has(path) ? 'aria-invalid="true"' : ""}>
        ${option("", blank, current)}${known ? "" : option(current, current, current)}
        ${Object.entries(families).map(([family, names]) => `<optgroup label="${esc(cap(nice(family)))}">
          ${names.map((n) => option(n, nice(n), current)).join("")}</optgroup>`).join("")}</select>`);
  }

  function optionField(path, key, spec, j) {
    let current = getPath(lc(), path);
    const title = spec.label ?? cap(nice(key));
    const preset = filled(spec.default);
    if (!spec.choices) {
      return row(path, title, `<input class="input ${preset ? "su-used" : ""}" id="su-${esc(path)}" data-path="${esc(path)}"
        data-text value="${esc(current)}" placeholder="${esc(preset ? spec.default : "not given")}" ${needs(path)}>`,
      { under: preset && !filled(current) ? small("assumed") : source(path, false) });
    }
    // Only "yes" changes anything, so this is a switch.
    if (key === "must_hold") {
      return `${toggle(path, title, current === "yes", 'data-act="hold"')}${fault(path)}`;
    }
    let choices = spec.choices.map((c) => [c, cap(nice(c))]);
    if (key === "pin_fixed_to" && j) {
      choices = [["parent", named(j.parent)], ["child", named(j.child)]];
      if (current === j.parent) current = "parent";
      if (current === j.child) current = "child";
    }
    const short = choices.length <= 4 && choices.reduce((n, [, t]) => n + t.length, 0) <= 18;
    const under = preset && !filled(current) ? small("assumed") : source(path, false);
    const value = current ?? spec.default;
    if (!short) return row(path, title, choice(path, choices, value, "not given"), { under });
    return row(path, title, `<div id="su-${esc(path)}" data-path="${esc(path)}" ${needs(path)}>
      ${seg(title, "option", choices, value, `data-path="${esc(path)}"`)}</div>`, { under });
  }

  /** What an empty field that is not needed says: "optional" only where the test is the same without it. */
  function blankWords(base, key) {
    const [table, name] = splitPath(base);
    const round = table === "part" && key === "d"; // only a round bar has one
    const single = ["side", "gap"].includes(key) && lc().joint?.[name]?.support !== "double";
    if (round || single) return "optional";
    return TABLED.includes(key) ? "by material" : "not given";
  }

  // Required and drafted fields up front, the rest under "More".
  function sizeFields(base, dims, options, roles, names, j, given = {}) {
    const main = [], more = [];
    let extra = 0;
    const asked = (path) => (app.state.asks ?? []).some((a) => a.path === path);
    const place = (path, html, required) => {
      const front = required || asked(path) || (app.state.notes ?? []).some((n) => n.path === path);
      (front ? main : more).push(html);
      if (!front && getPath(lc(), path) !== undefined) extra += 1;
    };
    const list = `su-${base}`;
    for (const [key, dim] of Object.entries(dims ?? {})) {
      const path = `${base}.${key}`;
      const fromPart = key in given;
      place(path, quantity(path, dim.label ?? cap(nice(key)), dim.unit ?? "", {
        list: `${list}-${dim.unit ?? ""}`,
        used: fromPart ? given[key] : dim.default,
        how: fromPart ? "from the design" : "assumed",
        fallback: fromPart ? "from the design" : dim.required ? "" : blankWords(base, key),
      }), dim.required && !fromPart);
    }
    const gear = base.startsWith("gear.") && { a: "First gear material", b: "Second gear material" };
    for (const role of roles ?? []) {
      main.push(materialSelect(`${base}.${role}`, gear ? gear[role] : `${cap(nice(role))} material`));
    }
    for (const [key, spec] of Object.entries(options ?? {})) {
      const path = `${base}.${key}`;
      place(path, optionField(path, key, spec, j), spec.required);
    }
    const key = `more.${base}`;
    const open = !!ui.open[key];
    const rest = more.length
      ? `<details class="su-more" data-key="${esc(key)}" ${open ? "open" : ""}>
          <summary data-open="${esc(key)}" class="${ui.flash.has(key) ? "su-flash" : ""}">${icon("chevron")}More${extra ? `<span class="quiet">${extra} set</span>` : ""}</summary>
          <div class="su-body">${more.join("")}</div></details>`
      : "";
    return `${main.join("")}${rest}
      ${datalists(list, names, Object.values(dims ?? {}).map((d) => d.unit ?? ""))}`;
  }

  // ---- Which lines a choice elsewhere points at ----

  /** The joint, gear pair or part that `ref` is about, as the key of its fold here. */
  function target(ref) {
    if (!ref) return null;
    if (ref.kind === "joint") return joinPath(["joint", ref.name]);
    if (ref.kind === "body") return joinPath(["part", ref.name]);
    const place = ref.kind === "mode" ? app.state.result?.places?.[ref.name] : null;
    if (!place) return null;
    const table = { joint: "joint", drive: "joint", mesh: "gear", body: "part" }[place.kind];
    return table ? joinPath([table, place.name]) : null;
  }

  const marks = (key) => [target(app.state.selected) === key ? "selected" : "",
    ui.hovered === key ? "lit" : ""].join(" ");

  function jointItem(j) {
    const base = joinPath(["joint", j.name]);
    const table = lc().joint?.[j.name];
    const spec = schema().interfaces?.[table?.type];
    const kinds = allowed(j);
    const between = `Between ${mentioned(j.parent)} and ${mentioned(j.child)}`;
    const kind = kinds.length
      ? row(`${base}.type`, "Kind", choice(`${base}.type`,
        kinds.map(([v, s]) => [v, KINDS[v] ?? s.label ?? cap(nice(v))]), table?.type, "Choose",
        `data-act="type" data-joint="${esc(j.name)}"`),
      { under: `${source(`${base}.type`, false)}${spec ? "" : small("Without a kind, this joint is not assessed")}` })
      : small("This kind of joint cannot be assessed yet");
    const stop = j.kind === "fixed"
      ? `<div class="su-add">${button("remove", base, "Stop checking this joint", 'class="btn plain su-adding"')}</div>` : "";
    const body = `<p class="su-note quiet" data-key="between">${esc(between)}</p>${fault(base)}${kind}
      ${spec ? sizeFields(base, spec.dims, spec.options, spec.roles, [j.parent, j.child], j) : ""}${stop}`;
    return folding({
      key: base, cls: `su-fold ${marks(base)}`, image: JOINT_ICONS[j.kind] ?? "joint", title: cap(nice(j.name)),
      summary: table?.type ? (KINDS[table.type] ?? nice(table.type)) : "not assessed", body, open: false,
      attrs: `data-hover="joint" data-name="${esc(j.name)}"`,
    });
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
      ${names.map((n) => option(n, named(n), "")).join("")}</select></div></div>`;

  function jointGroup() {
    const spare = joints().filter((j) => j.kind === "fixed" && !lc().joint?.[j.name] && allowed(j).length);
    const add = spare.length
      ? adder("add-fixed", "Check a fixed joint", spare.map((j) => j.name), 'data-act="add-fixed"')
      : "";
    const list = jointList();
    return group("joint", "joint", "Joints", `${list.length} ${list.length === 1 ? "joint" : "joints"}`,
      `${list.map(jointItem).join("")}${add}`, true);
  }

  // ---- Gears, strength ----

  const toothed = () => bodies().filter(isToothed);

  // A gear pair or a checked part: a fold with a way to take it out again.
  function item(key, image, title, summary, content, words) {
    const body = `${fault(key)}${content}
      <div class="su-add">${button("remove", key, words, 'class="btn plain su-adding"')}</div>`;
    return folding({ key, cls: `su-fold ${marks(key)}`, image, title, summary, body, open: false,
      attrs: key.startsWith("part.") ? `data-hover="body" data-name="${esc(splitPath(key)[1])}"` : "" });
  }

  function gearGroup() {
    const spec = schema().gears;
    const turning = joints().filter((j) => MOVABLE.includes(j.kind) && j.kind !== "prismatic")
      .map((j) => [j.name, `${named(j.name)} (${mentioned(j.child)})`]);
    const pairs = Object.entries(lc().gear ?? {});
    const items = pairs.map(([name, table]) => {
      const base = joinPath(["gear", name]);
      const which = ["a", "b"].map((side) => {
        const gears = gearsOn(design(), table[`joint_${side}`]);
        if (gears.length < 2) return "";
        return select(`${base}.part_${side}`, `Which gear, ${side === "a" ? "first" : "second"}`,
          gears.map((b) => [b.name, named(b.name)]), table[`part_${side}`]);
      }).join("");
      const ends = cap([table.joint_a, table.joint_b].filter(Boolean).map(nice).join(" and "));
      return item(base, "gear", /^mesh(_\d+)?$/.test(name) ? "Gear pair" : cap(nice(name)), ends, `
        ${select(`${base}.joint_a`, "First gear turns with", turning, table.joint_a)}
        ${select(`${base}.joint_b`, "Second gear turns with", turning, table.joint_b)}
        ${which}
        ${sizeFields(base, spec?.dims, spec?.options, ["a", "b"], toothed().map((b) => b.name), null,
          // What the toothed parts say need not be typed again.
          gearSizes(design(), table, name))}`, `Remove gear pair ${nice(name)}`);
    }).join("");
    const summary = pairs.length ? `${pairs.length} ${pairs.length === 1 ? "pair" : "pairs"}` : "none";
    return group("gear", "gear", "Gears", summary,
      `${items}<div class="su-add" data-key="add">${adding("add-gear", "Add a gear pair")}</div>`);
  }

  function partGroup() {
    const kinds = schema().members ?? {};
    const checked = Object.entries(lc().part ?? {}).filter(([, t]) => t.type);
    const items = checked.map(([name, t]) => {
      const base = joinPath(["part", name]);
      const touching = joints().filter((j) => j.parent === name || j.child === name)
        .map((j) => [j.name, named(j.name)]);
      const spec = kinds[t.type] ?? {};
      return item(base, "part", cap(nice(name)), KINDS[t.type] ?? nice(t.type), `
        ${select(`${base}.from`, "Joint at one end", touching, t.from)}
        ${select(`${base}.to`, "Joint at the other", touching, t.to)}
        ${sizeFields(base, spec.dims, spec.options, [], [name])}`, `Stop checking ${nice(name)}`);
    }).join("");
    const spare = bodies().filter((b) => !lc().part?.[b.name]?.type).map((b) => b.name);
    const add = spare.length ? Object.entries(kinds).map(([kind, spec]) => {
      const word = (KINDS[kind] ?? spec.label ?? kind).toLowerCase();
      return adder(`add-${kind}`, `Check a ${word}`, spare, `data-act="add-part" data-value="${esc(kind)}"`);
    }).join("") : "";
    const summary = cap(checked.map(([name]) => nice(name)).join(", ")) || "none";
    return group("part", "part", "Parts to check", summary,
      `${items}${add ? `<div class="su-adds" data-key="adds">${add}</div>` : ""}`);
  }

  // ---- The sheet ----

  function placeFaults() {
    faults = new Map();
    // What was refused when the motion was drawn counts until the setup changes.
    for (const text of [...(app.state.problems ?? []), ...ui.moving]) {
      // A file that was not used says nothing about the fields as they are now.
      const path = text.includes("was not used:") ? null : linkProblem(text);
      if (path) faults.set(path, [...(faults.get(path) ?? []), text]);
    }
    // The server's words for a range here do not say that the range is what is wrong.
    if (faults.has("drive.speed") && isSpread(lc().drive?.speed)) {
      faults.set("drive.speed", ["The speed takes one value, without a range or a spread"]);
    }
    if (isSpread(lc().duty?.life)) {
      faults.set("duty.life", ["The running time takes one value, without a range or a spread"]);
    }
  }

  const head = (needed) => `<div class="pane-head" data-key="head"><h2 class="grow">Setup</h2>
    <span role="status">${needed ? `<button type="button" class="link near" data-act="next">${needed} value${
      needed > 1 ? "s" : ""} needed</button>` : ""}</span></div>`;

  function render() {
    clearTimeout(pending);
    pending = null;
    if (design()?.name !== ui.design) {
      Object.assign(ui, fresh(), { design: design()?.name });
      numbers.clear();
    }
    if (!design() || !app.state.schema) {
      morph(root, `${head(0)}<p class="su-empty quiet" data-key="empty">Open a mechanism to set up a test.</p>`);
      return;
    }
    const { open } = progress(app.state.asks, lc(), schema(), sweeping(), design());
    missing = new Set(open);
    placeFaults();
    wrong = new Set(faults.keys());
    // An empty field is needed, not wrong; a word where a number belongs is to be corrected.
    for (const path of missing) {
      const value = path === "load" ? undefined : getPath(lc(), path);
      if (!filled(value)) {
        wrong.delete(path);
        faults.delete(path);
      } else if (!Array.isArray(value)) wrong.add(path);
    }
    const gears = toothed().length > 1 || Object.keys(lc().gear ?? {}).length > 0;
    const groups = [driveGroup(), loadGroup(), dutyGroup(), gravityGroup(), jointGroup(),
      gears ? gearGroup() : "", Object.keys(schema().members ?? {}).length ? partGroup() : ""].join("");
    morph(root, `${head(open.filter((p) => !wrong.has(p)).length)}
      <div class="scroll su-sheet" data-key="scroll">${groups}</div>`);
  }

  // ---- Coming to a field ----

  function show(el) {
    const list = el.closest(".scroll");
    // In one column the page scrolls, and the header lies over its top edge.
    if (list && list.scrollHeight <= list.clientHeight) el.scrollIntoView({ block: "center" });
    else reveal(el, true);
  }

  function goto(path, focus = true) {
    const parts = splitPath(path);
    // Open every group on the way to the field before looking for it.
    const table = joinPath(parts.slice(0, 2));
    for (const key of [parts[0], table, `more.${table}`]) ui.open[key] = true;
    render();
    let found = null;
    for (let n = parts.length; n > 0 && !found; n--) {
      const at = CSS.escape(joinPath(parts.slice(0, n)));
      found = root.querySelector(`[data-path="${at}"], [data-card="${at}"]`);
    }
    if (!found) return;
    if (!found.matches("input, select, button")) {
      found = found.querySelector("input, select, button, summary") ?? found;
    }
    show(found);
    if (focus) found.focus({ preventScroll: true });
  }

  function next() {
    const first = root.querySelector("[data-missing]");
    if (first) goto(first.dataset.path);
  }

  // With something still needed there is nothing to ask the server: go there instead.
  const run = app.run;
  app.run = () => {
    const [first] = app.state.design && app.state.schema
      ? progress(app.state.asks, lc(), schema(), sweeping(), design()).open : [];
    if (!first) return run.call(app);
    goto(first);
    app.say(`${fieldName(first, design(), schema(), lc())}: needed before the test`);
  };

  // ---- What a change from elsewhere changed ----

  // A button of a set of choices carries the path too; the set speaks for it.
  const shownValues = () => new Map([...root.querySelectorAll("[data-path]:not(button)")].map((el) => [el.dataset.path,
    el.type === "checkbox" ? String(el.checked)
      : el.dataset.full !== undefined ? `${el.dataset.full} ${el.getAttribute("value")}`
        : el.value ?? el.querySelector('[aria-pressed="true"]')?.dataset.value ?? ""]));

  /** Light up once what differs from `before`: the field, or the heading that hides it. */
  function flashChanged(before) {
    render();
    const changed = [...shownValues()].filter(([path, v]) => (before.get(path) ?? "") !== v);
    for (const [path] of changed) {
      const at = root.querySelector(`[data-path="${CSS.escape(path)}"]`);
      let closed = null; // the outermost closed fold round the field
      for (let fold = at.closest("details:not([open])"); fold; fold = fold.parentElement.closest("details:not([open])")) {
        closed = fold;
      }
      ui.flash.add(closed ? closed.dataset.key : path);
    }
    if (!changed.length) return;
    render();
    setTimeout(() => {
      ui.flash.clear();
      later();
    }, 1600);
  }

  // ---- Actions ----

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
      for (const key of ["speed", "sweep", "motor_torque", "motor_force", "motor_speed", "motor_travel"]) {
        if (lc().drive?.[key] !== undefined) set(`drive.${key}`, undefined);
      }
    }
    set("drive.joint", name || undefined);
  }

  function direct(i, choose) {
    ui.custom.delete(i);
    editLoad(i, ({ direction, ...load }) => {
      const onPart = !!direction?.part;
      const vector = direction?.part ?? (Array.isArray(direction) ? direction : null);
      return { ...load, direction: choose(vector, onPart) };
    });
  }

  const clicks = {
    next,
    "choose-motor": () => chooseMotor(app),
    motor: (el) => {
      const drive = lc().drive ?? {};
      const turns = joint(drive.joint)?.kind !== "prismatic";
      ui.motor = el.dataset.value;
      // Kept for the way back.
      ui.travel = drive.motor_travel ?? ui.travel;
      set("drive", asMotor(drive, ui.motor, turns, ui.travel));
    },
    down: (el) => set("gravity.direction", axisVector(el.dataset.value)),
    // Asked a second time, the stage drops the question and calls the first `done`.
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
    runs: (el) => {
      ui.runs = el.dataset.value === "rests";
      if (!ui.runs) for (const key of ["runs_for", "rests_for"]) {
        if (lc().duty?.[key] !== undefined) set(`duty.${key}`, undefined);
      }
    },
    "life-unit": (el) => {
      ui.lifeUnit = el.dataset.value;
      const read = parseQuantity(lc().duty?.life, "h");
      // The number stays as typed and takes the newly chosen unit.
      if (read.kind === "number") set("duty.life", `${read.number} ${ui.lifeUnit}`);
    },
    "load-kind": (el) => editLoad(Number(el.dataset.load), (load) =>
      switchKind(load, el.dataset.value, (ui.kinds[load.name ?? el.dataset.load] ??= {}))),
    axis: (el) => direct(Number(el.dataset.load), (_, onPart) => {
      const vector = axisVector(el.dataset.value);
      return onPart ? { part: vector } : vector;
    }),
    direction: (el) => {
      const i = Number(el.dataset.load);
      const free = el.dataset.value === "custom";
      direct(i, (vector, onPart) => {
        if (!free) return "against_motion";
        const start = vector ?? [0, 0, -1];
        return onPart ? { part: start } : start;
      });
      if (free) ui.custom.add(i);
    },
    option: (el) => {
      const path = el.dataset.path;
      set(path, getPath(lc(), path) === el.dataset.value ? undefined : el.dataset.value);
    },
    range: (el) => {
      const path = el.dataset.value;
      if (!ui.ranges.delete(path)) ui.ranges.add(path);
    },
    steady: (el) => editLoad(Number(el.dataset.value), ({ schedule, ...load }) => load),
    "add-load": () => {
      const loads = lc().load ?? [];
      let n = loads.length + 1;
      while (loads.some((l) => l.name === `load ${n}`)) n++;
      setLoads([...loads, { name: `load ${n}` }]);
    },
    "remove-load": (el) => {
      ui.custom.clear();
      ui.ranges.clear();
      setLoads((lc().load ?? []).filter((_, k) => k !== Number(el.dataset.value)));
    },
    "add-gear": () => {
      let name = "mesh";
      for (let n = 2; lc().gear?.[name]; n++) name = `mesh_${n}`;
      set(`gear.${name}`, {});
      ui.open[`gear.${name}`] = true;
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
    "torque-unit": (el) => {
      ui.torque = el.value;
      const stored = lc().drive?.motor_torque;
      if (stored !== undefined) set("drive.motor_torque", retorqued(stored, ui.torque));
    },
    "drive-joint": (el) => driveJoint(el.value),
    weightless: (el) => {
      if (el.checked) {
        ui.gravity = lc().gravity;
        set("gravity", false);
      } else set("gravity", ui.gravity);
    },
    type: (el) => chooseType(el.dataset.joint, el.value),
    hold: (el) => set(el.dataset.path, el.checked ? "yes" : undefined),
    frame: (el) => {
      const i = Number(el.dataset.load);
      const custom = directionValue(lc().load[i], i) === "custom";
      direct(i, (vector) => (el.checked ? { part: vector } : vector));
      if (custom) ui.custom.add(i);
    },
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
      if (j) {
        const path = joinPath(["joint", j.name]);
        set(path, {});
        ui.open[path] = true;
      }
      el.value = "";
    },
    "add-part": (el) => {
      if (el.value) {
        set(joinPath(["part", el.value, "type"]), el.dataset.value);
        ui.open[joinPath(["part", el.value])] = true;
      }
      el.value = "";
    },
    // Frames belong to one part, so a new part starts again at its origin.
    "load-body": (el) => editLoad(loadIndex(el.dataset.path), ({ at, ...load }) =>
      ({ ...load, body: el.value || undefined })),
    "load-at": (el) => editLoad(loadIndex(el.dataset.path), ({ at, ...load }) => {
      if (el.value === "point") return { ...load, at: ["0 mm", "0 mm", "0 mm"] };
      return el.value ? { ...load, at: el.value } : load;
    }),
  };

  function write(path, value) {
    if (!path.startsWith("load.")) return set(path, value);
    const [, i, ...rest] = splitPath(path);
    ui.edited.add(path);
    setLoads(setPath(lc().load, joinPath([i, ...rest]), value));
  }

  function commit(el) {
    const path = el.dataset.path;
    // A strength alone is refused: without a direction the usual one is written with it.
    if (path === "gravity.strength" && !lc().gravity?.direction && el.value.trim()) {
      set("gravity.direction", [0, 0, -1]);
    }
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
    write(path, keepBound(getPath(lc(), path), value));
  }

  function bound(el) {
    const { of: path, bound: side, unit } = el.dataset;
    const stored = getPath(lc(), path);
    const range = typeof stored === "object" && stored ? { ...stored } : { value: stored };
    if (!range.value) return;
    range[side] = storedText(el.value, unit);
    for (const key of ["low", "high"]) if (range[key] === undefined) delete range[key];
    write(path, range.low ?? range.high ? range : range.value);
  }

  root.addEventListener("click", (event) => {
    const summary = event.target.closest("summary[data-open]");
    if (summary) {
      // The fold is drawn from here, so that a redraw cannot shut what was just opened.
      event.preventDefault();
      const key = summary.dataset.open;
      ui.open[key] = !summary.parentElement.open;
      const fold = summary.parentElement.dataset;
      const { selected } = app.state;
      const chosen = !!selected && selected.kind === fold.hover && selected.name === fold.name;
      if (fold.hover && ui.open[key] !== chosen) app.select(chosen ? null : { kind: fold.hover, name: fold.name });
      render();
      return;
    }
    const el = event.target.closest("button[data-act]");
    if (!el || el.disabled) return;
    clicks[el.dataset.act]?.(el);
    later();
  });
  const numbers = numberFields(root, (el) => {
    if (el.dataset.bound) bound(el);
    else commit(el);
    render();
  }, () => later());
  root.addEventListener("change", (event) => {
    const el = event.target;
    if (el.dataset.number !== undefined) return; // number-field.js takes these
    if (changes[el.dataset.act]) changes[el.dataset.act](el);
    else if (el.dataset.path) commit(el);
    later();
  });
  const refOf = (el) => (el ? { kind: el.dataset.hover, name: el.dataset.name } : null);
  let hovering = null;
  const hover = (event) => {
    const el = event.target.closest?.("[data-hover]") ?? null;
    if (el === hovering) return;
    hovering = el;
    app.hover(refOf(el));
  };
  root.addEventListener("pointerover", hover);
  root.addEventListener("focusin", hover);
  root.addEventListener("pointerleave", () => {
    if (hovering) app.hover(null);
    hovering = null;
  });

  app.on("hover", (ref) => {
    ui.hovered = target(ref);
    for (const el of root.querySelectorAll(".su-fold")) {
      el.classList.toggle("lit", ui.hovered === el.dataset.card);
    }
  });
  // What is picked in the model or the results is brought into sight.
  app.on("select", (ref) => {
    const key = target(ref);
    if (key) {
      ui.open[splitPath(key)[0]] = true;
      // Only a joint picked itself unfolds; a chosen failure marks the line.
      if (ref.kind === "joint") ui.open[key] = true;
    }
    render();
    const marked = root.querySelector(".su-fold.selected > summary");
    const list = marked?.closest(".scroll");
    // In one column the page would jump away from the model, so only the list moves.
    if (list && list.scrollHeight > list.clientHeight) reveal(marked);
  });
  app.on("design", (change) => {
    if (change?.fresh) {
      ui.design = null;
      ui.fresh = true;
    }
    later();
  });
  app.on("loadcase", (change) => {
    // A change that names no field came from elsewhere: Apply, undo or redo.
    ui.moving = [];
    if (!change && !ui.fresh && ui.design) {
      const before = shownValues();
      // What was chosen here and not yet written would hide what the setup says now.
      Object.assign(ui, { sweep: null, ends: null, motor: null, torque: null });
      ui.custom.clear();
      flashChanged(before);
    } else later();
    ui.fresh = false;
  });
  app.on("result", later);
  app.on("motion", (motion) => {
    if (motion) ui.moving = [];
    later();
  });
  app.on("error", (error) => {
    if (!app.state.problems?.length) ui.moving = error?.problems ?? [];
    if (app.state.errorIn !== "test") return later();
    const first = (app.state.problems ?? []).map(linkProblem).find(Boolean);
    if (first) goto(first, false);
    else later();
  });
  app.on("ask", ({ path }) => goto(path));
  for (const event of ["busy", "view"]) app.on(event, later);
  render();
}
