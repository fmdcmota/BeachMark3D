// Click where a load pushes. On a hole or a shaft the middle of its axis is taken, on any other face the
// point that was clicked; three buttons beside the arrow say which way. Neither size nor way is guessed.

import * as T from "./vendor/three.js";
import { STILL_WORDS, standsStill } from "./planned.js";
import { cap, esc, nice } from "./text.js";

const WORDS = "Click where it pushes. Escape to type it instead.";
const AROUND = 4.5; // rad of a round face that make it a hole or a shaft, not a rounded end or a fillet
const LONG = 56; // px of the arrow

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const minus = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const along = (a, b, k) => [a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2]];
const unit = (a) => {
  const l = Math.hypot(...a) || 1;
  return a.map((x) => x / l);
};
const rounded = (v, places) => v.map((x) => Math.round(x * 10 ** places) / 10 ** places + 0); // + 0: no -0

/** A point of the world in the axes of a part that stands at `matrix`, as it is drawn now. */
export function inPart({ elements: e }, point) {
  const from = minus(point, [e[12], e[13], e[14]]);
  return [0, 4, 8].map((c) => dot([e[c], e[c + 1], e[c + 2]], from));
}

/** What a click on triangle `t` at `point`, in the axes of the part, stands for: {at, normal, snapped}.
 *  `normal` looks out of the face, and is null when the face is not known. */
export function pickedPlace(features, t, point) {
  const clicked = { at: rounded(point, 1), normal: null, snapped: false };
  if (!features || t === null) return clicked;
  const face = features.faceAt(t);
  if (face.kind === "flat") return { ...clicked, normal: face.normal };
  if (face.kind === "ball") return { ...clicked, normal: unit(minus(point, face.at)) };
  if (face.kind !== "round") return { ...clicked, normal: features.mesh.normals[t] };
  const out = unit(minus(point, along(face.at, face.axis, dot(minus(point, face.at), face.axis))));
  const normal = face.hole ? out.map((x) => -x) : out;
  if (face.turn < AROUND) return { ...clicked, normal };
  return { at: rounded(along(face.at, face.axis, (face.from + face.to) / 2), 3), normal, snapped: true };
}

/** The direction of a load by its button: "into", "against" or "down". */
export function directionOf(how, normal) {
  if (how === "into") return { part: rounded(normal.map((x) => -x), 4) };
  return how === "down" ? [0, 0, -1] : "against_motion";
}

const placing = ({ pos, quat }) => new T.Matrix4().compose(new T.Vector3(...pos), new T.Quaternion(...quat), new T.Vector3(1, 1, 1));

/** Where a click on a flat round end, the end of a pin, lies on the pin's axis, and the parts
 *  that are jointed about that axis: {at: in the pin's axes, others: [{name, at: in that part's}]},
 *  or null for any other face. */
export function pinEnd(design, name, features, t) {
  const face = t !== null && features?.faceAt(t);
  if (face?.kind !== "flat") return null;
  const corners = face.triangles.flatMap((i) => features.triangle(i));
  const [low, high] = [0, 1].map((end) => [0, 1, 2].map((k) => Math[end ? "max" : "min"](...corners.map((p) => p[k]))));
  const centre = low.map((x, k) => (x + high[k]) / 2);
  const far = Math.max(...corners.map((p) => Math.hypot(...minus(p, centre))));
  const area = face.triangles.reduce((sum, i) => sum + features.mesh.areas[i], 0);
  if (area < 0.9 * Math.PI * far * far) return null; // not a disc
  const bodies = new Map((design?.bodies ?? []).map((b) => [b.name, b]));
  if (!bodies.has(name)) return null;
  const mine = placing(bodies.get(name).placement);
  const world = new T.Vector3(...centre).applyMatrix4(mine);
  const out = new T.Vector3(...face.normal).transformDirection(mine);
  const others = [];
  for (const joint of design.joints ?? []) {
    const other = joint.parent === name ? joint.child : joint.child === name ? joint.parent : null;
    if (!bodies.has(other)) continue;
    const axis = new T.Vector3(0, 0, 1).applyQuaternion(new T.Quaternion(...joint.quat));
    const off = world.clone().sub(new T.Vector3(...joint.pos));
    if (Math.abs(axis.dot(out)) < 0.99 || off.cross(axis).length() > 0.5 * far) continue;
    const there = world.clone().applyMatrix4(placing(bodies.get(other).placement).invert()).toArray();
    others.push({ name: other, at: rounded(there, 3) });
  }
  return others.length ? { at: rounded(centre, 3), others } : null;
}

/** `load` on the part and at the point of a click. A click does not say which way it pushes, so
 *  the direction stays needed until one is chosen. One that belonged to a face clicked before goes. */
export function placedLoad(load, body, place) {
  const out = { ...load, body, at: place.at.map((v) => `${v} mm`) };
  if (out.direction?.part) delete out.direction;
  return out;
}

/** `layer` is the layer over the model. */
export function mountPush(app, viewer, layer) {
  const card = document.createElement("div");
  card.className = "push-card";
  card.hidden = true;
  layer.append(card);
  const P = new T.Vector3();
  let picking = null; // {index, near: {name, place} or null}
  let placed = null; // {index, name, at, point, normal}: the card and the arrow stand by it

  const { state } = app;
  const loads = () => state.loadcase?.load ?? [];
  const inWorld = (name, point) => new T.Vector3(...point).applyMatrix4(viewer.placeOf(name)).toArray();
  const turned = (name, way) => new T.Vector3(...way).transformDirection(viewer.placeOf(name)).toArray();
  const write = (index, load, label) => app.change([{ path: ["load"], value: loads().map((l, i) => (i === index ? load : l)) }], label);

  /** The load by which the card stands, while it is still where it was clicked. */
  function held() {
    const load = placed && loads()[placed.index];
    const stays = load && load.body === placed.name && !("moment" in load) && String(load.at) === placed.at;
    return stays && !(state.result && !state.stale) && viewer.bodies.get(placed.name)?.group.visible ? load : null;
  }

  function close() {
    placed = null;
    card.hidden = true;
    viewer.invalidate();
  }

  // ---------------------------------------------------------------- picking

  function find(x, y) {
    const met = viewer.hit(x, y);
    if (!met) return null;
    const features = met.triangle === null ? null : viewer.features(met.name);
    const point = inPart(viewer.placeOf(met.name), met.point.toArray());
    const end = pinEnd(state.design, met.name, features, met.triangle);
    if (!end) return { name: met.name, place: pickedPlace(features, met.triangle, point) };
    // The end of a pin stands for its axis, and the parts that turn on it can be chosen instead.
    const on = [{ name: met.name, at: end.at }, ...end.others];
    return { name: met.name, place: { at: end.at, normal: null, snapped: true }, on };
  }

  const tool = {
    move(x, y) {
      if (!picking) return;
      picking.near = find(x, y);
      viewer.canvas.style.cursor = picking.near ? "crosshair" : "";
      app.hover(picking.near ? { kind: "body", name: picking.near.name } : null); // lit, and named below
      viewer.invalidate();
    },
    press(x, y) {
      const found = find(x, y);
      if (found) picking?.ask.end(found); // a click on nothing changes nothing
    },
    leave() {
      if (picking) picking.near = null;
      app.hover(null);
      viewer.invalidate();
    },
  };

  function start({ index }) {
    if (viewer.canvas.hidden || !loads()[index]) return; // nothing to click on: the fields are there
    if (app.isOn("measure")) app.do("measure");
    // Another load was being placed: that ends without a word, or its page would come back.
    if (picking && picking.index !== index) {
      picking.ask.quiet = true;
      picking.ask.end(null);
    }
    close();
    const ask = {
      want: "place", key: `push ${index}`, words: WORDS, tool,
      done(found) {
        picking = null;
        viewer.invalidate();
        const load = loads()[index];
        if (!load) return;
        if (!found) return ask.quiet || app.emit("ask", { path: `load.${index}.at` }); // to be typed instead
        const { name, place, on } = found;
        const next = placedLoad(load, name, place);
        placed = { index, name, at: String(next.at), point: place.at, normal: place.normal, on };
        write(index, next, `Load placed on ${nice(name)}`);
        app.emit("ask", { path: `load.${index}.force` });
        viewer.invalidate();
      },
    };
    app.emit("pick", ask);
    if (ask.end) picking = { index, ask, near: null }; // not when the same button ended the pick
  }

  // ---------------------------------------------------------------- the card

  function fill(load) {
    const chosen = load.direction;
    const is = (how) => (how === "into"
      ? Boolean(placed.normal) && String(chosen?.part) === String(directionOf("into", placed.normal).part)
      : String(chosen) === String(directionOf(how, null)));
    const choice = (how, words) => `<button type="button" data-how="${how}" aria-pressed="${is(how)}">${words}</button>`;
    const motion = state.design?.motion;
    const which = (placed.on ?? []).map((p) => `<button type="button" data-on="${esc(p.name)}" aria-pressed="${p.name === load.body}">On the ${esc(nice(p.name))}</button>`);
    const parts = which.length ? `<div class="seg" role="group" aria-label="Which part it pushes">${which.join("")}</div>` : "";
    const html = `${parts}<div class="seg" role="group" aria-label="Which way it pushes">${placed.normal ? choice("into", "Into the face") : ""}${
      choice("against", "Against the motion")}${choice("down", "Straight down")}</div>${
      chosen?.part ? `<p>Turns with the ${esc(nice(load.body))}</p>` : ""}${
      standsStill(state.design, motion, load) ? `<p class="still" role="status">${esc(STILL_WORDS)}</p>` : ""}`;
    if (card.dataset.now !== html) card.innerHTML = card.dataset.now = html;
  }

  card.addEventListener("click", (e) => {
    const on = placed?.on?.find((p) => p.name === e.target.closest("[data-on]")?.dataset.on);
    const moved = on && held();
    if (moved) {
      const next = placedLoad(moved, on.name, { at: on.at, normal: null, snapped: true });
      placed = { ...placed, name: on.name, at: String(next.at), point: on.at };
      write(placed.index, next, `Load placed on ${nice(on.name)}`);
      return;
    }
    const how = e.target.closest("[data-how]")?.dataset.how;
    const load = how && held();
    if (!load) return;
    write(placed.index, { ...load, direction: directionOf(how, placed.normal) }, `${cap(nice(load.name ?? "load"))}: direction`);
    app.emit("ask", { path: `load.${placed.index}.force` });
  });

  function stand() {
    const load = held();
    card.hidden = !load;
    if (!load) return;
    fill(load);
    P.set(...inWorld(placed.name, placed.point)).project(viewer.camera);
    const { width, height } = viewer.view;
    const [x, y] = [((P.x + 1) / 2) * width, ((1 - P.y) / 2) * height];
    const [w, h] = [card.offsetWidth, card.offsetHeight];
    const left = Math.min(width - w - 8, Math.max(8, x + 24));
    const top = Math.min(height - h - 8, Math.max(8, y + 24));
    card.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  // ---------------------------------------------------------------- what is drawn over the model

  /** Which way the force goes now, in the world, or null where it has no direction. */
  function way(load) {
    const { direction } = load;
    if (direction === "against_motion") {
      const track = state.design?.motion?.bodies[load.body];
      if (!track) return null;
      const n = track.pos.length;
      const i = Math.floor((viewer.phase ?? 0) * n) % n;
      const at = (k) => new T.Vector3(...placed.point).applyQuaternion(new T.Quaternion(...track.quat[k])).add(new T.Vector3(...track.pos[k]));
      const moved = at((i + 1) % n).sub(at((i + n - 1) % n));
      return moved.length() > 1e-3 ? moved.normalize().negate().toArray() : null;
    }
    if (direction?.part) return turned(load.body, direction.part.map(Number));
    return Array.isArray(direction) ? unit(direction.map(Number)) : null;
  }

  function paint(pen, onScreen) {
    const screen = (p) => onScreen(P.set(...p));
    const ring = ([x, y]) => {
      pen.line([[x - 7, y], [x - 2, y]], 1.5);
      pen.line([[x + 2, y], [x + 7, y]], 1.5);
      pen.line([[x, y - 7], [x, y - 2]], 1.5);
      pen.line([[x, y + 2], [x, y + 7]], 1.5);
    };
    pen.ink = viewer.colours.accent;
    const near = picking?.near;
    if (near) {
      const s = screen(inWorld(near.name, near.place.at));
      if (s) ring(s);
    }
    const load = held();
    if (!load) return;
    const at = inWorld(placed.name, placed.point);
    const tip = screen(at);
    if (!tip) return;
    ring(tip);
    // Once a force is typed, the model draws its own arrow.
    if (viewer.options.forces && viewer.loads?.applied.some((a) => a.name === load.name && a.body === load.body)) return;
    const to = way(load);
    const behind = to && screen(along(at, unit(to), -1));
    if (!behind) return;
    const [dx, dy] = [tip[0] - behind[0], tip[1] - behind[1]];
    const size = Math.hypot(dx, dy);
    if (size < 0.2) return; // it points at the eye
    const tail = [tip[0] - (dx / size) * LONG, tip[1] - (dy / size) * LONG];
    pen.line([tail, tip], 2.5);
    pen.head(tail, tip, 10, { width: 2 });
  }

  viewer.painters.add(paint);
  viewer.after.add(stand);
  app.on("push", start);
  app.on("loadcase", () => viewer.invalidate());
  app.on("motion", () => viewer.invalidate());
  app.on("select", (ref) => ref && close());
  app.on("design", ({ fresh }) => fresh && close());
  app.on("shown", () => picking && app.isOn("measure") && picking.ask.end(null));
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && placed && !picking && !e.target.closest?.("input, textarea, [popover], dialog")) close();
  });
}
