// The viewport and what floats over it: tools, the key, labels and the damage illustration.

import { icon } from "./icons.js";
import { rampCss, risk, riskLevel } from "./theme.js";
import { duration, nice } from "./text.js";
import { modeName } from "./results.js";
import { plannedLoads } from "./planned.js";
import { damageAt } from "./timeline.js";
import { split } from "./solid.js";
import { Viewer } from "./viewer.js";

const MODES = [
  ["solid", "solid", "Solid", "The parts as designed"],
  ["risk", "risk", "Risk", "Painted by how near each place is to failing"],
  ["xray", "xray", "See through", "Parts made clear, so that joints and forces show"],
];
const SHOWN_TAGS = 5;

export function mountStage({ strip, view: root, status }, app, start) {
  root.append(start);
  let viewer;
  try {
    viewer = new Viewer(root);
  } catch {
    const note = `<p class="toast bad" style="position:static;transform:none">This browser cannot draw in 3D
        (WebGL is off). Results still work; turn on hardware acceleration to see the model.</p>`;
    start.querySelector(".start-in").insertAdjacentHTML("beforebegin", note);
    app.on("design", () => {
      if (start.isConnected) start.outerHTML = `<div class="start">${note}</div>`;
    });
    return null;
  }
  const tools = toolbar(strip, app, viewer);
  const key = legend(root);
  const life = lifeShow(app, viewer, (text) => {
    stamp.hidden = !text;
    stamp.textContent = text ?? "";
  });
  const canvas = viewer.canvas;
  canvas.hidden = true;
  const stamp = document.createElement("div");
  stamp.className = "stamp";
  stamp.hidden = true;
  root.append(stamp);

  const paint = () => {
    const { design, stale } = app.state;
    const result = stale ? null : app.state.result; // old colours would pass for new ones
    if (!design) return;
    const whole = app.clock.mode === "life" && result;
    const places = result ? spots(app, viewer, whole ? app.clock.life : null) : [];
    viewer.setRisk(places);
    viewer.setGlow(Object.fromEntries(places.filter((p) => p.joint).map((p) => [p.joint, { value: p.value, css: rampCss(p.value) }])));
    viewer.setJointColors(jointColors(app));
    key.show({ risk: Boolean(result) && viewer.options.mode === "risk", forces: viewer.options.forces && result, life: whole });
  };

  app.on("design", ({ fresh }) => {
    if (!fresh) return;
    start.hidden = true;
    canvas.hidden = tools.hidden = true; // until the parts of this design are drawn
  });
  app.on("solids", ({ changed }) => {
    const { design, result } = app.state;
    canvas.hidden = tools.hidden = false;
    viewer.setDesign(design, app.solids, { keepView: changed });
    if (result && changed && !app.state.stale) {
      viewer.setMotion(result.motion);
      viewer.setLoads(result.loads);
    } else {
      plan();
    }
    paint();
  });
  /** Before a test, or after a change, only the loads that the setup states are known. */
  const plan = () => {
    const { design, loadcase, result, stale } = app.state;
    if (!design || (result && !stale)) return;
    const applied = plannedLoads(design, loadcase, design.motion);
    viewer.setLoads(applied.length ? { applied } : null);
  };
  app.on("loadcase", plan);
  app.on("motion", (motion) => {
    viewer.setMotion(motion);
    plan();
  });
  app.on("result", (what) => {
    const { result, stale } = app.state;
    if (what?.ran) {
      viewer.setMotion(result.motion);
      viewer.setLoads(result.loads);
      viewer.setOptions({ mode: "risk", joints: false });
      viewer.fit();
    } else if (!result || stale) {
      plan();
    }
    if ((!result || stale) && viewer.options.mode === "risk") viewer.setOptions({ mode: "solid", joints: true });
    viewer.setTags(result && !stale ? tags(app) : []);
    life.reset();
    tools.update();
    paint();
  });
  app.on("select", (ref) => {
    const place = ref?.kind === "mode" ? app.state.result?.places[ref.name] : null;
    const shown = place ? { kind: place.kind === "body" ? "body" : "joint", name: place.kind === "body" ? place.body : place.name } : ref;
    viewer.select(shown);
    if (place && shown) viewer.focus(shown.name in jointsOf(app) || shown.kind === "body" ? shown : { name: place.body });
    markTags(root, ref, "selected");
  });
  app.on("hover", (ref) => {
    markTags(root, ref, "lit");
    const place = ref?.kind === "mode" ? app.state.result?.places[ref.name] : null;
    viewer.hover(place ? { kind: place.kind === "body" ? "body" : "joint", name: place.kind === "body" ? place.body : place.name } : ref);
  });
  app.on("visibility", ({ body, visible }) => viewer.setVisible(body, visible));
  app.on("theme", () => {
    viewer.setTheme();
    viewer.setOptions({});
  });
  app.on("fit", () => viewer.fit());
  app.on("shown", paint);

  let picking = null;
  addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !picking) return;
    picking.done(null);
    picking = null;
    toast(root, null);
  });
  app.on("pick", (ask) => {
    picking = ask;
    viewer.setOptions({ joints: true });
    toast(root, `Click a ${ask.want} in the model, or press Esc to stop`);
  });
  viewer.on("pick", (ref) => {
    if (picking) {
      if (ref?.kind !== picking.want) return;
      picking.done(ref);
      picking = null;
      toast(root, null);
      return;
    }
    app.select(ref);
  });
  viewer.on("hover", (ref) => app.hover(ref));

  const note = document.createElement("div");
  note.className = "float fitnote";
  note.hidden = true;
  note.innerHTML = `<p></p><button class="btn ghost icon" aria-label="Hide this note">${icon("close")}</button>`;
  note.querySelector("button").addEventListener("click", () => (note.hidden = true));
  root.append(note);
  app.on("overlaps", (found) => {
    note.hidden = !found.length;
    const pairs = found.slice(0, 3).map(({ a, b }) => `${nice(a)} and ${nice(b)}`);
    const more = found.length > 3 ? `, and ${found.length - 3} more pairs` : "";
    note.firstElementChild.textContent = `Parts run into each other: ${pairs.join(", ")}${more}. The test does not look at this.`;
  });

  let shown = null;
  app.on("busy", (text) => {
    if (text || !root.querySelector(".toast.live.bad:not([hidden])")) toast(root, text);
  });
  // On the start page nothing else says what went wrong, so there the message stays.
  app.on("error", (error) => toast(root, error?.message, { bad: true, stay: app.state.design ? 7000 : 0 }));

  clockwork(app, (t) => viewer.setPhase(t), () => Boolean(viewer.broken));
  app.on("clock", (change) => {
    if ("t" in change && !app.clock.playing) viewer.setPhase(app.clock.t);
    if (("life" in change || "mode" in change) && app.state.result) {
      const step = `${app.clock.mode} ${app.clock.life}`;
      if (step === shown) return;
      shown = step;
      paint();
      life.at(app.clock.mode === "life" ? app.clock.life : null);
    }
  });
  app.viewer = viewer;
  return viewer;
}

// ------------------------------------------------------------------ playing

/** Move the mechanism while the clock plays. It stands still once a part has broken. */
function clockwork(app, draw, stopped) {
  const { clock } = app;
  let last = null;
  const tick = (now) => {
    if (!clock.playing) {
      last = null;
      return;
    }
    const dt = Math.min(0.1, (now - (last ?? now)) / 1000);
    last = now;
    const motion = (app.state.stale && app.state.design?.motion) || (app.state.result ?? app.state.design)?.motion;
    if (motion && !stopped()) {
      const t = (clock.t + (dt * clock.speed) / motion.period) % 1;
      clock.t = t;
      draw(t);
      app.emit("frame", t);
    }
    requestAnimationFrame(tick);
  };
  app.on("clock", (change) => {
    if (change.playing && last === null) requestAnimationFrame(tick);
  });
}

// ------------------------------------------------------------------ risk and labels

/** A joint's place and axis when the cycle begins. */
function jointAt(app, name) {
  const track = app.state.result?.motion.joints[name];
  if (track) return { pos: track.pos[0], axis: axisOf(track.quat[0]) };
  const joint = jointsOf(app)[name];
  return { pos: joint.pos, axis: axisOf(joint.quat) };
}

/** How far a point is from a line. */
function offAxis(point, { pos, axis }) {
  const v = point.map((x, i) => x - pos[i]);
  const along = v.reduce((sum, x, i) => sum + x * axis[i], 0);
  return Math.hypot(...v.map((x, i) => x - along * axis[i]));
}

const jointsOf = (app) => Object.fromEntries(app.state.design.joints.map((j) => [j.name, j]));

/** Where to paint, and how strongly: by reserve, or by damage after some hours of running. */
function spots(app, viewer, hours) {
  const { result } = app.state;
  const joints = jointsOf(app);
  const wanted = result.report.life_wanted.value;
  const worst = new Map();
  for (const row of result.report.ranking) {
    const place = result.places[row.mode];
    if (!place || place.kind === "drive") continue; // a stall says nothing of the joint that turns
    const value = hours == null ? risk(row.reserve.median) : 0.95 * Math.min(1.05, damageAt(row, hours, wanted));
    const id = `${place.kind} ${place.name}`;
    if (value > (worst.get(id)?.value ?? -1)) worst.set(id, { place, value });
  }
  const out = [];
  const size = viewer.size;
  for (const { place, value } of worst.values()) {
    const mesh = place.kind === "mesh" && app.state.design.meshes.find((m) => m.name === place.name);
    if (mesh) {
      // Every tooth takes its turn, so the whole rim is painted.
      for (const [name, part] of [[mesh.joint_a, mesh.part_a], [mesh.joint_b, mesh.part_b]]) {
        const line = jointAt(app, name);
        const ring = offAxis(place.at, line);
        out.push({ at: line.pos, axis: line.axis, half: 1, bodies: [part || joints[name].child], core: 0, ring, reach: size * 0.022, value });
      }
      continue;
    }
    const joint = place.kind === "body" ? null : joints[place.name];
    const d = joint?.measured?.d ?? size * 0.03;
    const long = joint?.measured?.length ?? size * 0.03;
    const whole = place.kind === "body";
    out.push({
      at: place.at,
      joint: joint?.name,
      bodies: joint ? [joint.parent, joint.child] : [place.body],
      axis: joint ? jointAt(app, place.name).axis : [0, 0, 1],
      half: joint ? long / 2 : 0,
      core: joint ? d / 2 : 0,
      reach: whole ? size * 0.16 : Math.max(size * 0.045, d * 0.9),
      value,
    });
  }
  return out;
}

function axisOf([x, y, z, w]) {
  return [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)];
}

function jointColors(app) {
  const { result, stale } = app.state;
  const out = {};
  if (!result || stale) return out;
  for (const row of result.report.ranking) {
    const place = result.places[row.mode];
    const name = place?.kind === "joint" ? place.name : null;
    if (!name) continue;
    const value = risk(row.reserve.median);
    if (value > (out[name]?.value ?? -1)) out[name] = { value, css: rampCss(value) };
  }
  return Object.fromEntries(Object.entries(out).map(([k, v]) => [k, v.css]));
}

/** One label for each place, numbered as in the ranking, worst first. */
function tags(app) {
  const { report, places } = app.state.result;
  const groups = new Map();
  for (const row of report.ranking) {
    const place = places[row.mode];
    if (!place?.at) continue;
    const id = `${place.kind} ${place.name}`;
    if (!groups.has(id) && groups.size >= SHOWN_TAGS) continue;
    if (!groups.has(id)) groups.set(id, { place, rows: [] });
    groups.get(id).rows.push(row);
  }
  return [...groups.values()]
    .filter(({ rows }) => rows[0].rank <= 3 || rows.some((r) => r.fail_share > 0.05))
    .map(({ place, rows }) => {
      const first = rows[0];
      const el = document.createElement("button");
      const reserve = Math.min(...rows.map((r) => r.reserve.median ?? Infinity));
      el.className = `tag ${riskLevel(Number.isFinite(reserve) ? reserve : null)}`;
      el.innerHTML = `<span class="badge"></span><span class="what"></span>`;
      el.querySelector(".badge").textContent = first.rank;
      el.querySelector(".what").textContent = modeName(first);
      el.dataset.modes = rows.map((r) => r.mode).join(" ");
      el.addEventListener("click", () => app.select({ kind: "mode", name: first.mode }));
      el.addEventListener("pointerenter", () => app.hover({ kind: "mode", name: first.mode }));
      el.addEventListener("pointerleave", () => app.hover(null));
      el.title = el.textContent;
      el.classList.toggle("short", first.rank > 1);
      return { on: place.on ?? place.body, at: place.at, el, clear: first.rank === 1 };
    });
}

function markTags(root, ref, name) {
  for (const el of root.querySelectorAll(".tag[data-modes]")) {
    el.classList.toggle(name, ref?.kind === "mode" && el.dataset.modes.split(" ").includes(ref.name));
  }
}

// ------------------------------------------------------------------ what the damage looks like

/** Whether a failure parts a link or shaft in two, or its eye. Crushing, wear and bending do not. */
function snaps(app, row) {
  const place = app.state.result.places[row.mode];
  if (!place || !/crack|tear/.test(row.title)) return false;
  return place.kind === "body" || /\beye\b/.test(row.title);
}

/** Breaks the first part to snap once the clock passes its median life. */
function lifeShow(app, viewer, say) {
  let broken = null;
  const tell = (row) => {
    const when = row?.life.median > 0 ? "after" : "on the";
    say(row ? `${modeName(row)}, ${when} ${duration(row.life.median)}. An illustration from the median estimate.` : null);
  };
  const crack = (row) => {
    const place = app.state.result.places[row.mode];
    const entry = viewer.bodies.get(place?.body);
    const shape = entry?.body.shape;
    if (!shape) return;
    const { min, max } = entry.solid.bounds;
    const spans = [0, 1, 2].map((i) => max[i] - min[i]);
    const long = spans.indexOf(Math.max(...spans));
    const normal = [0, 1, 2].map((i) => +(i === long));
    const at = viewer.toBody(place.body, place.at);
    // At the very end of the part there is nothing to split, so stay a little inside.
    at[long] = Math.min(Math.max(at[long], min[long] + spans[long] * 0.12), max[long] - spans[long] * 0.12);
    const halves = split(shape, { normal, offset: at[long] });
    if (halves.some((h) => !h.triangles)) return;
    const across = (long + 1) % 3;
    const origin = [...at];
    origin[across] = max[across];
    viewer.breakBody(place.body, halves, normal, origin, viewer.size * 0.05);
  };
  return {
    reset() {
      broken = null;
      viewer.mend();
      say(null);
    },
    at(hours) {
      const { ranking, life_wanted } = app.state.result.report;
      const gone = hours == null ? [] : ranking
        .filter((r) => r.fail_share >= 0.5 && damageAt(r, hours, life_wanted.value) >= 1)
        .sort((a, b) => (a.life.median ?? Infinity) - (b.life.median ?? Infinity));
      const row = gone.find((r) => snaps(app, r));
      tell(row ?? gone[0]);
      if ((row?.mode ?? null) === broken) return;
      broken = row?.mode ?? null;
      viewer.mend();
      if (!row) return;
      try {
        crack(row);
      } catch {
        broken = row.mode; // the drawing is a bonus; the figures stand without it
      }
    },
  };
}

// ------------------------------------------------------------------ tools and key

function toolbar(root, app, viewer) {
  const top = document.createElement("div");
  top.className = "float top";
  top.hidden = true;
  const toggle = (name, label) =>
    `<button class="btn ghost icon" data-toggle="${name}" aria-label="${label}" title="${label}">${icon(name === "forces" ? "force" : name === "joints" ? "joint" : name === "paths" ? "path" : name)}</button>`;
  top.innerHTML = `
    <div class="seg" role="group" aria-label="How parts are drawn">${MODES.map(
      ([id, , text, title]) => `<button data-mode="${id}" title="${title}">${text}</button>`,
    ).join("")}</div>
    <span class="sep"></span>
    ${toggle("forces", "Forces")}${toggle("joints", "Joints")}${toggle("paths", "Paths of the joints")}
    <span class="sep"></span>
    <label class="row small" title="Pull the parts apart">${icon("explode")}<input type="range" min="0" max="1" step="0.01" value="0" data-explode aria-label="Pull the parts apart" style="width:74px"></label>
    ${toggle("section", "Cut the model open")}
    <span class="row small" data-cut hidden><select class="select" data-axis aria-label="Cut across" style="width:58px"><option value="x">x</option><option value="y" selected>y</option><option value="z">z</option></select><input type="range" min="0" max="1" step="0.005" value="0.5" data-at aria-label="Where to cut" style="width:90px"></span>`;
  const side = document.createElement("div");
  side.className = "float side";
  side.hidden = true;
  side.innerHTML = [["fit", "Whole model (F)"], ["top", "From above"], ["front", "From the front"], ["right", "From the right"], ["camera", "Save a picture"]]
    .map(([name, label]) => `<button class="btn ghost icon" data-look="${name}" aria-label="${label}" title="${label}">${icon(name)}</button>`)
    .join("");
  root.append(top, side);

  const o = viewer.options;
  const cut = () => ({ axis: top.querySelector("[data-axis]").value, at: Number(top.querySelector("[data-at]").value) });
  const update = () => {
    for (const b of top.querySelectorAll("[data-mode]")) {
      b.setAttribute("aria-pressed", String(b.dataset.mode === o.mode));
      if (b.dataset.mode === "risk") b.disabled = !app.state.result || app.state.stale;
    }
    for (const b of top.querySelectorAll("[data-toggle]")) {
      b.setAttribute("aria-pressed", String(Boolean(o[b.dataset.toggle])));
    }
    top.querySelector("[data-cut]").hidden = !o.section;
  };
  top.addEventListener("click", (e) => {
    const { mode, toggle: name } = e.target.closest("button")?.dataset ?? {};
    if (mode) viewer.setOptions({ mode });
    if (name === "section") viewer.setOptions({ section: o.section ? null : cut() });
    else if (name) viewer.setOptions({ [name]: !o[name] });
    if (mode || name) app.emit("shown");
    update();
  });
  top.addEventListener("input", (e) => {
    if (e.target.matches("[data-explode]")) viewer.setOptions({ explode: Number(e.target.value) });
    if (e.target.matches("[data-at], [data-axis]")) viewer.setOptions({ section: cut() });
  });
  side.addEventListener("click", (e) => {
    const look = e.target.closest("[data-look]")?.dataset.look;
    if (look === "fit") viewer.fit();
    else if (look === "camera") picture(viewer, app);
    else if (look) viewer.look(look);
  });
  return {
    update,
    get hidden() {
      return top.hidden;
    },
    set hidden(value) {
      top.hidden = side.hidden = value;
      update();
    },
  };
}

function picture(viewer, app) {
  const link = document.createElement("a");
  link.href = viewer.picture();
  link.download = `${app.state.design.name}.png`;
  link.click();
}

function legend(root) {
  const box = document.createElement("div");
  box.className = "float key";
  box.hidden = true;
  const stops = Array.from({ length: 11 }, (_, i) => `${rampCss(i / 10)} ${i * 10}% ${(i + 1) * 9.09}%`).join(",");
  box.innerHTML = `
    <div data-part="risk"><div class="small muted" data-title></div>
      <div class="scale" style="margin:6px 0 4px;background:linear-gradient(90deg,${stops})"></div>
      <div class="ends"><span data-low></span><span data-high></span></div>
      <div class="row unchecked"><i class="swatch"></i>grey: not checked</div></div>
    <div data-part="forces" class="row" style="flex-wrap:wrap;gap:4px 12px">
      <span class="row" style="gap:6px"><i class="swatch" style="background:#ff9a3c"></i>load</span>
      <span class="row" style="gap:6px"><i class="swatch" style="background:#45c4f0"></i>force at a joint</span>
      <span class="row" style="gap:6px"><i class="swatch" style="background:#b58cff"></i>drive torque</span></div>`;
  root.append(box);
  const $ = (s) => box.querySelector(s);
  return {
    show({ risk: painted, forces, life }) {
      box.hidden = !painted && !forces;
      $("[data-part=risk]").hidden = !painted;
      $("[data-part=forces]").hidden = !forces;
      $("[data-title]").textContent = life ? "Damage and heat so far" : "How near to failing";
      $("[data-low]").textContent = life ? "0%" : "10x or more";
      $("[data-high]").textContent = life ? "limit" : "fails";
    },
  };
}

function toast(root, text, { bad = false, stay = 0 } = {}) {
  let box = root.querySelector(".toast.live");
  if (!box) {
    box = document.createElement("div");
    box.className = "toast live";
    box.setAttribute("role", "status");
    root.append(box);
  }
  clearTimeout(box.timer);
  box.hidden = !text;
  box.classList.toggle("bad", bad);
  box.textContent = text ?? "";
  if (stay) box.timer = setTimeout(() => (box.hidden = true), stay);
}
