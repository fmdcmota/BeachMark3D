// The model and what belongs to it: the tools that float over it, labels, the key, messages and
// the status bar below.

import { fillRange } from "./controls.js";
import { failureIcon, icon } from "./icons.js";
import { rampCss, risk, stateClass } from "./theme.js";
import { cap, esc, fmt, nice, quantity, times } from "./text.js";
import { modeName } from "./results.js";
import { plannedLoads } from "./planned.js";
import { damageAt, stateText } from "./timeline.js";
import { placeLabels } from "./picture.js";
import { split } from "./solid.js";
import { PAINTED, arrowKey, legend } from "./legend.js";
import { massOf, materialOf } from "./words.js";
import { Viewer } from "./viewer.js";
import * as T from "./vendor/three.js";

const SHOWN_TAGS = 5;
const NO_WEBGL = "The 3D view cannot start because WebGL is off. Results still work. " +
  "Turn on hardware acceleration to see the model.";
const BROKEN = "A part breaks here: an illustration from the median estimate";

export function mountStage({ strip, view: root, status }, app, start) {
  root.append(start);
  let viewer;
  try {
    viewer = new Viewer(root);
  } catch {
    viewer = null;
  }
  const messages = messageBars(root, app, () => viewer?.invalidate());
  const bar = statusBar(status, app, () => viewer);
  app.on("design", () => (start.hidden = true));
  if (!viewer) {
    strip.hidden = true;
    app.on("design", () => messages.middle(NO_WEBGL));
    return null;
  }
  const tools = toolbar(strip, root, app, viewer);
  const key = legend(root);
  viewer.legend = key;
  strip.querySelector('[data-toggle="forces"]').tipArt = arrowKey();
  const room = roomFor(viewer, root, strip);
  const life = lifeShow(app, viewer, messages.illustration);
  const canvas = viewer.canvas;
  canvas.hidden = true;
  arrangeLabels(viewer, root, strip);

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
    room(); // the model and its labels keep clear of the key
    viewer.invalidate();
  };

  const paint = () => {
    const { design, stale } = app.state;
    const result = stale ? null : app.state.result; // old colours would pass for new ones
    if (!design) return;
    const whole = app.clock.mode === "life" && result;
    const places = result ? spots(design, result, viewer.size, whole ? app.clock.life : null) : [];
    viewer.setRisk(places);
    viewer.setGlow(Object.fromEntries(places.filter((p) => p.joint).map((p) => [p.joint, { value: p.value, css: rampCss(p.value) }])));
    figureTags(root, result, whole ? app.clock.life : null);
    explain();
    bar.update();
  };

  /** Outline what is chosen, both gears of a pair, and what is pointed at. */
  const outline = () => {
    const { design, result, selected, hovered } = app.state;
    viewer.select(outlined(design, result, selected));
    viewer.hover(outlined(design, result, hovered)[0] ?? null);
  };

  app.on("design", ({ fresh }) => {
    if (!fresh) return;
    canvas.hidden = true; // until the parts of this design are drawn
    messages.middle("Drawing the parts");
    tools.wait(true);
    explain();
  });
  app.on("error", () => messages.middle(null));
  app.on("solids", ({ changed }) => {
    const { design, result } = app.state;
    canvas.hidden = false;
    messages.middle(null);
    tools.wait(false);
    viewer.setDesign(design, app.solids, { keepView: changed });
    if (result && changed && !app.state.stale) showResult();
    else plan();
    paint();
    outline();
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
  /** The motion, loads and labels of the result. */
  const showResult = () => {
    viewer.setMotion(app.state.result.motion);
    viewer.setLoads(app.state.result.loads);
    viewer.setTags(tags(app));
    markTags(root, viewer, app.state.selected, "selected");
  };
  let tested = false; // only the first test of a design chooses how it is drawn
  let faded = null; // what was on when the colours went with the result, to come back with it
  app.on("design", ({ fresh }) => fresh && ([tested, faded] = [false, null]));
  app.on("result", (what) => {
    const { result, stale } = app.state;
    if (result && !stale) {
      showResult();
      if (what?.ran && !tested) viewer.setOptions({ mode: "risk", joints: false });
      else if (faded && viewer.options.mode === "solid") viewer.setOptions(faded);
      tested ||= Boolean(what?.ran);
      faded = null;
      if (what?.ran && viewer.lost()) viewer.fit();
    } else {
      // The parts may have been read again since the test, so they move as they are now.
      if (stale && app.state.design?.motion) viewer.setMotion(app.state.design.motion);
      plan();
      if (viewer.options.mode === "risk") {
        faded = { mode: "risk", joints: viewer.options.joints };
        viewer.setOptions({ mode: "solid", joints: true });
      }
      viewer.setTags([]);
    }
    life.reset();
    tools.update();
    paint();
  });
  app.on("select", (ref) => {
    const place = ref?.kind === "mode" ? app.state.result?.places[ref.name] : null;
    markTags(root, viewer, ref, "selected");
    outline();
    const [shown] = outlined(app.state.design, app.state.result, ref);
    if (!place || !shown) return;
    const drawn = shown.kind === "body" || app.state.design.joints.some((j) => j.name === shown.name);
    viewer.focus(drawn ? shown : { kind: "body", name: place.body });
  });
  app.on("hover", (ref) => {
    markTags(root, viewer, ref, "lit");
    outline();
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
  app.on("picture", (options) => picture(viewer, app, options));
  app.canFilm = "MediaRecorder" in window && "captureStream" in viewer.canvas;
  app.on("film", (options) => app.exportFilm((progress, signal) => viewer.record({ ...options, progress, signal })));
  app.on("shown", paint);

  let picking = null;
  const picked = (ref) => {
    const ask = picking;
    picking = null;
    messages.pick(null);
    ask?.done(ref);
  };
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && picking) picked(null);
  });
  app.on("pick", (ask) => {
    if (picking) return picked(null); // asked again: the button was pressed to stop
    picking = ask;
    viewer.setOptions({ joints: true });
    tools.update();
    messages.pick(ask.want === "joint" ? "Click the joint that the motor moves" : `Click a ${ask.want} in the model`,
      () => picked(null));
  });
  app.on("design", ({ fresh }) => fresh && picked(null));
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
      const step = `${app.clock.mode} ${app.clock.life} ${app.state.stale}`;
      if (step === shown) return;
      shown = step;
      paint();
      // Nothing breaks on the strength of a result that is out of date.
      life.at(app.clock.mode === "life" && !app.state.stale ? app.clock.life : null);
    }
  });
  app.viewer = viewer;
  return viewer;
}

/** The parts and joints of the model that stand for a ref: none, one, or the two of a pair. */
export function outlined(design, result, ref) {
  if (!ref || !design) return [];
  if (ref.kind === "mode") {
    const place = result?.places[ref.name];
    if (!place) return [];
    if (place.meet) return place.meet.map(([name]) => ({ kind: "body", name }));
    return [place.kind === "body" || place.kind === "mesh" ? { kind: "body", name: place.body } : { kind: "joint", name: place.name }];
  }
  const bodies = (names) => names.filter((n) => design.bodies.some((b) => b.name === n)).map((name) => ({ kind: "body", name }));
  if (ref.kind === "mesh") {
    const mesh = design.meshes.find((m) => m.name === ref.name);
    return mesh ? bodies(gearsOf(design, mesh).map(([, part]) => part)) : [];
  }
  const joint = ref.kind === "joint" && design.joints.find((j) => j.name === ref.name);
  return joint && joint.kind === "fixed" ? bodies([joint.child, joint.parent]) : [ref];
}

/** The two gears of a mesh, each as [its joint, its part]. */
function gearsOf(design, mesh) {
  const child = (name) => design.joints.find((j) => j.name === name)?.child;
  return [[mesh.joint_a, mesh.part_a || child(mesh.joint_a)], [mesh.joint_b, mesh.part_b || child(mesh.joint_b)]];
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
function jointAt(design, result, name) {
  const track = result.motion.joints[name];
  if (track) return { pos: track.pos[0], axis: axisOf(track.quat[0]) };
  const joint = design.joints.find((j) => j.name === name);
  return { pos: joint.pos, axis: axisOf(joint.quat) };
}

/** How far a point is from a line. */
function offAxis(point, { pos, axis }) {
  const v = point.map((x, i) => x - pos[i]);
  const along = v.reduce((sum, x, i) => sum + x * axis[i], 0);
  return Math.hypot(...v.map((x, i) => x - along * axis[i]));
}

/** Where to paint, and how strongly: by reserve, or by damage after some hours of running.
 *  `size` is that of the model, in mm. */
export function spots(design, result, size, hours) {
  const wanted = result.report.life_wanted.value;
  const worst = new Map();
  const out = [];
  // Both parts of a clash are painted where they meet.
  for (const { meet = [] } of Object.values(result.places)) {
    for (const [body, at] of meet) {
      out.push({ at, bodies: [body], axis: [0, 0, 1], half: 0, core: 0, reach: size * 0.1, value: 1 });
    }
  }
  for (const row of result.report.ranking) {
    const place = result.places[row.mode];
    if (!place || place.kind === "drive") continue; // a stall says nothing of the joint that turns
    const value = hours == null ? risk(row.reserve.median) : PAINTED * Math.min(1.05, damageAt(row, hours, wanted));
    // Each gear of a pair has its own reserve.
    const id = JSON.stringify([place.kind, place.name, place.kind === "mesh" && place.body]);
    if (value > (worst.get(id)?.value ?? -1)) worst.set(id, { place, value });
  }
  for (const { place, value } of worst.values()) {
    const mesh = place.kind === "mesh" && design.meshes.find((m) => m.name === place.name);
    if (mesh) {
      const gears = gearsOf(design, mesh);
      const own = gears.filter(([, part]) => part === place.body);
      // Every tooth takes its turn, so the whole rim is painted.
      for (const [name, part] of own.length ? own : gears) {
        const line = jointAt(design, result, name);
        const ring = offAxis(place.at, line);
        out.push({ at: line.pos, axis: line.axis, half: 1, bodies: [part], core: 0, ring, reach: size * 0.022, value });
      }
      continue;
    }
    const joint = place.kind === "body" ? null : design.joints.find((j) => j.name === place.name);
    const d = joint?.measured?.d ?? size * 0.03;
    const long = joint?.measured?.length ?? size * 0.03;
    out.push({
      at: place.at,
      joint: joint?.name,
      bodies: joint ? [joint.parent, joint.child] : [place.body],
      axis: joint ? jointAt(design, result, place.name).axis : [0, 0, 1],
      half: joint ? long / 2 : 0,
      core: joint ? d / 2 : 0,
      reach: place.kind === "body" ? size * 0.16 : Math.max(size * 0.045, d * 0.9),
      value,
    });
  }
  return out;
}

function axisOf([x, y, z, w]) {
  return [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)];
}

/** What each label stands for. Names may hold any character, so nothing is joined into text. */
const labelled = new WeakMap();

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
      el.type = "button";
      const state = stateClass(first.reserve.median ?? null);
      el.className = ["tag", state, first.rank === 1 && "first"].filter(Boolean).join(" ");
      fill(el, first, reserveOf(first));
      labelled.set(el, {
        rows,
        first,
        modes: rows.map((r) => r.mode),
        kind: place.kind,
        name: place.kind === "body" ? place.body : place.name,
      });
      el.addEventListener("click", () => app.select({ kind: "mode", name: labelled.get(el).shown }));
      el.addEventListener("pointerenter", () => app.hover({ kind: "mode", name: labelled.get(el).shown }));
      el.addEventListener("pointerleave", () => app.hover(null));
      return { on: place.on ?? place.body, at: place.at, el, clear: first.rank === 1 };
    });
}

const reserveOf = (row) =>
  row.reserve.median == null ? "" : `<span class="reserve num">${times(row.reserve.median)}</span>`;

/** Write a label: the rank of a failure, its name, and the figure that goes with the colours. */
function fill(el, row, figure) {
  el.innerHTML = `<span class="rank num">${row.rank}</span><span class="what">${icon(failureIcon(row.mode))}` +
    `<span>${esc(modeName(row))}</span>${figure}</span>`;
  el.setAttribute("aria-label", `${row.rank}. ${modeName(row)}`);
  const own = labelled.get(el);
  if (own) own.shown = row.mode;
}

/** In the whole-life view a label names the failure at its place that has used most of its
 *  limit after `hours`, with that share in the colour that the part is painted. Otherwise
 *  (`hours` null) it names the first in the ranking, with its reserve. */
function figureTags(root, result, hours) {
  for (const el of root.querySelectorAll(".tag")) {
    const own = labelled.get(el);
    if (!own) continue;
    let row = own.first;
    let share = null;
    if (hours != null && result) {
      const wanted = result.report.life_wanted.value;
      const places = own.rows.map((r) => r.mode);
      for (const r of result.report.ranking.filter((r) => places.includes(r.mode))) {
        const used = damageAt(r, hours, wanted);
        if (share == null || used > share) [row, share] = [r, used];
      }
    }
    const tone = share == null ? "" : rampCss(PAINTED * Math.min(1.05, share));
    const figure = share == null ? reserveOf(row)
      : `<span class="reserve num used" style="--tone: ${tone}">${stateText(share)}</span>`;
    const state = share == null ? stateClass(row.reserve.median ?? null) : share >= 1 ? "fails" : "";
    const next = `${row.mode} ${figure} ${state}`;
    if (next === (own.written ?? `${own.first.mode} ${reserveOf(own.first)} ${stateClass(own.first.reserve.median ?? null)}`)) continue;
    own.written = next;
    fill(el, row, figure);
    el.classList.toggle("fails", state === "fails");
    el.classList.toggle("near", state === "near");
  }
}

/** Open the labels of what is selected or under the pointer: a failure, or its part or joint. */
function markTags(root, viewer, ref, name) {
  for (const el of root.querySelectorAll(".tag")) {
    const own = labelled.get(el);
    if (!own) continue;
    const hit = ref?.kind === "mode"
      ? own.modes.includes(ref.name)
      : ref?.kind === own.kind && ref.name === own.name;
    el.classList.toggle(name, hit);
  }
  viewer.invalidate(); // a label that opens is wider, and may have to move
}

// ------------------------------------------------------------------ room for the labels

export { placeLabels };

const CUBE = 110; // px kept free at the top right for the view cube

/** Put the failure labels where they cover nothing, after marks.js has drawn the frame. */
function arrangeLabels(viewer, root, strip) {
  const draw = viewer.draw.bind(viewer);
  const kept = new WeakMap(); // label -> the offset it had
  const point = new T.Vector3();
  const arrange = () => {
    const view = root.getBoundingClientRect();
    const onScreen = () => {
      point.project(viewer.camera);
      return [((point.x + 1) / 2) * view.width, ((1 - point.y) / 2) * view.height];
    };
    const items = viewer.labels.items.filter((i) => i.line && i.el.style.display !== "none");
    if (!items.length) return;
    const blocked = [{ left: view.width - CUBE, top: 0, w: CUBE, h: CUBE }];
    for (const el of [strip, ...root.querySelectorAll(".substrip, .legend, .msg, .tag.force")]) {
      const box = el.getBoundingClientRect();
      if (box.width) blocked.push({ left: box.left - view.left, top: box.top - view.top, w: box.width, h: box.height });
    }
    let top = Infinity; // where the design begins
    const { min, max } = viewer.box ?? {};
    for (let i = 0; viewer.box && i < 8; i++) {
      point.set(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z);
      top = Math.min(top, onScreen()[1]);
    }
    items.sort((a, b) => b.el.classList.contains("first") - a.el.classList.contains("first"));
    const labels = items.map((item) => {
      item.where(point);
      const [x, y] = onScreen();
      const callout = item.el.classList.contains("first");
      // A small label is placed by its number alone and opens from there, so it never slides
      // away from under the pointer.
      const w = callout ? item.el.offsetWidth : item.el.firstChild.offsetWidth;
      const h = item.el.offsetHeight;
      const above = callout && top - h - 16 > 56 && y - top < 220 ? top - h - 16 - y : null;
      return { x, y, w, h, callout, above, last: kept.get(item.el) };
    });
    placeLabels(labels, { width: view.width, height: view.height, blocked }).forEach((box, i) => {
      const { el, line } = items[i];
      const { x, y } = labels[i];
      kept.set(el, box.offset);
      const left = Math.max(8, Math.min(box.left, view.width - el.offsetWidth - 8));
      el.style.transform = `translate(${Math.round(left)}px, ${Math.round(box.top)}px)`;
      const dx = Math.min(Math.max(x, box.left + 8), box.left + box.w - 8) - x;
      const dy = Math.min(Math.max(y, box.top), box.top + box.h) - y;
      line.style.width = `${Math.hypot(dx, dy)}px`;
      line.style.transform = `translate(${x}px, ${y}px) rotate(${Math.atan2(dy, dx)}rad)`;
    });
  };
  viewer.draw = () => {
    draw();
    arrange();
  };
}

// ------------------------------------------------------------------ room for the model

/** Tell the viewer what lies over the view: the bars along the top (or, on a phone, the
 *  second one along the foot), the view cube and the key. Returns a function that looks again. */
function roomFor(viewer, root, strip) {
  const look = () => {
    const view = root.getBoundingClientRect();
    if (!view.width || !view.height) return;
    let [top, bottom] = [12, 12];
    const corners = [];
    for (const el of [strip, root.querySelector(".substrip")]) {
      const box = el?.getBoundingClientRect();
      if (!box?.height) continue;
      if (box.top - view.top < view.height / 2) top = Math.max(top, box.bottom - view.top + 12);
      else bottom = Math.max(bottom, view.bottom - box.top + 8);
    }
    const cube = root.querySelector(".viewcube");
    const seen = cube?.getBoundingClientRect();
    if (seen?.width) {
      corners.push({ x: "right", y: "top", width: view.right - seen.left + 8, height: seen.bottom - view.top + 8 });
    }
    const key = root.querySelector(".legend")?.getBoundingClientRect();
    if (key?.width) {
      corners.push({ x: "left", y: "bottom", width: key.right - view.left + 8, height: view.bottom - key.top + 8 });
    }
    viewer.setRoom({ top: Math.round(top), right: 12, bottom: Math.round(bottom), left: 12, corners });
  };
  const watch = new ResizeObserver(look);
  queueMicrotask(() => {
    for (const el of [root, strip, ...root.querySelectorAll(".substrip, .legend, .viewcube")]) watch.observe(el);
  });
  return look;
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
      say(row ? BROKEN : null);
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

// ------------------------------------------------------------------ the tools over the model

const DRAW = [
  ["solid", "Solid", "solid", "The parts as designed", "1"],
  ["risk", "Reserve", "heat", "Painted by how near each place is to failing", "2"],
  ["xray", "Transparent", "glass", "Parts made clear, so that joints and forces show", "3"],
];
const SHOW = [
  ["forces", "load", "Forces", "Forces", "G"],
  ["joints", "joints", "Joints", "Joints and their axes", "J"],
  ["paths", "paths", "Paths", "Path of each joint", "P"],
];

/** A button of the toolbar. Its word is shown when the view is wide enough for all of them. */
const tool = (data, name, word, tip, keys) =>
  `<button type="button" class="tool" ${data} aria-label="${tip}" data-tip="${tip}" data-keys="${keys}">` +
  `${icon(name)}<span class="word">${word}</span></button>`;

/** The bar of tools, and under it a second one for what Exploded and Section can be set to, so
 *  that the first never changes its width. */
function toolbar(strip, root, app, viewer) {
  strip.innerHTML = `
    <div class="seg" role="group" aria-label="How parts are drawn">${DRAW.map(
      ([id, text, name, tip, keys]) => `<button type="button" data-mode="${id}" data-tip="${tip}" data-keys="${keys}">` +
        `${icon(name)}<span>${text}</span></button>`).join("")}</div>
    <span class="sep"></span>
    ${SHOW.map(([id, ...rest]) => tool(`data-toggle="${id}"`, ...rest)).join("")}
    <span class="sep"></span>
    ${tool("data-apart", "explode", "Exploded", "Exploded view", "E")}
    ${tool("data-section", "section", "Section", "Section", "S")}
    <span class="sep"></span>
    ${tool("data-fit", "fit", "Fit", "Fit the model in the view", "F")}`;

  const sub = document.createElement("div");
  sub.className = "substrip";
  sub.setAttribute("role", "group");
  sub.setAttribute("aria-label", "Exploded view and section");
  sub.innerHTML = `
    <label class="apart">Apart<input type="range" class="range" min="0.05" max="1" step="0.01" value="0.5" data-explode></label>
    <span class="sep"></span>
    <div class="cut">
      <div class="seg" role="group" aria-label="Cut across">${["x", "y", "z"].map(
        (a) => `<button type="button" data-axis="${a}" aria-pressed="${a === "y"}">${a.toUpperCase()}</button>`).join("")}</div>
      <input type="range" class="range" min="0" max="1" step="0.005" value="0.5" data-at aria-label="Where to cut">
      <button type="button" class="btn plain" data-flip aria-pressed="false" data-tip="Keep the other side">Flip</button>
    </div>`;
  root.append(sub);

  const o = viewer.options;
  const $ = (s) => sub.querySelector(s) ?? strip.querySelector(s);
  const cut = { axis: "y", flip: false };
  const section = () => ({ ...cut, at: Number($("[data-at]").value) });
  const press = (el, on) => el.setAttribute("aria-pressed", String(on));

  const update = () => {
    const { result, stale } = app.state;
    for (const b of strip.querySelectorAll("[data-mode]")) {
      press(b, b.dataset.mode === o.mode);
      if (b.dataset.mode !== "risk") continue;
      const why = !result ? "Needs the results of a test" : stale && "The results are out of date. Run the test again";
      b.setAttribute("aria-disabled", String(Boolean(why)));
      b.dataset.tip = why || DRAW[1][3];
    }
    for (const b of strip.querySelectorAll("[data-toggle]")) press(b, Boolean(o[b.dataset.toggle]));
    press($("[data-apart]"), o.explode > 0);
    press($("[data-section]"), Boolean(o.section));
    for (const b of sub.querySelectorAll("[data-axis]")) press(b, b.dataset.axis === cut.axis);
    press($("[data-flip]"), cut.flip);
    $(".apart").hidden = !o.explode;
    $(".cut").hidden = !o.section;
    $(".sep").hidden = !(o.explode && o.section);
    sub.hidden = strip.hidden || !(o.explode || o.section);
    for (const input of sub.querySelectorAll(".range")) fillRange(input);
    viewer.invalidate(); // labels keep clear of the bars
  };

  const click = (e) => {
    const button = e.target.closest("button");
    if (!button || button.getAttribute("aria-disabled") === "true") return;
    const data = button.dataset;
    if ("fit" in data) return viewer.fit();
    if (data.mode) viewer.setOptions({ mode: data.mode });
    else if (data.toggle) viewer.setOptions({ [data.toggle]: !o[data.toggle] });
    else if ("apart" in data) viewer.setOptions({ explode: o.explode ? 0 : Number($("[data-explode]").value) });
    else if ("section" in data) viewer.setOptions({ section: o.section ? null : section() });
    else {
      if (data.axis) cut.axis = data.axis;
      else cut.flip = !cut.flip;
      viewer.setOptions({ section: section() });
    }
    update();
    app.emit("shown");
  };
  strip.addEventListener("click", click);
  sub.addEventListener("click", click);
  sub.addEventListener("input", (e) => {
    if (e.target.matches("[data-explode]")) viewer.setOptions({ explode: Number(e.target.value) });
    if (e.target.matches("[data-at]")) viewer.setOptions({ section: section() });
  });
  addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || strip.hidden || !/^[123gjpes]$/i.test(e.key)) return;
    if (e.target.closest?.("input:not([type=range], [type=checkbox], [type=radio]), textarea, select, [contenteditable], .menu")) return;
    strip.querySelector(`[data-keys="${e.key.toUpperCase()}"]`).click();
  });

  const wait = (on) => {
    strip.hidden = on; // there is nothing to work on yet
    update();
  };
  wait(true);
  return { update, wait };
}

function picture(viewer, app, options) {
  const link = document.createElement("a");
  link.href = viewer.picture(options);
  link.download = `${app.state.design.name}.png`;
  link.click();
}

// ------------------------------------------------------------------ messages in the view

/** A slim bar at the foot of the view that comes and goes, and a line in its middle for when
 *  there is no model to see. */
function messageBars(root, app, moved) {
  const middle = document.createElement("p");
  middle.className = "middle";
  middle.setAttribute("role", "status");
  middle.hidden = true;
  const box = document.createElement("div");
  box.className = "bars";
  box.innerHTML = `
    <div class="msg" data-pick role="status" hidden><p></p><button type="button" class="btn plain">Cancel</button></div>
    <div class="msg bad" data-error role="alert" hidden>${icon("warning")}<p></p>
      <button type="button" class="btn square" aria-label="Close" data-tip="Close">${icon("close")}</button></div>
    <div class="msg" data-illustration role="status" hidden><p></p></div>`;
  root.append(middle, box);
  const say = (name, text) => {
    const bar = box.querySelector(`[data-${name}]`);
    bar.hidden = !text;
    bar.querySelector("p").textContent = text ?? "";
    moved();
  };
  const close = () => say("error", null);
  box.querySelector("[data-error] button").addEventListener("click", close);
  let stop = null;
  box.querySelector("[data-pick] button").addEventListener("click", () => stop?.());

  // An error stays until it is closed, or until something done after it works. Problems that
  // the results panel lists one by one are left to it, and the start page reports its own.
  app.on("error", (error) => {
    if (app.state.design && !app.state.problems?.length) say("error", error?.message);
  });
  app.on("busy", (text) => text && close());
  for (const event of ["design", "loadcase"]) app.on(event, close);
  app.on("motion", (motion) => motion && close());
  app.on("result", (what) => what?.ran && close());

  return {
    middle(text) {
      middle.textContent = text ?? "";
      middle.hidden = !text;
    },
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

/** What is selected or under the pointer, in words and figures. */
export function inWords(app, ref) {
  const { design, result, stale } = app.state;
  if (!ref || !design) return "";
  if (ref.kind === "body") {
    const body = design.bodies.find((b) => b.name === ref.name);
    if (!body) return "";
    const mass = massOf(app, body);
    return [cap(nice(body.name)), body.material && nice(materialOf(app.state.loadcase, body)), mass != null && quantity(Number(mass.toPrecision(3)), "g")]
      .filter(Boolean).join(", ");
  }
  if (ref.kind === "joint") {
    const joint = design.joints.find((j) => j.name === ref.name);
    if (!joint) return "";
    const kind = JOINTS[joint.kind] ?? "joint";
    const ends = joint.parent === "world" ? `${nice(joint.child)} to the ground` : `${nice(joint.parent)} and ${nice(joint.child)}`;
    const forces = stale ? null : result?.loads?.joints?.[joint.name]?.force;
    const peak = forces && Math.max(...forces.map((f) => Math.hypot(...f)));
    return `${cap(nice(joint.name))}, ${kind} ${joint.parent === "world" ? "of" : "between"} ${ends}` +
      (peak == null ? "" : `, peak force ${quantity(Number(peak.toPrecision(3)), "N")}`);
  }
  if (ref.kind === "mesh") {
    const mesh = design.meshes.find((m) => m.name === ref.name);
    return mesh ? `${cap(nice(mesh.name))}, gear pair of ${gearsOf(design, mesh).map(([, part]) => nice(part)).join(" and ")}` : "";
  }
  if (ref.kind !== "mode" || !result) return "";
  const row = result.report.ranking.find((r) => r.mode === ref.name);
  if (row) return `${row.rank}. ${modeName(row)}`;
  return result.report.works.checks.find((c) => c.id === ref.name)?.title ?? "";
}

function statusBar(root, app, viewer) {
  root.innerHTML = `<span class="st-picked clip"></span><span class="st-said" role="status"></span>
    <span class="st-notes clip"></span><span class="grow"></span>
    <span>mm</span><span class="st-grid num"></span><span class="st-samples num"></span>`;
  const $ = (s) => root.querySelector(s);

  const update = () => {
    const { hovered, selected, stale, result, design, view } = app.state;
    $(".st-picked").textContent = inWords(app, hovered) || inWords(app, selected);
    $(".st-picked").title = $(".st-picked").textContent;
    $(".st-samples").textContent = result && !stale ? `${fmt(result.report.samples)} samples` : "";
    const step = view.grid !== false && design ? viewer()?.step : null;
    $(".st-grid").textContent = step ? `Grid ${fmt(step)} mm` : "";
  };

  let quiet;
  app.on("said", (text) => {
    $(".st-said").textContent = text;
    clearTimeout(quiet);
    quiet = setTimeout(() => ($(".st-said").textContent = ""), 5000);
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
    button.textContent = `${cap(pair(found[0]))} run into each other${more} (a test says where)`;
    button.title = `Parts run into each other: ${found.map(pair).join("; ")}.`;
    button.addEventListener("click", () => app.select({ kind: "body", name: found[0].a }));
    notes.append(button);
  });
  app.on("design", ({ fresh }) => fresh && $(".st-notes").replaceChildren());
  for (const event of ["design", "solids", "result", "hover", "select", "view", "loadcase"]) {
    app.on(event, update);
  }
  update();
  return { update };
}
