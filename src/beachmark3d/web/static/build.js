// The plane where a mechanism is drawn: pivots, links, slides, gears and the motor. build.py
// works out how it moves and writes the files; this file only draws and edits the plan.

import { post } from "./api.js";
import { fileName } from "./file-names.js";
import { esc } from "./text.js";

const MARK = "// built-here: ";
const TOOLS = [
  // id, key, name, what the pointer does
  ["select", "V", "Select", "Click to choose, drag to move. Click a length or a tooth count to type it."],
  ["pivot", "P", "Pivot", "Click to put down a fixed pivot."],
  ["link", "L", "Link", "Click where the link starts, then where it ends."],
  ["slide", "S", "Slide", "Click a moving point: it then runs along a straight line."],
  ["gear", "G", "Gear", "Click to place a gear. Near another of the same module it snaps into mesh."],
  ["motor", "M", "Motor", "Click the link or gear that the motor turns."],
  ["load", "F", "Load", "Click a point to hang a force on it."],
];
const SETTINGS = [
  ["rpm", "Motor speed", "rpm", ""],
  ["torque", "Motor torque", "N·m", "not given"],
  ["life", "Running time", "h", "not given"],
  ["width", "Link width", "mm", ""],
  ["thick", "Layer thickness", "mm", ""],
  ["pin", "Pin size", "mm", ""],
];
const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "PA12", "POM"];

export const empty = () => ({
  points: {}, links: [], slides: [], gears: [], drive: {}, loads: [],
  settings: { rpm: 30, torque: "", life: "", no_load: false, material: "PLA", pin: 5, width: 10, thick: 6 },
});

/** The name a new point takes: A to Z, then A2 and on. */
export function freeName(points) {
  for (let k = 1; ; k++) {
    for (let i = 0; i < 26; i++) {
      const name = String.fromCharCode(65 + i) + (k > 1 ? k : "");
      if (!(name in points)) return name;
    }
  }
}

const freeId = (list) => {
  let i = 1;
  while (list.some((x) => x.id === String(i))) i++;
  return String(i);
};

export const snap = (v, step) => Math.round(v / step) * step || 0;

export const length = (plan, a, b) =>
  Math.hypot(plan.points[b].x - plan.points[a].x, plan.points[b].y - plan.points[a].y);

/** Sets the length of a two-point link by moving whichever end is free, along the link. */
export function setLength(plan, link, value) {
  let [a, b] = link.points;
  if (plan.points[b].fixed && !plan.points[a].fixed) [a, b] = [b, a];
  const from = plan.points[a];
  const to = plan.points[b];
  const now = length(plan, a, b) || 1;
  to.x = +(from.x + ((to.x - from.x) * value) / now).toFixed(3);
  to.y = +(from.y + ((to.y - from.y) * value) / now).toFixed(3);
}

/** Where a new gear goes: at its meshing distance from a gear near by, else as clicked. */
export function meshSnap(plan, at, teeth, module) {
  for (const gear of plan.gears) {
    if (gear.module !== module) continue;
    const centre = plan.points[gear.point];
    const want = (module * (teeth + gear.teeth)) / 2;
    const dx = at.x - centre.x;
    const dy = at.y - centre.y;
    const far = Math.hypot(dx, dy);
    if (far > 1 && Math.abs(far - want) < Math.max(8, module * 4)) {
      return { x: +(centre.x + (dx * want) / far).toFixed(3), y: +(centre.y + (dy * want) / far).toFixed(3) };
    }
  }
  return at;
}

/** Takes away a point, link, gear, slide or load, and whatever hung on it alone. */
export function remove(plan, sel) {
  if (!sel) return;
  const { kind, id } = sel;
  if (kind === "point") {
    delete plan.points[id];
    plan.links = plan.links.map((l) => ({ ...l, points: l.points.filter((p) => p !== id) }))
      .filter((l) => l.points.length > 1);
    plan.gears = plan.gears.filter((g) => g.point !== id);
    plan.slides = plan.slides.filter((s) => s.point !== id);
    plan.loads = plan.loads.filter((l) => l.point !== id);
  } else if (kind === "load") plan.loads.splice(Number(id), 1);
  else plan[`${kind}s`] = plan[`${kind}s`].filter((x) => x.id !== id);
  plan.slides = plan.slides.filter((s) => !s.on || plan.links.some((l) => l.id === s.on));
  plan.loads = plan.loads.filter((l) => !l.gear || plan.gears.some((g) => g.id === l.gear));
  if (plan.drive.link && !plan.links.some((l) => l.id === plan.drive.link)) plan.drive = {};
  if (plan.drive.gear && !plan.gears.some((g) => g.id === plan.drive.gear)) plan.drive = {};
  // A point that nothing holds and that is not a pivot has no use.
  const used = new Set([
    ...plan.links.flatMap((l) => l.points), ...plan.gears.map((g) => g.point), ...plan.slides.map((s) => s.point),
  ]);
  for (const [name, p] of Object.entries(plan.points)) if (!p.fixed && !used.has(name)) delete plan.points[name];
}

/** A second link or gear like the chosen one, beside it. Returns what is now chosen. */
export function copy(plan, sel, step) {
  const shift = 4 * step;
  const clone = (name) => {
    const fresh = freeName(plan.points);
    const p = plan.points[name];
    plan.points[fresh] = { ...p, x: p.x + shift, y: p.y - shift };
    return fresh;
  };
  if (sel?.kind === "link") {
    const link = plan.links.find((l) => l.id === sel.id);
    const id = freeId(plan.links);
    plan.links.push({ id, points: link.points.map(clone) });
    return { kind: "link", id };
  }
  if (sel?.kind === "gear") {
    const gear = plan.gears.find((g) => g.id === sel.id);
    const id = freeId(plan.gears);
    plan.gears.push({ ...gear, id, point: clone(gear.point) });
    return { kind: "gear", id };
  }
  return sel;
}

// ------------------------------------------------------------------------------- the editor

export function openBuilder(app, { plan = null, name = "Mechanism", changing = false } = {}) {
  const box = document.createElement("dialog");
  box.className = "build";
  box.dataset.metric = ""; // drawn and typed in millimetres (inch.js)
  box.setAttribute("aria-label", "Draw a mechanism");
  const state = {
    plan: plan ?? empty(), name, tool: "select", sel: null, from: null, grow: null, step: 5,
    undo: [], redo: [], motion: null, playing: true, frame: 0, problem: "",
    gear: { teeth: 20, module: 1.5 }, view: { x: -120, y: -90, w: 240 }, starters: [],
  };
  box.innerHTML = `<div class="build-head">
      <h2>${changing ? "Change the drawing" : "New mechanism"}</h2>
      <label class="build-name">Name <input class="input" data-name maxlength="40"></label>
      <span class="grow"></span>
      <button type="button" class="btn plain" data-act="close">Close</button>
      <button type="button" class="btn" data-act="zip">Save files</button>
      <button type="button" class="btn primary" data-act="open">Open and test</button>
    </div>
    <div class="build-tools" role="toolbar" aria-label="Drawing tools">
      ${TOOLS.map(([id, key, label, tip]) => `<button type="button" class="btn plain" data-tool="${id}"
        title="${esc(tip)} Key ${key}.">${label}</button>`).join("")}
      <span class="build-gap"></span>
      <button type="button" class="btn plain" data-act="copy" title="Copy the chosen link or gear. Ctrl+D">Copy</button>
      <button type="button" class="btn plain" data-act="delete" title="Delete">Delete</button>
      <button type="button" class="btn plain" data-act="undo" title="Ctrl+Z">Undo</button>
      <button type="button" class="btn plain" data-act="redo" title="Ctrl+Y">Redo</button>
      <span class="build-gap"></span>
      <button type="button" class="btn plain" data-act="play" title="Space">Pause</button>
      <label class="build-step">Snap <select class="select" data-step>
        ${[1, 2.5, 5, 10].map((v) => `<option value="${v}"${v === 5 ? " selected" : ""}>${v} mm</option>`).join("")}
      </select></label>
      <button type="button" class="btn plain" data-act="fit">Fit</button>
    </div>
    <div class="build-plane"><svg tabindex="0" role="application" aria-label="Drawing plane, millimetres"></svg>
      <form class="build-type" hidden><input class="input" inputmode="decimal" aria-label="New value"></form></div>
    <div class="build-side"></div>
    <p class="build-said" role="status"></p>`;
  document.body.append(box);
  const $ = (s) => box.querySelector(s);
  const svg = $("svg");
  const side = $(".build-side");
  const typing = $(".build-type");
  $("[data-name]").value = name;

  // ---------------------------------------------------------------- changes

  const snapshot = () => JSON.stringify(state.plan);
  let remembered = snapshot();
  const first = remembered;

  /** Call after the plan was altered: one step of undo. */
  function changed() {
    const now = snapshot();
    if (now !== remembered) {
      state.undo.push(remembered);
      state.redo = [];
      remembered = now;
      ask();
    }
    render();
  }

  function step(from, to) {
    if (!from.length) return;
    to.push(snapshot());
    remembered = from.pop();
    state.plan = JSON.parse(remembered);
    state.sel = state.from = state.grow = null;
    ask();
    render();
  }

  let asked = 0;
  let timer = 0;
  function ask() {
    clearTimeout(timer);
    state.motion = null;
    const turn = ++asked;
    timer = setTimeout(async () => {
      const reply = await post("build_motion", { plan: state.plan }).catch(() => null);
      if (turn !== asked || !box.isConnected) return;
      state.motion = reply?.ok ? reply : null;
      state.problem = reply?.ok ? "" : reply?.error ?? "The program did not answer.";
      state.frame = 0;
      draw();
      say();
    }, 120);
  }

  // ---------------------------------------------------------------- the plane

  const unit = () => state.view.w / (svg.clientWidth || 800); // millimetres in a pixel

  function toPlan(event) {
    const r = svg.getBoundingClientRect();
    return { x: state.view.x + (event.clientX - r.left) * unit(), y: -(state.view.y + (event.clientY - r.top) * unit()) };
  }

  const line = (a, b, cls, extra = "") =>
    `<line class="${cls}" x1="${a.x}" y1="${-a.y}" x2="${b.x}" y2="${-b.y}" ${extra}/>`;

  function grid() {
    const { x, y, w } = state.view;
    const h = w * ((svg.clientHeight || 600) / (svg.clientWidth || 800));
    const gap = w > 900 ? 100 : w > 300 ? 20 : 10;
    let out = "";
    for (let v = Math.ceil(x / gap) * gap; v < x + w; v += gap) {
      out += `<line class="grid${v === 0 ? " axis" : ""}" x1="${v}" x2="${v}" y1="${y}" y2="${y + h}"/>`;
    }
    for (let v = Math.ceil(y / gap) * gap; v < y + h; v += gap) {
      out += `<line class="grid${v === 0 ? " axis" : ""}" x1="${x}" x2="${x + w}" y1="${v}" y2="${v}"/>`;
    }
    return out;
  }

  function gearShape(centre, gear, angle, cls, data = "") {
    const r = (gear.module * gear.teeth) / 2;
    const tip = { x: centre.x + (r + gear.module) * Math.cos(angle), y: centre.y + (r + gear.module) * Math.sin(angle) };
    return `<g class="${cls}" ${data}><circle class="tip" cx="${centre.x}" cy="${-centre.y}" r="${r + gear.module}"/>
      <circle class="pitch" cx="${centre.x}" cy="${-centre.y}" r="${r}"/>${line(centre, tip, "spoke")}</g>`;
  }

  function linkShape(points, width, cls, data = "") {
    const d = points.map((p, i) => `${i ? "L" : "M"}${p.x} ${-p.y}`).join(" ") + (points.length > 2 ? " Z" : "");
    return `<path class="${cls}" d="${d}" stroke-width="${width}" ${data}/>`;
  }

  const chosen = (kind, id) => (state.sel?.kind === kind && state.sel.id === id ? " chosen" : "");

  function draw() {
    const { plan: p, motion, view } = state;
    const px = unit();
    const h = view.w * ((svg.clientHeight || 600) / (svg.clientWidth || 800));
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${h}`);
    svg.style.setProperty("--px", px);
    const at = (n) => p.points[n];
    const text = (x, y, words, cls, data = "") =>
      `<text class="${cls}" x="${x}" y="${-y}" font-size="${12 * px}" ${data}>${esc(words)}</text>`;
    let out = grid();
    for (const s of p.slides) {
      const c = at(s.point);
      const a = (s.angle * Math.PI) / 180;
      const d = { x: Math.cos(a) * 30, y: Math.sin(a) * 30 };
      out += line({ x: c.x - d.x, y: c.y - d.y }, { x: c.x + d.x, y: c.y + d.y }, `rail${chosen("slide", s.id)}`,
        `data-kind="slide" data-id="${s.id}"`);
    }
    for (const g of p.gears) {
      const angle = motion?.angles?.[g.id] ?? 0;
      const drive = p.drive.gear === g.id ? " driven" : "";
      out += gearShape(at(g.point), g, angle, `gear${drive}${chosen("gear", g.id)}`, `data-kind="gear" data-id="${g.id}"`);
    }
    for (const l of p.links) {
      const drive = p.drive.link === l.id ? " driven" : "";
      out += linkShape(l.points.map(at), p.settings.width, `link${drive}${chosen("link", l.id)}`,
        `data-kind="link" data-id="${l.id}"`);
    }
    // The paths that the moving points take, and the moving copy.
    if (motion?.moves && motion.frames.length > 1) {
      for (const n of Object.keys(motion.frames[0].points)) {
        if (at(n)?.fixed) continue;
        const d = motion.frames.map((f, i) => `${i ? "L" : "M"}${f.points[n][0]} ${-f.points[n][1]}`).join(" ");
        out += `<path class="trace" d="${d}${motion.full ? " Z" : ""}"/>`;
      }
      out += `<g class="ghost"></g>`;
    }
    for (const l of p.links) {
      if (l.points.length !== 2) continue;
      const [a, b] = l.points.map(at);
      out += text((a.x + b.x) / 2 + 4 * px, (a.y + b.y) / 2 + 6 * px, `${+length(p, ...l.points).toFixed(1)}`,
        "dim", `data-dim="link" data-id="${l.id}"`);
    }
    for (const g of p.gears) {
      const c = at(g.point);
      const offset = (g.module * g.teeth) / 4;
      out += text(c.x - 4 * px, c.y - offset, `${g.teeth} teeth`, "dim", `data-dim="gear" data-id="${g.id}"`);
    }
    p.loads.forEach((load, i) => {
      const where = load.gear ? p.gears.find((g) => g.id === load.gear)?.point : load.point;
      const c = at(where);
      if (!c) return;
      const data = `data-kind="load" data-id="${i}"`;
      if (load.gear || load.direction === "against") {
        out += `<g class="loadmark${chosen("load", String(i))}" ${data}><circle cx="${c.x}" cy="${-c.y}" r="${11 * px}"/>
          ${text(c.x + 13 * px, c.y - 16 * px, load.gear ? `${load.moment} N·m` : `${load.force} N against`, "note")}</g>`;
      } else {
        const a = (load.direction * Math.PI) / 180;
        const end = { x: c.x + 30 * px * Math.cos(a), y: c.y + 30 * px * Math.sin(a) };
        const wing = (t) => ({ x: end.x - 8 * px * Math.cos(a + t), y: end.y - 8 * px * Math.sin(a + t) });
        out += `<g class="loadmark${chosen("load", String(i))}" ${data}>${line(c, end, "shaft")}
          ${line(end, wing(0.45), "shaft")}${line(end, wing(-0.45), "shaft")}
          ${text(end.x + 4 * px, end.y, `${load.force} N`, "note")}</g>`;
      }
    });
    for (const [n, c] of Object.entries(p.points)) {
      const data = `data-kind="point" data-id="${n}"`;
      const foot = c.fixed
        ? `<path class="foot" d="M${c.x} ${-c.y} l${-8 * px} ${13 * px} h${16 * px} Z"/>` : "";
      const slides = p.slides.some((s) => s.point === n)
        ? `<rect class="slider" x="${c.x - 8 * px}" y="${-c.y - 6 * px}" width="${16 * px}" height="${12 * px}"/>` : "";
      out += `<g class="point${c.fixed ? " fixed" : ""}${c.bearings ? " bearings" : ""}${chosen("point", n)}" ${data}>
        ${foot}${slides}<circle cx="${c.x}" cy="${-c.y}" r="${5 * px}"/>
        ${text(c.x + 7 * px, c.y + 7 * px, n, "name")}</g>`;
    }
    if (state.from) out += `<circle class="pending" cx="${at(state.from).x}" cy="${-at(state.from).y}" r="${9 * px}"/>`;
    svg.innerHTML = out;
    ghost();
  }

  function ghost() {
    const layer = svg.querySelector(".ghost");
    const { motion, plan: p } = state;
    if (!layer || !motion?.moves) return;
    const f = motion.frames[Math.floor(state.frame) % motion.frames.length];
    const at = (n) => ({ x: f.points[n][0], y: f.points[n][1] });
    let out = "";
    for (const g of p.gears) {
      if (f.gears[g.id] !== undefined) out += gearShape(p.points[g.point], g, f.gears[g.id], "gear");
    }
    for (const l of p.links) out += linkShape(l.points.map(at), 2 * unit(), "bone");
    for (const n of Object.keys(f.points)) out += `<circle cx="${at(n).x}" cy="${-at(n).y}" r="${3 * unit()}"/>`;
    layer.innerHTML = out;
  }

  let last = 0;
  function animate(now) {
    if (!box.isConnected) return;
    if (state.playing && state.motion?.moves && now - last > 33) {
      state.frame = (state.frame + 1) % state.motion.frames.length;
      last = now;
      ghost();
    }
    requestAnimationFrame(animate);
  }

  function fit() {
    const all = Object.values(state.plan.points);
    const reach = Math.max(0, ...state.plan.gears.map((g) => (g.module * (g.teeth + 2)) / 2));
    const xs = all.map((p) => p.x);
    const ys = all.map((p) => -p.y);
    const ratio = (svg.clientHeight || 600) / (svg.clientWidth || 800);
    const pad = 40 + reach;
    const [x0, x1] = all.length ? [Math.min(...xs) - pad, Math.max(...xs) + pad] : [-120, 120];
    const [y0, y1] = all.length ? [Math.min(...ys) - pad, Math.max(...ys) + pad] : [-90, 90];
    const w = Math.max(x1 - x0, (y1 - y0) / ratio, 120);
    state.view = { w, x: (x0 + x1 - w) / 2, y: (y0 + y1 - w * ratio) / 2 };
    draw();
  }

  // ---------------------------------------------------------------- the list at the side

  const field = (label, value, data, unitName = "", placeholder = "") =>
    `<label class="row"><span>${label}</span><input class="input" ${data} value="${esc(value ?? "")}"
      placeholder="${placeholder}" aria-label="${label}${unitName ? `, ${unitName}` : ""}"><i>${unitName}</i></label>`;

  const pick = (label, value, data, options) =>
    `<label class="row"><span>${label}</span><select class="select" ${data}>${options.map(([v, words]) =>
      `<option value="${esc(v)}"${String(v) === String(value) ? " selected" : ""}>${esc(words)}</option>`).join("")}</select></label>`;

  const tick = (label, on, data) =>
    `<label class="row"><span>${label}</span><input type="checkbox" class="switch" ${data}${on ? " checked" : ""}></label>`;

  const row = (kind, id, words, note) =>
    `<li><button type="button" class="item${chosen(kind, id)}" data-pick="${kind}" data-id="${id}">
      <span>${esc(words)}</span><span class="quiet">${esc(note)}</span></button></li>`;

  function chosenPanel() {
    const { plan: p, sel } = state;
    if (!sel) return "";
    if (sel.kind === "point") {
      const c = p.points[sel.id];
      if (!c) return "";
      return `<h3>Point ${sel.id}</h3>${field("X", c.x, 'data-set="x"', "mm")}${field("Y", c.y, 'data-set="y"', "mm")}
        ${tick("Fixed to the frame", c.fixed, 'data-set="fixed"')}
        ${c.fixed ? tick("Shaft in two ball bearings", c.bearings, 'data-set="bearings"') : ""}`;
    }
    if (sel.kind === "link") {
      const l = p.links.find((x) => x.id === sel.id);
      if (!l) return "";
      return `<h3>Link ${l.id}: ${l.points.join(" ")}</h3>
        ${l.points.length === 2 ? field("Length", +length(p, ...l.points).toFixed(3), 'data-set="length"', "mm") : ""}
        <button type="button" class="btn" data-act="grow">Add a point to it</button>
        <button type="button" class="btn" data-act="drive">Motor turns this</button>`;
    }
    if (sel.kind === "gear") {
      const g = p.gears.find((x) => x.id === sel.id);
      if (!g) return "";
      const load = p.loads.find((x) => x.gear === g.id);
      return `<h3>Gear ${g.id} on ${g.point}</h3>${field("Teeth", g.teeth, 'data-set="teeth"')}
        ${field("Module", g.module, 'data-set="module"', "mm")}
        ${field("Resisting torque", load?.moment, 'data-set="moment"', "N·m", "none")}
        <button type="button" class="btn" data-act="drive">Motor turns this</button>`;
    }
    if (sel.kind === "slide") {
      const s = p.slides.find((x) => x.id === sel.id);
      if (!s) return "";
      const hosts = [["", "the frame"], ...p.links.filter((l) => !l.points.includes(s.point))
        .map((l) => [l.id, `link ${l.id} (${l.points.join(" ")})`])];
      return `<h3>Slide at ${s.point}</h3>${field("Angle", +s.angle.toFixed(2), 'data-set="angle"', "deg")}
        ${pick("Line belongs to", s.on ?? "", 'data-set="on"', hosts)}`;
    }
    const load = p.loads[Number(sel.id)];
    if (!load) return "";
    if (load.gear) return `<h3>Torque on gear ${load.gear}</h3>${field("Resisting torque", load.moment, 'data-set="moment"', "N·m")}`;
    return `<h3>Force at ${load.point}</h3>${field("Force", load.force, 'data-set="force"', "N")}
      ${pick("Direction", load.direction === "against" ? "against" : "angle", 'data-set="kind"',
        [["against", "against the motion"], ["angle", "a fixed direction"]])}
      ${load.direction === "against" ? "" : field("Angle (270 is down)", load.direction, 'data-set="direction"', "deg")}`;
  }

  function render() {
    const { plan: p } = state;
    const nothing = !Object.keys(p.points).length;
    const active = document.activeElement;
    const kept = active && side.contains(active) ? active.getAttribute("data-set") ?? active.getAttribute("data-setting") : null;
    const s = p.settings;
    side.innerHTML = `${nothing ? `<h3>Start from</h3><div class="starters">${state.starters.map((x) =>
        `<button type="button" class="item" data-start="${x.id}"><strong>${esc(x.title)}</strong>
          <span class="quiet">${esc(x.blurb)}</span></button>`).join("")}</div>
        ${lastDrawing ? `<button type="button" class="btn" data-act="back">Bring back the last drawing</button>` : ""}` : ""}
      ${state.tool === "gear" ? `<h3>Next gear</h3>${field("Teeth", state.gear.teeth, 'data-next="teeth"')}
        ${field("Module", state.gear.module, 'data-next="module"', "mm")}` : ""}
      <div class="chosen-panel">${chosenPanel()}</div>
      ${nothing ? "" : `<h3>Drawing</h3><ul>
        ${p.links.map((l) => row("link", l.id, `Link ${l.points.join(" ")}${p.drive.link === l.id ? ", motor" : ""}`,
          l.points.length === 2 ? `${+length(p, ...l.points).toFixed(1)} mm` : "plate")).join("")}
        ${p.gears.map((g) => row("gear", g.id, `Gear on ${g.point}${p.drive.gear === g.id ? ", motor" : ""}`,
          `${g.teeth} × ${g.module} mm`)).join("")}
        ${p.slides.map((x) => row("slide", x.id, `Slide at ${x.point}`, `${+x.angle.toFixed(2)} deg`)).join("")}
        ${p.loads.map((x, i) => row("load", String(i), x.gear ? `Torque on gear ${x.gear}` : `Force at ${x.point}`,
          x.gear ? `${x.moment} N·m` : `${x.force} N`)).join("")}
        ${Object.entries(p.points).map(([n, c]) => row("point", n, `${c.fixed ? "Pivot" : "Point"} ${n}`, `${c.x}, ${c.y}`)).join("")}
      </ul>`}
      <h3>Motor and parts</h3>
      ${SETTINGS.map(([key, label, unitName, placeholder]) =>
        field(label, s[key] ?? "", `data-setting="${key}"`, unitName, placeholder)).join("")}
      ${pick("Printed in", s.material, 'data-setting="material"', MATERIALS.map((m) => [m, m]))}
      ${tick("Nothing pushes on it", s.no_load, 'data-setting="no_load"')}
      <p class="quiet small">What is left blank is asked for in Set up before the test can use it.</p>`;
    for (const button of box.querySelectorAll("[data-tool]")) {
      button.setAttribute("aria-pressed", String(button.dataset.tool === state.tool));
    }
    $('[data-act="undo"]').disabled = !state.undo.length;
    $('[data-act="redo"]').disabled = !state.redo.length;
    $('[data-act="copy"]').disabled = !["link", "gear"].includes(state.sel?.kind);
    $('[data-act="delete"]').disabled = !state.sel;
    $('[data-act="play"]').textContent = state.playing ? "Pause" : "Play";
    if (kept) side.querySelector(`[data-set="${kept}"], [data-setting="${kept}"]`)?.focus();
    draw();
    say();
  }

  function say() {
    const tool = TOOLS.find(([id]) => id === state.tool)[3];
    const hint = state.grow ? "Click where the new point of the link goes." : state.from ? "Click where the link ends." : tool;
    const said = state.motion?.said ?? [];
    $(".build-said").innerHTML = `<span class="${state.motion?.moves === false || state.problem ? "warn" : ""}">${
      esc(state.problem || said.join(" ") || (state.motion?.moves ? "It goes right round." : ""))}</span>
      <span class="quiet">${esc(hint)}</span>`;
  }

  // ---------------------------------------------------------------- the pointer

  function hit(event) {
    const el = event.target.closest?.("[data-kind]");
    return el ? { kind: el.dataset.kind, id: el.dataset.id } : null;
  }

  /** The point clicked, or a new one there. */
  function pointAt(event, fixed = false) {
    const found = hit(event);
    if (found?.kind === "point") return found.id;
    const where = toPlan(event);
    const x = snap(where.x, state.step);
    const y = snap(where.y, state.step);
    const same = Object.entries(state.plan.points).find(([, p]) => Math.hypot(p.x - x, p.y - y) < 0.01);
    if (same) return same[0];
    const name = freeName(state.plan.points);
    state.plan.points[name] = { x, y, fixed, bearings: false };
    return name;
  }

  let drag = null;
  svg.addEventListener("pointerdown", (event) => {
    if (event.button > 1) return;
    typing.hidden = true;
    svg.focus();
    const p = state.plan;
    const found = hit(event);
    if (state.tool === "select" && event.button === 0 && !state.grow) {
      const dim = event.target.closest("[data-dim]");
      if (dim) return typeOn(dim);
      state.sel = found;
      if (found?.kind === "point") drag = { point: found.id };
      else if (!found) drag = { pan: [event.clientX, event.clientY], view: { ...state.view } };
      svg.setPointerCapture(event.pointerId);
      render();
      return;
    }
    if (event.button === 1) {
      drag = { pan: [event.clientX, event.clientY], view: { ...state.view } };
      svg.setPointerCapture(event.pointerId);
      return;
    }
    if (state.grow) {
      const link = p.links.find((l) => l.id === state.grow);
      const name = pointAt(event);
      if (link && !link.points.includes(name) && link.points.length < 6) link.points.push(name);
      state.grow = null;
    } else if (state.tool === "pivot") {
      const name = pointAt(event, true);
      p.points[name].fixed = true;
      state.sel = { kind: "point", id: name };
    } else if (state.tool === "link") {
      const name = pointAt(event);
      if (!state.from) state.from = name;
      else if (name !== state.from) {
        const id = freeId(p.links);
        p.links.push({ id, points: [state.from, name] });
        state.sel = { kind: "link", id };
        state.from = null;
        if (!p.drive.link && !p.drive.gear && (p.points[p.links.at(-1).points[0]].fixed || p.points[name].fixed)) {
          p.drive = { link: id };
        }
      }
    } else if (state.tool === "slide") {
      if (found?.kind === "point" && !p.points[found.id].fixed && !p.slides.some((s) => s.point === found.id)) {
        const id = freeId(p.slides);
        p.slides.push({ id, point: found.id, on: null, angle: 0 });
        state.sel = { kind: "slide", id };
      }
    } else if (state.tool === "gear") {
      const id = freeId(p.gears);
      let name = found?.kind === "point" && p.points[found.id].fixed ? found.id : null;
      if (found?.kind === "gear") name = p.gears.find((g) => g.id === found.id).point;
      if (!name) {
        const where = toPlan(event);
        const at = meshSnap(p, { x: snap(where.x, state.step), y: snap(where.y, state.step) },
          state.gear.teeth, state.gear.module);
        name = freeName(p.points);
        p.points[name] = { x: at.x, y: at.y, fixed: true, bearings: false };
      }
      p.gears.push({ id, point: name, teeth: state.gear.teeth, module: state.gear.module });
      if (!p.drive.link && !p.drive.gear) p.drive = { gear: id };
      state.sel = { kind: "gear", id };
    } else if (state.tool === "motor") {
      if (found?.kind === "link" || found?.kind === "gear") p.drive = { [found.kind]: found.id };
    } else if (state.tool === "load") {
      if (found?.kind === "point" && !p.points[found.id].fixed) {
        p.loads.push({ point: found.id, force: 5, direction: "against" });
        state.sel = { kind: "load", id: String(p.loads.length - 1) };
      } else if (found?.kind === "gear") {
        p.loads.push({ gear: found.id, moment: 0.1 });
        state.sel = { kind: "load", id: String(p.loads.length - 1) };
      }
    }
    changed();
  });

  svg.addEventListener("pointermove", (event) => {
    if (!drag) return;
    if (drag.pan) {
      state.view.x = drag.view.x - (event.clientX - drag.pan[0]) * unit();
      state.view.y = drag.view.y - (event.clientY - drag.pan[1]) * unit();
      draw();
      return;
    }
    const where = toPlan(event);
    const c = state.plan.points[drag.point];
    const x = snap(where.x, state.step);
    const y = snap(where.y, state.step);
    if (x === c.x && y === c.y) return;
    c.x = x;
    c.y = y;
    state.motion = null;
    draw();
  });

  svg.addEventListener("pointerup", () => {
    const moved = drag?.point;
    drag = null;
    if (moved) changed();
  });

  svg.addEventListener("wheel", (event) => {
    event.preventDefault();
    const at = toPlan(event);
    const k = Math.exp(Math.sign(event.deltaY) * 0.15);
    const w = Math.min(4000, Math.max(40, state.view.w * k));
    const f = w / state.view.w;
    state.view = { w, x: at.x + (state.view.x - at.x) * f, y: -at.y + (state.view.y + at.y) * f };
    draw();
  }, { passive: false });

  // A size typed on the drawing.
  function typeOn(label) {
    const { dim, id } = label.dataset;
    const input = typing.querySelector("input");
    const r = label.getBoundingClientRect();
    const home = typing.parentElement.getBoundingClientRect();
    typing.style.left = `${r.left - home.left - 8}px`;
    typing.style.top = `${r.top - home.top - 6}px`;
    typing.hidden = false;
    state.sel = { kind: dim, id };
    const link = dim === "link" && state.plan.links.find((l) => l.id === id);
    const gear = dim === "gear" && state.plan.gears.find((g) => g.id === id);
    input.value = link ? +length(state.plan, ...link.points).toFixed(3) : gear.teeth;
    typing.onsubmit = (event) => {
      event.preventDefault();
      typing.hidden = true;
      const value = Number(input.value.replace(",", "."));
      if (value > 0 && link) setLength(state.plan, link, value);
      if (value >= 8 && gear) gear.teeth = Math.round(value);
      changed();
    };
    render();
    setTimeout(() => input.select(), 0);
  }

  // ---------------------------------------------------------------- the side list

  side.addEventListener("change", (event) => {
    const el = event.target;
    const p = state.plan;
    const value = el.type === "checkbox" ? el.checked : el.value.trim();
    const number = Number(String(value).replace(",", "."));
    const good = value !== "" && Number.isFinite(number);
    if (el.dataset.next) {
      if (good && number > 0) state.gear[el.dataset.next] = el.dataset.next === "teeth" ? Math.round(number) : number;
      return render();
    }
    if (el.dataset.setting) {
      const key = el.dataset.setting;
      if (key === "material" || key === "no_load") p.settings[key] = value;
      else if (good) p.settings[key] = number;
      else if (value === "" && (key === "torque" || key === "life")) p.settings[key] = "";
      return changed();
    }
    const key = el.dataset.set;
    const { kind, id } = state.sel ?? {};
    if (!key) return;
    if (kind === "point") {
      if (key === "fixed" || key === "bearings") p.points[id][key] = value;
      else if (good) p.points[id][key] = number;
    } else if (kind === "link" && good && number > 0) setLength(p, p.links.find((l) => l.id === id), number);
    else if (kind === "gear") {
      const gear = p.gears.find((g) => g.id === id);
      if (key === "moment") {
        p.loads = p.loads.filter((l) => l.gear !== id);
        if (good && number > 0) p.loads.push({ gear: id, moment: number });
      } else if (good && number > 0) gear[key] = key === "teeth" ? Math.round(number) : number;
    } else if (kind === "slide") {
      const slide = p.slides.find((s) => s.id === id);
      if (key === "on") slide.on = value || null;
      else if (good) slide.angle = number;
    } else if (kind === "load") {
      const load = p.loads[Number(id)];
      if (key === "kind") load.direction = value === "against" ? "against" : 270;
      else if (good) load[key] = number;
    }
    changed();
  });

  // ---------------------------------------------------------------- commands of this window

  async function write() {
    const reply = await post("build", { plan: state.plan, name: $("[data-name]").value });
    if (!reply.ok) {
      state.problem = reply.error;
      say();
      return null;
    }
    return reply;
  }

  function close() {
    if (snapshot() !== first && Object.keys(state.plan.points).length) lastDrawing = snapshot();
    box.close();
    box.remove();
  }

  const actions = {
    close,
    fit,
    undo: () => step(state.undo, state.redo),
    redo: () => step(state.redo, state.undo),
    delete: () => {
      remove(state.plan, state.sel);
      state.sel = null;
      changed();
    },
    copy: () => {
      state.sel = copy(state.plan, state.sel, state.step);
      changed();
    },
    play: () => {
      state.playing = !state.playing;
      render();
    },
    grow: () => {
      state.grow = state.sel.id;
      say();
    },
    drive: () => {
      state.plan.drive = { [state.sel.kind]: state.sel.id };
      changed();
    },
    back: () => {
      state.plan = JSON.parse(lastDrawing);
      changed();
      fit();
    },
    zip: async () => {
      const made = await write();
      if (!made) return;
      const reply = await post("design_zip", { files: made.files });
      if (!reply.ok) return;
      const bytes = Uint8Array.from(atob(reply.data), (c) => c.charCodeAt(0));
      const link = Object.assign(document.createElement("a"), {
        href: URL.createObjectURL(new Blob([bytes], { type: "application/zip" })),
        download: `${fileName($("[data-name]").value)}.zip`,
      });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 4000);
      state.problem = "";
      app.say(`Saved ${link.download}`);
    },
    open: async () => {
      const button = $('[data-act="open"]');
      button.disabled = true;
      const made = await write();
      button.disabled = false;
      if (!made) return;
      lastDrawing = snapshot();
      close();
      if (await app.openImported(made.files, made.main)) app.say(made.said.join(" "));
    },
  };

  box.addEventListener("click", (event) => {
    const el = event.target.closest("button");
    if (!el) return;
    if (el.dataset.tool) {
      state.tool = el.dataset.tool;
      state.from = state.grow = null;
      render();
    } else if (el.dataset.act) actions[el.dataset.act]?.();
    else if (el.dataset.pick) {
      state.sel = { kind: el.dataset.pick, id: el.dataset.id };
      render();
      side.querySelector(`[data-pick="${state.sel.kind}"][data-id="${state.sel.id}"]`)?.focus();
    } else if (el.dataset.start) {
      const found = state.starters.find((x) => x.id === el.dataset.start);
      state.plan = structuredClone(found.plan);
      $("[data-name]").value = found.title;
      changed();
      fit();
    }
  });
  $("[data-step]").addEventListener("change", (event) => (state.step = Number(event.target.value)));

  box.addEventListener("cancel", (event) => {
    event.preventDefault();
    if (state.from || state.grow) state.from = state.grow = null;
    else if (!typing.hidden) typing.hidden = true;
    else if (state.sel) state.sel = null;
    else return close();
    render();
  });

  box.addEventListener("keydown", (event) => {
    event.stopPropagation();
    if (event.target.matches("input, select")) return;
    const key = event.key.toLowerCase();
    const command = event.ctrlKey || event.metaKey;
    const tool = !command && TOOLS.find(([, k]) => k.toLowerCase() === key);
    const arrows = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, 1], arrowdown: [0, -1] };
    if (command && key === "z") event.shiftKey ? actions.redo() : actions.undo();
    else if (command && key === "y") actions.redo();
    else if (command && key === "d") state.sel && actions.copy();
    else if (command && key === "s") actions.zip();
    else if (tool) {
      state.tool = tool[0];
      state.from = state.grow = null;
      render();
    } else if (key === "delete" || key === "backspace") state.sel && actions.delete();
    else if (key === " " && !event.target.matches("button")) actions.play();
    else if (arrows[key] && state.sel?.kind === "point" && event.target === svg) {
      const c = state.plan.points[state.sel.id];
      c.x += arrows[key][0] * state.step;
      c.y += arrows[key][1] * state.step;
      changed();
    } else return;
    event.preventDefault();
  });

  const watch = new ResizeObserver(() => draw());
  box.addEventListener("close", () => watch.disconnect());
  box.showModal();
  watch.observe(svg);
  svg.focus();
  render();
  fit();
  if (Object.keys(state.plan.points).length) ask();
  requestAnimationFrame(animate);
  post("build_starters", {}).then((reply) => {
    state.starters = reply.starters ?? [];
    if (box.isConnected) render();
  });
  return box;
}

let lastDrawing = "";

/** Whether the open design was drawn here, so that it can be changed in the plane again. */
export const drawnHere = (app) => Boolean(app.state.files?.[app.state.main]?.includes(`\n${MARK}`));

async function changeHere(app) {
  const reply = await post("build_reopen", { text: app.state.files[app.state.main] });
  if (!reply.ok) return app.say(reply.error);
  const sized = Object.keys(app.state.params ?? {}).length;
  openBuilder(app, { plan: reply.plan, name: app.state.design.name, changing: true });
  if (sized) app.say("Sizes changed in Properties are not in the drawing. Opening it again leaves them out");
}

export function mountBuild(app) {
  app.provide("newmech", () => openBuilder(app));
  app.provide("changehere", {
    run: () => changeHere(app),
    can: () => drawnHere(app) || "Only for a mechanism drawn here",
  });
}
