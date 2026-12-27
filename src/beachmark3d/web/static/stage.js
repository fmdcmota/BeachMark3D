// The model and what belongs to it: the strip of tools above, labels, the key, messages and
// the status bar below.

import { icon } from "./icons.js";
import { rampCss, risk, stateClass } from "./theme.js";
import { cap, duration, esc, fmt, nice } from "./text.js";
import { modeName } from "./results.js";
import { plannedLoads } from "./planned.js";
import { damageAt } from "./timeline.js";
import { split } from "./solid.js";
import { PAINTED, legend } from "./legend.js";
import { Viewer } from "./viewer.js";

const SHOWN_TAGS = 5;
const NO_WEBGL = "This browser cannot draw in 3D (WebGL is off). Results still work; turn on " +
  "hardware acceleration to see the model.";

export function mountStage({ strip, view: root, status }, app, start) {
  root.append(start);
  const messages = messageBars(root, app);
  let viewer;
  try {
    viewer = new Viewer(root);
  } catch {
    viewer = null;
  }
  const bar = statusBar(status, app, () => viewer);
  app.on("design", () => (start.hidden = true));
  if (!viewer) {
    messages.fixed(NO_WEBGL);
    return null;
  }
  const tools = toolbar(strip, app, viewer);
  const key = legend(root);
  const life = lifeShow(app, viewer, messages.illustration);
  const canvas = viewer.canvas;
  canvas.hidden = true;

  /** The key lists only what is on screen. */
  const explain = () => {
    const { design, stale } = app.state;
    const { mode, forces, explode } = viewer.options;
    const painted = !stale && app.state.result && mode === "risk";
    const loads = forces && !explode && !canvas.hidden ? viewer.loads : null;
    const turns = design?.joints.find((j) => j.name === viewer.motion?.drive?.joint)?.kind !== "prismatic";
    key.show({
      painted: painted && !canvas.hidden ? (app.clock.mode === "life" ? "life" : "risk") : null,
      arrows: [
        loads?.applied.some((l) => l.force?.some((f) => Math.hypot(...f) > 0)) && "load",
        Object.keys(loads?.joints ?? {}).length && "joint",
        loads?.effort && viewer.motion?.drive && turns && "torque",
      ].filter(Boolean),
    });
  };

  const paint = () => {
    const { design, stale } = app.state;
    const result = stale ? null : app.state.result; // old colours would pass for new ones
    if (!design) return;
    const whole = app.clock.mode === "life" && result;
    const places = result ? spots(app, viewer, whole ? app.clock.life : null) : [];
    viewer.setRisk(places);
    viewer.setGlow(Object.fromEntries(places.filter((p) => p.joint).map((p) => [p.joint, { value: p.value, css: rampCss(p.value) }])));
    viewer.setJointColors(jointColors(app));
    explain();
    bar.update();
  };

  app.on("design", ({ fresh }) => {
    if (!fresh) return;
    canvas.hidden = true; // until the parts of this design are drawn
    tools.wait(true);
    explain();
  });
  app.on("solids", ({ changed }) => {
    const { design, result } = app.state;
    canvas.hidden = false;
    tools.wait(false);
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
    explain();
  };
  app.on("loadcase", plan);
  app.on("motion", (motion) => {
    viewer.setMotion(motion);
    plan();
    bar.update();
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
    markTags(root, viewer, app.state.selected, "selected");
    life.reset();
    tools.update();
    paint();
  });
  app.on("select", (ref) => {
    const place = ref?.kind === "mode" ? app.state.result?.places[ref.name] : null;
    const shown = place ? { kind: place.kind === "body" ? "body" : "joint", name: place.kind === "body" ? place.body : place.name } : ref;
    markTags(root, viewer, ref, "selected");
    viewer.select(shown);
    if (place && shown) viewer.focus(shown.name in jointsOf(app) || shown.kind === "body" ? shown : { name: place.body });
  });
  app.on("hover", (ref) => {
    markTags(root, viewer, ref, "lit");
    const place = ref?.kind === "mode" ? app.state.result?.places[ref.name] : null;
    viewer.hover(place ? { kind: place.kind === "body" ? "body" : "joint", name: place.kind === "body" ? place.body : place.name } : ref);
  });
  app.on("visibility", ({ body, visible }) => viewer.setVisible(body, visible));
  app.on("theme", () => {
    viewer.setTheme();
    viewer.setOptions({});
  });
  app.on("view", () => {
    viewer.setOptions({ grid: app.state.view.grid !== false });
    bar.update();
  });
  app.on("fit", () => viewer.fit());
  app.on("picture", () => picture(viewer, app));
  app.on("shown", paint);

  let picking = null;
  const picked = (ref) => {
    picking.done(ref);
    picking = null;
    messages.pick(null);
  };
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && picking) picked(null);
  });
  app.on("pick", (ask) => {
    picking = ask;
    viewer.setOptions({ joints: true });
    tools.update();
    messages.pick(`Click a ${ask.want} in the model, or press Esc to stop`, () => picked(null));
  });
  viewer.on("pick", (ref) => {
    if (!picking) app.select(ref);
    else if (ref?.kind === picking.want) picked(ref);
  });
  viewer.on("hover", (ref) => app.hover(ref));

  let shown = null;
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
    const value = hours == null ? risk(row.reserve.median) : PAINTED * Math.min(1.05, damageAt(row, hours, wanted));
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
      const state = stateClass(Number.isFinite(reserve) ? reserve : null);
      el.className = ["tag", state, first.rank === 1 && "first"].filter(Boolean).join(" ");
      el.innerHTML = `<span class="num">${first.rank}</span><span class="what">${esc(modeName(first))}</span>`;
      el.dataset.modes = rows.map((r) => r.mode).join(" ");
      el.dataset.place = `${place.kind} ${place.kind === "body" ? place.body : place.name}`;
      el.title = `${first.rank}. ${modeName(first)}`;
      el.setAttribute("aria-label", el.title);
      el.addEventListener("click", () => app.select({ kind: "mode", name: first.mode }));
      el.addEventListener("pointerenter", () => app.hover({ kind: "mode", name: first.mode }));
      el.addEventListener("pointerleave", () => app.hover(null));
      return { on: place.on ?? place.body, at: place.at, el, clear: first.rank === 1 };
    });
}

/** Open the labels of what is selected or under the pointer: a failure, or its part or joint. */
function markTags(root, viewer, ref, name) {
  for (const el of root.querySelectorAll(".tag[data-modes]")) {
    const hit = ref?.kind === "mode"
      ? el.dataset.modes.split(" ").includes(ref.name)
      : Boolean(ref) && el.dataset.place === `${ref.kind} ${ref.name}`;
    el.classList.toggle(name, hit);
  }
  viewer.invalidate(); // a label that opens is wider, and may have to move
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

// ------------------------------------------------------------------ the strip above the model

const DRAW = [
  ["solid", "Solid", "The parts as designed"],
  ["risk", "Risk", "Painted by how near each place is to failing"],
  ["xray", "Transparent", "Parts made clear, so that joints and forces show"],
];
const SHOW = [
  ["forces", "Forces", "Arrows for loads, forces at joints and motor torque"],
  ["joints", "Joints", "Where the joints are, and their axes"],
  ["paths", "Paths", "The path of each joint through a cycle"],
];
const LOOKS = [["fit", "Fit"], ["top", "Top"], ["front", "Front"], ["right", "Right"], ["iso", "Isometric"]];

const toolHtml = (data, text, title = "") =>
  `<button type="button" class="tool" ${data} title="${title}" aria-pressed="false">${text}</button>`;

function toolbar(strip, app, viewer) {
  strip.innerHTML = `
    <div class="group" role="group" aria-label="How parts are drawn">${DRAW.map(
      ([id, text, title]) => toolHtml(`data-mode="${id}"`, text, title)).join("")}</div>
    <span class="sep"></span>
    <div class="group" role="group" aria-label="What is shown">${SHOW.map(
      ([id, text, title]) => toolHtml(`data-toggle="${id}"`, text, title)).join("")}</div>
    <span class="sep"></span>
    <div class="group cuts" role="group" aria-label="Exploded and section views">
      ${toolHtml("data-apart", "Exploded", "Parts pulled apart")}
      <input type="range" min="0.05" max="1" step="0.01" value="0.5" data-explode aria-label="How far apart" hidden>
      ${toolHtml("data-section", "Section", "The model cut open")}
      <select class="select" data-axis aria-label="Cut across" hidden><option value="x">x</option><option value="y" selected>y</option><option value="z">z</option></select>
      <input type="range" min="0" max="1" step="0.005" value="0.5" data-at aria-label="Where to cut" hidden>
    </div>
    <span class="push"></span>
    <span class="sep"></span>
    <div class="group looks" role="group" aria-label="Look from">${LOOKS.map(
      ([id, text]) => `<button type="button" class="tool" data-look="${id}">${text}</button>`).join("")}</div>
    <select class="select look" aria-label="Look from"><option value="" hidden>Look</option>${LOOKS.map(
      ([id, text]) => `<option value="${id}">${text}</option>`).join("")}</select>`;

  const $ = (s) => strip.querySelector(s);
  const o = viewer.options;
  const cut = () => ({ axis: $("[data-axis]").value, at: Number($("[data-at]").value) });
  const look = (name) => (name === "fit" ? viewer.fit() : viewer.look(name));
  const press = (el, on) => el.setAttribute("aria-pressed", String(on));

  const update = () => {
    const { result, stale } = app.state;
    for (const b of strip.querySelectorAll("[data-mode]")) {
      press(b, b.dataset.mode === o.mode);
      if (b.dataset.mode !== "risk") continue;
      b.disabled = !result || stale;
      const why = !result ? "Needs the results of a test" : stale && "The results are out of date. Run the test again";
      b.title = why || DRAW[1][2];
    }
    for (const b of strip.querySelectorAll("[data-toggle]")) press(b, Boolean(o[b.dataset.toggle]));
    press($("[data-apart]"), o.explode > 0);
    press($("[data-section]"), Boolean(o.section));
    $("[data-explode]").hidden = !o.explode;
    $("[data-axis]").hidden = $("[data-at]").hidden = !o.section;
  };

  strip.addEventListener("click", (e) => {
    const data = e.target.closest("button")?.dataset;
    if (!data) return;
    if (data.look) return look(data.look);
    if (data.mode) viewer.setOptions({ mode: data.mode });
    else if (data.toggle) viewer.setOptions({ [data.toggle]: !o[data.toggle] });
    else if ("apart" in data) viewer.setOptions({ explode: o.explode ? 0 : Number($("[data-explode]").value) });
    else viewer.setOptions({ section: o.section ? null : cut() });
    update();
    app.emit("shown");
  });
  strip.addEventListener("input", (e) => {
    if (e.target.matches("[data-explode]")) viewer.setOptions({ explode: Number(e.target.value) });
    if (e.target.matches("[data-at], [data-axis]")) viewer.setOptions({ section: cut() });
  });
  $(".look").addEventListener("change", ({ target }) => {
    look(target.value);
    target.value = "";
  });

  const wait = (on) => {
    strip.classList.toggle("waiting", on); // the strip keeps its place while there is no model
    update();
  };
  wait(true);
  return { update, wait };
}

function picture(viewer, app) {
  const link = document.createElement("a");
  link.href = viewer.picture();
  link.download = `${app.state.design.name}.png`;
  link.click();
}

// ------------------------------------------------------------------ messages in the view

/** Solid bars along the top of the view: what to click, what went wrong, what is drawn. */
function messageBars(root, app) {
  const box = document.createElement("div");
  box.className = "bars";
  box.innerHTML = `
    <div class="msg" data-fixed hidden><p></p></div>
    <div class="msg" data-pick role="status" hidden><p></p><button type="button" class="btn">Cancel</button></div>
    <div class="msg bad" data-error role="alert" hidden><p></p>
      <button type="button" class="btn plain square" aria-label="Close" title="Close">${icon("close")}</button></div>
    <div class="msg busy" data-busy role="status" hidden><p></p></div>
    <div class="msg" data-illustration role="status" hidden><p></p></div>`;
  root.append(box);
  const say = (name, text) => {
    const bar = box.querySelector(`[data-${name}]`);
    bar.hidden = !text;
    bar.querySelector("p").textContent = text ?? "";
  };
  const close = () => say("error", null);
  box.querySelector("[data-error] button").addEventListener("click", close);
  let stop = null;
  box.querySelector("[data-pick] button").addEventListener("click", () => stop?.());

  // An error stays until it is closed, or until something done after it works.
  let failed = false;
  app.on("error", (error) => {
    failed = true;
    if (app.state.design) say("error", error?.message); // the start page reports its own
  });
  app.on("busy", (text) => {
    say("busy", text);
    if (text) failed = false;
    else if (!failed) close();
  });
  app.on("design", close);
  app.on("loadcase", close);
  app.on("motion", (motion) => motion && close());
  app.on("result", (what) => what?.ran && close());

  return {
    fixed: (text) => say("fixed", text),
    illustration: (text) => say("illustration", text),
    pick(text, cancel) {
      stop = cancel;
      say("pick", text);
    },
  };
}

// ------------------------------------------------------------------ the status bar

const JOINTS = {
  revolute: "turning joint",
  prismatic: "sliding joint",
  cylindrical: "turning and sliding joint",
  pin_slot: "pin in a slot",
  ball: "ball joint",
  fixed: "fixed joint",
};

/** What is selected or under the pointer, in words. */
function inWords(app, ref) {
  const { design, result } = app.state;
  if (!ref || !design) return "";
  if (ref.kind === "body") {
    const body = design.bodies.find((b) => b.name === ref.name);
    return body ? [cap(nice(body.name)), body.material].filter(Boolean).join(", ") : "";
  }
  if (ref.kind === "joint") {
    const joint = design.joints.find((j) => j.name === ref.name);
    if (!joint) return "";
    const kind = JOINTS[joint.kind] ?? "joint";
    return `${cap(nice(joint.name))}, ${kind} between ${nice(joint.parent)} and ${nice(joint.child)}`;
  }
  const row = ref.kind === "mode" && result?.report.ranking.find((r) => r.mode === ref.name);
  return row ? `${row.rank}. ${modeName(row)}` : "";
}

function statusBar(root, app, viewer) {
  root.innerHTML = `<span class="st-busy" role="status"></span><span class="st-picked clip"></span>
    <span class="st-notes clip"></span><span class="grow"></span>
    <span class="st-stale near" role="status"></span><span class="st-samples num"></span><span>mm</span>
    <span class="st-grid num"></span>`;
  const $ = (s) => root.querySelector(s);
  let asked = 0;
  let used = 0; // how many samples the shown result was made with

  const update = () => {
    const { busy, hovered, selected, stale, result, design, view } = app.state;
    $(".st-busy").textContent = busy ?? "";
    $(".st-picked").textContent = inWords(app, hovered) || inWords(app, selected);
    $(".st-picked").title = $(".st-picked").textContent;
    $(".st-stale").textContent = stale && result ? "Results out of date" : "";
    $(".st-samples").textContent = result && used ? `${fmt(used)} samples` : "";
    const step = view.grid !== false && design ? viewer()?.step : null;
    $(".st-grid").textContent = step ? `Grid ${fmt(step)} mm` : "";
  };

  app.on("busy", (text) => {
    if (text === "Testing") asked = app.state.view.samples;
  });
  app.on("result", (what) => {
    if (what?.ran) used = asked;
  });
  app.on("overlaps", (found) => {
    const notes = $(".st-notes");
    notes.replaceChildren();
    if (!found.length) return;
    const pair = ({ a, b }) => `${nice(a)} and ${nice(b)}`;
    const more = found.length > 1 ? `, and ${found.length - 1} more ${found.length > 2 ? "pairs" : "pair"}` : "";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "link";
    button.textContent = `${cap(pair(found[0]))} run into each other${more} (not part of the test)`;
    button.title = `Parts run into each other: ${found.map(pair).join("; ")}. The test does not look at this.`;
    button.addEventListener("click", () => app.select({ kind: "body", name: found[0].a }));
    notes.append(button);
  });
  app.on("design", ({ fresh }) => fresh && $(".st-notes").replaceChildren());
  for (const event of ["design", "solids", "result", "busy", "hover", "select", "view", "loadcase"]) {
    app.on(event, update);
  }
  update();
  return { update };
}
