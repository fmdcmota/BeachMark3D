// Numbered balloons round the model on screen, numbered as the parts list numbers its lines. They
// stand outside the model, point at a place where the part is seen, and follow the view.

import { anchors, balloonPlaces, paint } from "./drawing.js";
import { partLines } from "./parts-list.js";

const R = 11; // px
const SVG = "http://www.w3.org/2000/svg";
const PAUSE = 150; // ms between two placings while the view moves

/** The visible parts as the camera sees them, in half pixels. */
function seenBy(viewer, width, height) {
  const { camera, clip, options } = viewer;
  const m = camera.projectionMatrix.clone().multiply(camera.matrixWorldInverse).elements;
  const shown = [];
  const names = [];
  for (const [name, { solid, group }] of viewer.bodies) {
    if (!solid || !group.visible) continue;
    group.updateMatrixWorld();
    const g = group.matrixWorld.elements;
    const p = solid.positions;
    const points = new Float64Array(p.length);
    for (let i = 0; i < p.length; i += 3) {
      const v = [0, 1, 2].map((k) => g[k] * p[i] + g[4 + k] * p[i + 1] + g[8 + k] * p[i + 2] + g[12 + k]);
      const [x, y, z, w] = [0, 1, 2, 3].map((k) => m[k] * v[0] + m[4 + k] * v[1] + m[8 + k] * v[2] + m[12 + k]);
      const cut = options.section && clip.normal.x * v[0] + clip.normal.y * v[1] + clip.normal.z * v[2] + clip.constant < 0;
      points.set(w > 0 && !cut ? [((x / w + 1) / 2) * width, ((1 - y / w) / 2) * height, z / w] : [NaN, NaN, NaN], i);
    }
    shown.push({ points, index: solid.index });
    names.push(name);
  }
  return { shown, names };
}

export function mountBalloons(app) {
  let layer = null; // the drawing over the view, while the balloons are on
  let lines = null;
  let key = "";
  let due = 0;
  let timer = null;

  const place = () => {
    const viewer = app.viewer;
    if (!layer || !app.state.design || viewer.filming || viewer.frame || viewer.canvas.hidden) return;
    const { width, height } = viewer.view;
    const { shown, names } = seenBy(viewer, Math.round(width / 2), Math.round(height / 2));
    const picture = paint(shown, Math.round(width / 2), Math.round(height / 2));
    lines ??= partLines(app);
    const groups = lines.map((line) => line.bodies.map((body) => names.indexOf(body)).filter((id) => id >= 0));
    const points = anchors(picture, groups).map((p) => p && [2 * p[0], 2 * p[1]]);
    const found = points.flatMap((p, i) => (p ? [{ p, number: i + 1, name: lines[i].name }] : []));
    const all = shown.flatMap(({ points: q }) => Array.from(q)).reduce((box, x, i) => {
      const k = i % 3;
      if (k < 2 && Number.isFinite(x)) {
        box[k] = Math.min(box[k], 2 * x);
        box[k + 2] = Math.max(box[k + 2], 2 * x);
      }
      return box;
    }, [Infinity, Infinity, -Infinity, -Infinity]);
    // The ring of balloons stays inside the view, under whatever lies along its top.
    const gap = 3 * R;
    const edge = R + 4 + gap;
    const top = viewer.room.top + edge;
    const x = Math.max(all[0], edge);
    const y = Math.max(all[1], top);
    const box = { x, y, w: Math.max(Math.min(all[2], width - edge) - x, 0), h: Math.max(Math.min(all[3], height - edge) - y, 0) };
    const at = found.length ? balloonPlaces(found.map((f) => f.p), box, R, gap) : [];
    const unseen = lines.flatMap((line, i) => (points[i] ? [] : [`${i + 1} ${line.name}`]));
    layer.setAttribute("viewBox", `0 0 ${width} ${height}`);
    layer.replaceChildren(...found.map(({ p, number, name }, i) => balloon(p, at[i], number, name)));
    if (unseen.length) {
      const note = document.createElementNS(SVG, "text");
      note.setAttribute("x", 12);
      note.setAttribute("y", height - 10);
      note.textContent = `Not seen from here: ${unseen.join(", ")}`;
      layer.append(note);
    }
  };

  const follow = () => {
    const viewer = app.viewer;
    if (!layer) return;
    const next = JSON.stringify([viewer.camera.matrixWorld.elements, viewer.camera.projectionMatrix.elements,
      viewer.phase, viewer.apart, viewer.view, viewer.hidden.size, viewer.options.section, viewer.room.top]);
    if (next === key || timer) return;
    timer = setTimeout(() => {
      timer = null;
      key = next;
      due = performance.now() + PAUSE;
      place();
      viewer.invalidate(); // in case the view moved on meanwhile
    }, Math.max(0, due - performance.now()));
  };

  const toggle = () => {
    const viewer = app.viewer;
    if (layer) {
      viewer.after.delete(follow);
      layer.remove();
      layer = null;
      return app.emit("shown");
    }
    layer = document.createElementNS(SVG, "svg");
    layer.classList.add("balloons");
    layer.setAttribute("aria-label", "Balloons, numbered as in the parts list");
    viewer.root.append(layer);
    viewer.after.add(follow);
    // Step back a little, to make room round the model.
    const { camera, controls } = viewer;
    camera.position.sub(controls.target).multiplyScalar(1.2).add(controls.target);
    camera.updateMatrixWorld();
    key = "";
    viewer.invalidate();
    app.emit("shown");
  };

  for (const event of ["design", "loadcase", "solids"]) {
    app.on(event, () => {
      lines = null;
      key = "";
    });
  }
  app.provide("balloons", { run: toggle, on: () => Boolean(layer) });
}

function balloon([x, y], [bx, by], number, name) {
  const g = document.createElementNS(SVG, "g");
  const add = (tag, set) => {
    const el = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(set)) el.setAttribute(k, v);
    g.append(el);
    return el;
  };
  const far = Math.hypot(bx - x, by - y) || 1;
  add("line", { x1: x, y1: y, x2: bx + ((x - bx) * R) / far, y2: by + ((y - by) * R) / far });
  add("circle", { class: "dot", cx: x, cy: y, r: 2.5 });
  add("circle", { cx: bx, cy: by, r: R });
  add("text", { x: bx, y: by, "text-anchor": "middle", "dominant-baseline": "central" }).textContent = number;
  add("title", {}).textContent = name;
  return g;
}
