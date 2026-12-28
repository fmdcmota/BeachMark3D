// Taking hold of a part and dragging it: the mechanism follows along its own motion, as far as it
// can. Also what nothing moves, drawn faded and named under the view.

import { MENUS } from "./commands.js";
import { menuOf } from "./menus.js";
import { nice, cap } from "./text.js";
import { openJoints } from "./words.js";

/** Moved less than this, in px, a press is a click. */
const STILL = 4;

/** Whether a track {pos, quat} leaves its first place. */
export function moves(track) {
  if (!track) return false;
  const [p, q] = [track.pos[0], track.quat[0]];
  return track.pos.some((at, i) => at.some((v, k) => Math.abs(v - p[k]) > 1e-3) ||
    Math.abs(1 - Math.abs(track.quat[i].reduce((sum, v, k) => sum + v * q[k], 0))) > 1e-9);
}

/** How many steps to each side one move of the pointer may go: a sixth of a turn of the drive. */
export const reachOf = (steps, turns = 1) => Math.max(1, Math.floor(steps / (6 * Math.max(1, turns))));

/**
 * The phase, 0 to 1, at which the point taken hold of lies nearest to `at` on the screen.
 * `path[i]` is where that point is seen at step `i` of the cycle, [x, y] or null. Only steps within
 * `reach` of `phase` are looked at, so that it does not jump where the path crosses itself.
 */
export function nearestPhase(path, at, phase, reach) {
  const n = path.length;
  const now = Math.round(phase * n - 0.5);
  const wrap = (i) => ((i % n) + n) % n;
  let [best, found] = [Infinity, phase];
  const off = (p) => Math.hypot(p[0] - at[0], p[1] - at[1]);
  for (let k = -reach; k <= reach; k++) {
    const i = wrap(now + k);
    const [a, b] = [path[i], path[wrap(i + 1)]];
    if (!a) continue;
    // Between a step and the next, the nearest point of the straight line between them.
    let u = 0;
    if (b && k < reach) {
      const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
      const long = dx * dx + dy * dy;
      if (long > 1e-12) u = Math.min(1, Math.max(0, ((at[0] - a[0]) * dx + (at[1] - a[1]) * dy) / long));
    }
    const d = off(u ? [a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])] : a);
    const step = i + u + 0.5;
    if (d < best - 1e-9) [best, found] = [d, (step / n) % 1];
  }
  return found;
}

/** The parts that no chain of joints ties to what stands still. */
export function unheld(design) {
  const tied = new Set(["world"]);
  for (let grown = true; grown;) {
    grown = false;
    for (const { parent, child } of design.joints) {
      if (tied.has(parent) === tied.has(child)) continue;
      tied.add(parent).add(child);
      grown = true;
    }
  }
  return design.bodies.map((b) => b.name).filter((name) => !tied.has(name));
}

const listed = (names) => (names.length > 5 ? `${names.length} parts`
  : names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]);

/** What to say of parts that nothing moves. */
export const looseWords = (names) => `${cap(listed(names.map(nice)))} ${names.length > 1 ? "are" : "is"} not moved by anything.`;
export const openWords = (n) => `${n} question${n > 1 ? "s" : ""} about a joint ${n > 1 ? "are" : "is"} open.`;

export function mountDrag(app, viewer, root) {
  const canvas = viewer.canvas;
  const motion = () => viewer.motion;

  // ------------------------------------------------------------ standard views and box zoom

  const look = (side) => () => viewer.look(side);
  app.provide("viewfront", look("front"));
  app.provide("viewback", look("back"));
  app.provide("viewleft", look("left"));
  app.provide("viewright", look("right"));
  app.provide("viewtop", look("top"));
  app.provide("viewbottom", look("bottom"));
  app.provide("viewisometric", look("iso"));
  app.provide("views", { items: () => menuOf(app, MENUS.views) });

  const box = document.createElement("div");
  box.className = "zoom-box";
  box.hidden = true;
  root.append(box);
  let zooming = null; // {from} while a box is wanted or drawn
  const stopZoom = () => {
    zooming = null;
    box.hidden = true;
    viewer.controls.enabled = true;
    canvas.style.cursor = "";
  };
  app.provide("zoomarea", { on: () => Boolean(zooming), run() {
    if (zooming) return stopZoom();
    zooming = {};
    viewer.controls.enabled = false;
    canvas.style.cursor = "crosshair";
    app.say("Drag a box over what you want to see. Escape stops");
  } });

  // ------------------------------------------------------------ several parts

  app.state.also = [];
  app.on("select", () => (app.state.also = []));
  app.on("design", ({ fresh }) => fresh && (app.state.also = []));
  app.chooseAlso = (name) => {
    const first = app.state.selected?.kind === "body" ? app.state.selected.name : null;
    if (!first) return app.select({ kind: "body", name });
    const rest = app.state.also.filter((other) => other !== name);
    if (name === first) {
      app.select(rest.length ? { kind: "body", name: rest[0] } : null);
      app.state.also = rest.slice(1);
    } else app.state.also = app.state.also.includes(name) ? rest : [...rest, name];
    app.emit("also");
    const count = app.state.selected ? app.state.also.length + 1 : 0;
    if (count > 1) app.say(`${count} parts chosen. H hides them, Shift+H hides the rest`);
  };

  // ------------------------------------------------------------ the cut, dragged by hand

  const knob = document.createElement("button");
  knob.type = "button";
  knob.className = "cut-knob";
  knob.setAttribute("role", "slider");
  knob.setAttribute("aria-label", "Drag to move the cut");
  knob.dataset.tip = "Drag to move the cut";
  knob.hidden = true;
  root.append(knob);
  const slider = () => root.querySelector(".substrip [data-at]");
  const setCut = (share) => {
    const input = slider();
    input.value = Math.min(1, Math.max(0, share));
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };
  /** The middle of the cut, and how many px one mm along the axis takes on the screen. */
  const cutAt = () => {
    const { section } = viewer.options;
    if (!section || !viewer.box || canvas.hidden) return null;
    const middle = viewer.clip.projectPoint(viewer.centre, viewer.centre.clone()).toArray();
    const k = "xyz".indexOf(section.axis);
    const from = viewer.screenOf(middle);
    const to = viewer.screenOf(middle.map((v, i) => v + (i === k ? viewer.size / 10 : 0)));
    if (!from || !to) return null;
    const per = [(to[0] - from[0]) * (10 / viewer.size), (to[1] - from[1]) * (10 / viewer.size)];
    return { at: from, per, long: viewer.box.max[section.axis] - viewer.box.min[section.axis] };
  };
  viewer.after.add(() => {
    const cut = cutAt();
    knob.hidden = !cut;
    if (!cut) return;
    knob.style.left = `${cut.at[0]}px`;
    knob.style.top = `${cut.at[1]}px`;
    knob.setAttribute("aria-valuenow", String(Math.round(100 * slider().value)));
  });
  knob.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    const cut = cutAt();
    if (!cut) return;
    const [x, y, share] = [event.clientX, event.clientY, Number(slider().value)];
    const [px, py] = cut.per;
    const square = px * px + py * py;
    knob.setPointerCapture(event.pointerId);
    const move = (e) => {
      // Seen end on, the axis has no direction on the screen: up and down moves it then.
      const mm = square > 0.04 ? ((e.clientX - x) * px + (e.clientY - y) * py) / square : ((y - e.clientY) * cut.long) / 300;
      setCut(share + mm / cut.long);
    };
    const done = () => {
      knob.removeEventListener("pointermove", move);
      knob.removeEventListener("lostpointercapture", done);
    };
    knob.addEventListener("pointermove", move);
    knob.addEventListener("lostpointercapture", done);
  });
  knob.addEventListener("keydown", (event) => {
    const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10 }[event.key];
    if (!by) return;
    event.preventDefault();
    setCut(Number(slider().value) + by / 100);
  });

  // ------------------------------------------------------------ what nothing moves

  const line = document.createElement("div");
  line.className = "loose-line";
  line.setAttribute("role", "status");
  line.hidden = true;
  const said = document.createElement("span");
  const ask = document.createElement("button");
  ask.type = "button";
  ask.className = "link";
  line.append(said, " ", ask);
  root.append(line);
  ask.addEventListener("click", () => app.toAnswer(openJoints(app.state.design)[0]));

  const loose = () => {
    const { design } = app.state;
    const names = design && motion() ? unheld(design).filter((n) => !moves(motion().bodies[n])) : [];
    viewer.setLoose(names);
    line.hidden = !names.length || canvas.hidden;
    if (!names.length) return;
    said.textContent = looseWords(names);
    const open = openJoints(design).length;
    ask.hidden = !open || !app.toAnswer;
    ask.textContent = openWords(open);
  };
  for (const event of ["solids", "motion", "result", "design"]) app.on(event, loose);

  // ------------------------------------------------------------ dragging

  const note = document.createElement("div");
  note.className = "tag still-note";
  note.textContent = "Stands still";
  note.hidden = true;
  root.append(note);

  let drag = null; // {id, name, from, started, phase, playing, path, reach}
  const spot = (event) => {
    const box = canvas.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  };
  const show = (t) => app.clock.set({ t, playing: false, mode: "cycle" });

  const end = () => {
    if (!drag) return;
    drag = null;
    viewer.controls.enabled = true;
    canvas.style.cursor = "";
  };

  // Before the camera and the picking hear of it.
  root.addEventListener("pointerdown", (event) => {
    note.hidden = true;
    if (event.target !== canvas || event.button !== 0 || !event.isPrimary) return;
    if (zooming) {
      event.stopPropagation(); // neither a turn of the view nor a choice
      zooming.from = spot(event);
      return;
    }
    if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
    if (viewer.tool || viewer.wanted || viewer.options.explode || !motion()) return;
    const [x, y] = spot(event);
    const hit = viewer.hit(x, y);
    if (!hit) return;
    if (!moves(motion().bodies[hit.name])) {
      drag = { still: true, from: [x, y] };
      return;
    }
    viewer.controls.enabled = false;
    const local = viewer.toPart(hit.name, hit.point);
    drag = { name: hit.name, local, from: [x, y], started: false, phase: app.clock.t || 0, playing: app.clock.playing };
    if (drag.playing) app.clock.set({ playing: false });
    try { canvas.setPointerCapture(event.pointerId); } catch { /* a pointer that is already gone */ }
    drag.now = app.clock.t || 0;
  }, true);

  const boxOf = (event) => [...zooming.from, ...spot(event)];
  addEventListener("pointermove", (event) => {
    if (!zooming?.from) return;
    const [x0, y0, x1, y1] = boxOf(event);
    Object.assign(box.style, { left: `${Math.min(x0, x1)}px`, top: `${Math.min(y0, y1)}px`,
      width: `${Math.abs(x1 - x0)}px`, height: `${Math.abs(y1 - y0)}px` });
    box.hidden = false;
  });
  addEventListener("pointerup", (event) => {
    if (!zooming?.from) return;
    const [x0, y0, x1, y1] = boxOf(event);
    if (Math.hypot(x1 - x0, y1 - y0) >= 8) viewer.zoomTo([x0, y0, x1, y1]);
    stopZoom();
  });

  root.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const at = spot(event);
    const far = Math.hypot(at[0] - drag.from[0], at[1] - drag.from[1]);
    if (drag.still) {
      if (far < STILL || !event.buttons) return;
      note.style.left = `${at[0] + 14}px`;
      note.style.top = `${at[1] + 14}px`;
      note.hidden = false;
      return;
    }
    if (!drag.started && far < STILL) return;
    drag.started = true;
    canvas.style.cursor = "grabbing";
    const path = viewer.pathOf(drag.name, drag.local);
    const turns = motion().turns ?? 1;
    const next = nearestPhase(path, at, drag.now, reachOf(path.length, turns));
    if (next !== drag.now) show((drag.now = next));
  }, true);

  const release = () => {
    note.hidden = true;
    if (drag && !drag.still && !drag.started && drag.playing) app.clock.set({ playing: true });
    end();
  };
  addEventListener("pointerup", release);
  addEventListener("pointercancel", release);
  addEventListener("keydown", (event) => {
    if (event.key === "Escape" && zooming) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return stopZoom();
    }
    if (event.key !== "Escape" || !drag?.started) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    show(drag.phase);
    if (drag.playing) app.clock.set({ playing: true });
    end();
  }, true);
}

