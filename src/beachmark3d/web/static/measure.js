// Measuring in the view: pick a face, an edge, a hole or a corner, or two of them, and read what lies
// between. Sizes that the design states are exact. Those taken from the drawn triangles say so.

import * as T from "./vendor/three.js";
import { copyText } from "./clipboard.js";
import { icon } from "./icons.js";
import { cap, esc, nice } from "./text.js";

const v = {
  dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
  sub: (a, b) => a.map((x, i) => x - b[i]),
  add: (a, b, k = 1) => a.map((x, i) => x + k * b[i]),
  cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
  long: (a) => Math.hypot(...a),
};
const PARALLEL = 0.0009; // the sine of a twentieth of a degree

// ------------------------------------------------------------------ what lies between two places
//
// A place is {type, at, way, r, turn, ends, hole, rim, exact} with lengths in mm: a "point"; a "line"
// with its two `ends`; an "axis" of a hole, a round face or, with `rim`, of a circular edge; a "plane"
// that faces `way`; or the middle of a "ball". `part` is what it is on.

const mm = (name, value, more) => ({ name, value, unit: "mm", ...more });
const degrees = (name, value, more) => ({ name, value, unit: "°", ...more });
const foot = (p, { at, way }) => v.add(at, way, v.dot(v.sub(p, at), way)); // on a line
const onto = (p, { at, way }) => v.add(p, way, -v.dot(v.sub(p, at), way)); // on a plane
const angle = (a, b) => {
  const [s, c] = [v.long(v.cross(a, b)), Math.abs(v.dot(a, b))];
  return (Math.atan2(s, c) * 180) / Math.PI;
};

/** Where two lines come closest: a point on each. */
function closest(a, b) {
  const w = v.sub(a.at, b.at);
  const c = v.dot(a.way, b.way);
  const below = 1 - c * c;
  const [d, e] = [v.dot(a.way, w), v.dot(b.way, w)];
  return [v.add(a.at, a.way, (c * e - d) / below), v.add(b.at, b.way, (e - c * d) / below)];
}

/** What one place measures by itself: {title, rows, line}. The first row is the figure to show. */
export function alone(a) {
  const exact = a.exact !== false;
  if (a.type === "axis") {
    const whole = a.turn > 6;
    const title = whole && a.hole ? "Hole" : a.rim ? (whole ? "Circle" : "Round edge") : a.hole ? "Hollow face" : whole ? "Round face" : "Rounded face";
    const rows = [whole ? mm("Diameter", 2 * a.r, { sign: "⌀" }) : mm("Radius", a.r, { sign: "R" })];
    const deep = v.long(v.sub(a.ends[1], a.ends[0]));
    if (deep > 0) rows.push(mm(a.hole && whole ? "Depth" : "Length", deep));
    return { title, rows, line: null, exact };
  }
  if (a.type === "ball") return { title: "Ball", rows: [mm("Diameter", 2 * a.r, { sign: "⌀" })], line: null, exact };
  if (a.type === "line") return { title: "Edge", rows: [mm("Length", v.long(v.sub(a.ends[1], a.ends[0])))], line: a.ends, exact };
  if (a.type === "plane") return { title: "Flat face", rows: [], line: null, exact };
  return { title: a.loose ? "Place on a curve" : a.name ?? "Corner", line: null, exact, rows: ["X", "Y", "Z"].map((n, i) => mm(n, a.at[i])) };
}

/** What lies between two places: {rows, line, exact}, `line` being the two points it runs between. */
export function between(a, b) {
  const exact = a.exact !== false && b.exact !== false;
  const done = (rows, line = null) => ({ rows, line, exact });
  const spot = (p) => p.type === "point" || p.type === "ball";
  if (spot(b) && !spot(a)) return flip(between(b, a));
  if (b.type === "plane" && !spot(a) && a.type !== "plane") {
    // The middle of a circle, or an axis or edge that runs along the face, has a distance to it.
    const steep = Math.abs(v.dot(a.way, b.way));
    if (a.rim && steep > PARALLEL) return done([mm("Middle to face", Math.abs(v.dot(v.sub(a.at, b.at), b.way)))], [a.at, onto(a.at, b)]);
    if (steep > PARALLEL) return done([degrees("Angle to the face", 90 - angle(a.way, b.way))]);
    const off = Math.abs(v.dot(v.sub(a.at, b.at), b.way));
    const rows = [mm(a.type === "axis" ? "Axis to face" : "Distance", off)];
    if (a.type === "axis" && off > a.r) rows.push(mm(a.hole && a.part === b.part ? "Wall left" : "Gap", off - a.r));
    return done(rows, [a.at, onto(a.at, b)]);
  }
  if (a.type === "plane" && b.type !== "plane") return flip(between(b, a));
  if (a.type === "plane") {
    if (v.long(v.cross(a.way, b.way)) > PARALLEL) return done([degrees("Angle", angle(a.way, b.way))]);
    return done([mm("Distance", Math.abs(v.dot(v.sub(b.at, a.at), a.way)))], [a.at, onto(a.at, b)]);
  }
  if (spot(a)) {
    if (b.type === "plane") return done([mm("Distance", Math.abs(v.dot(v.sub(a.at, b.at), b.way)))], [a.at, onto(a.at, b)]);
    if (b.type === "line" || (b.type === "axis" && !b.rim)) {
      const p = foot(a.at, b);
      return done([mm(b.type === "axis" ? "To the axis" : "Distance", v.long(v.sub(a.at, p)))], [a.at, p]);
    }
    return done(apart(a.at, b.at, b.type === "axis" ? "To the middle" : "Distance"), [a.at, b.at]);
  }
  // Two lines or axes.
  const axes = a.type === "axis" && b.type === "axis";
  if (v.long(v.cross(a.way, b.way)) > PARALLEL) {
    const [p, q] = closest(a, b);
    const off = v.long(v.sub(p, q));
    return done([degrees("Angle", angle(a.way, b.way)), mm(axes ? "Axes pass at" : "Closest", off)], off > 1e-4 ? [p, q] : null);
  }
  const p = foot(a.at, b);
  const off = v.long(v.sub(a.at, p));
  const along = Math.abs(v.dot(v.sub(b.at, a.at), a.way));
  if (!axes) return done([mm(a.type === b.type ? "Distance" : "Edge to axis", off)], [a.at, p]);
  if (off < 5e-4) {
    const rows = a.rim && b.rim && along > 5e-4 ? [mm("Along the axis", along)] : [mm("Between axes", 0)];
    const play = 2 * Math.abs(a.r - b.r);
    if (play > 5e-4) rows.push(mm(a.hole !== b.hole ? "Play on the diameter" : "Difference in diameter", play));
    return done(rows, along > 5e-4 && a.rim && b.rim ? [a.at, b.at] : null);
  }
  const rows = [mm("Between axes", off)];
  const gap = off - a.r - b.r;
  if (gap > 0 && a.turn > 6 && b.turn > 6) rows.push(mm(a.hole && b.hole && a.part === b.part ? "Wall between" : "Gap", gap));
  if (a.rim && b.rim && along > 5e-4) rows.push(mm("Along the axis", along));
  return done(rows, [a.at, p]);
}

const flip = ({ rows, line, exact }) => ({ rows, exact, line: line && [line[1], line[0]] });

function apart(p, q, name) {
  const by = v.sub(q, p).map(Math.abs);
  const rows = [mm(name, v.long(by))];
  if (by.filter((x) => x > 5e-4).length > 1) rows.push(...["X", "Y", "Z"].map((n, i) => mm(`Along ${n}`, by[i], { minor: true })));
  return rows;
}

/** A measured figure: to a thousandth where the design states it, to a hundredth where it is drawn. */
export function figure(value, exact = true) {
  const places = exact ? 3 : 2;
  const text = (Math.abs(value) < 0.5 * 10 ** -places ? 0 : value).toLocaleString("en-GB", { maximumFractionDigits: places });
  return text.replace("-", "−");
}

const written = ({ value, unit, sign = "" }, exact) => `${sign}${figure(value, exact)}${unit === "°" ? "" : " "}${unit}`;

/** The measurement as lines to paste. */
export function asText(picks, found) {
  const where = picks.map((p) => p.label).join(" to ");
  return [where, ...found.rows.map((r) => `${r.name}: ${written(r, found.exact)}`), !found.exact && FROM_DRAWING]
    .filter(Boolean).join("\n");
}

/** Edges as pairs of points, joined into runs as long as they go. */
export function joined(pairs) {
  const key = (p) => p.map((x) => Math.round(x * 1e4)).join();
  const at = new Map();
  for (const pair of pairs) for (const p of pair) at.set(key(p), [...(at.get(key(p)) ?? []), pair]);
  const used = new Set();
  const on = (run) => {
    for (let more = true; more;) {
      const end = key(run.at(-1));
      const pair = at.get(end).find((o) => !used.has(o));
      more = Boolean(pair);
      if (!pair) break;
      used.add(pair);
      run.push(key(pair[0]) === end ? pair[1] : pair[0]);
    }
    return run;
  };
  const out = [];
  for (const pair of pairs) {
    if (used.has(pair)) continue;
    used.add(pair);
    out.push(on(on([...pair]).reverse()));
  }
  return out;
}

const FROM_DRAWING = "From the drawn triangles";

// ------------------------------------------------------------------ in the view

const CORNER = 9; // px within which a corner or the middle of a hole takes the pointer
const EDGE = 7;

/** `layer` is the layer over the model. */
export function mountMeasure(app, viewer, layer) {
  const box = document.createElement("section");
  box.className = "measured";
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", "Measure");
  box.hidden = true;
  layer.append(box);
  const tag = document.createElement("div");
  tag.className = "tag dim measure-tag";
  tag.setAttribute("aria-hidden", "true"); // the box says the same
  tag.hidden = true;
  layer.append(tag);

  let on = false;
  let near = null; // what the pointer is on
  let picks = [];
  let veils = [];
  const project = new T.Vector3();

  const vector = (p, matrix) => new T.Vector3(...p).applyMatrix4(matrix);
  const world = (p, matrix) => vector(p, matrix).toArray();
  const turned = (p, matrix) => new T.Vector3(...p).transformDirection(matrix).toArray();

  /** A pick as a place in the world, as it is shown or, with `together`, not pulled apart. */
  const placeOf = (pick, together) => {
    const matrix = viewer.placeOf(pick.part, together);
    const { of } = pick;
    return { ...of, part: pick.part, at: world(of.at, matrix), way: of.way && turned(of.way, matrix), ends: of.ends?.map((p) => world(p, matrix)) };
  };

  const label = (part, of) => `${alone(of).title} of ${nice(part)}`;

  /** The face under the pointer as a place, in the axes of its part. `at` is where it was met. */
  function facePick({ name, triangle, point }) {
    const features = triangle === null ? null : viewer.features(name);
    const inside = viewer.placeOf(name).clone().invert();
    const at = world(point.toArray(), inside);
    const face = features?.faceAt(triangle);
    let of = { type: "point", at, loose: true, exact: false };
    if (face?.kind === "flat") of = { type: "plane", at: v.add(at, face.normal, -v.dot(v.sub(at, face.at), face.normal)), way: face.normal, exact: face.exact };
    if (face?.kind === "ball") of = { type: "ball", at: face.at, r: face.r, exact: true };
    if (face?.kind === "round") {
      const ends = [face.from, face.to].map((along) => v.add(face.at, face.axis, along));
      of = { type: "axis", at: v.add(face.at, face.axis, (face.from + face.to) / 2), way: face.axis, r: face.r, turn: face.turn, hole: face.hole, ends, exact: face.exact };
    }
    return { part: name, of, triangles: face && face.kind !== "curved" ? face.triangles : null, label: label(name, of) };
  }

  /** What to pick at a place on the screen: a corner or the middle of a circle that is near, then an
   *  edge, then the face. Only what can be seen counts. */
  function find(x, y) {
    const { width, height } = viewer.view;
    const screen = (p) => {
      project.copy(p).project(viewer.camera);
      return project.z < 1 ? [((project.x + 1) / 2) * width, ((1 - project.y) / 2) * height] : null;
    };
    const found = [];
    const met = viewer.hit(x, y);
    for (const [name, entry] of viewer.bodies) {
      if (!entry.mesh || !entry.group.visible || viewer.broken?.entry === entry) continue;
      if (met?.name !== name && !under(entry, screen, x, y)) continue;
      const features = viewer.features(name);
      const matrix = viewer.placeOf(name);
      const add = (off, rank, at, make) => found.push({ off, rank, at, make });
      for (const p of features.corners) {
        const w = vector(p, matrix);
        const s = screen(w);
        const off = s ? Math.hypot(s[0] - x, s[1] - y) : Infinity;
        if (off < CORNER) add(off, 0, w, () => ({ part: name, of: { type: "point", at: p, exact: features.exact } }));
      }
      for (const edge of features.edges) {
        /** The circle, with what the round face that it ends says of it: a hole and its depth. */
        const circle = () => {
          const face = features.behind(edge);
          const ends = face ? [face.from, face.to].map((along) => v.add(face.at, face.axis, along)) : [edge.at, edge.at];
          return { type: "axis", rim: true, at: edge.at, way: edge.axis, r: edge.r, turn: edge.turn, hole: face?.hole, ends, exact: edge.exact };
        };
        let best = null;
        for (const [a, b] of edge.points) {
          const [p, q] = [screen(vector(a, matrix)), screen(vector(b, matrix))];
          if (!p || !q) continue;
          const [dx, dy] = [q[0] - p[0], q[1] - p[1]];
          const t = Math.min(1, Math.max(0, ((x - p[0]) * dx + (y - p[1]) * dy) / (dx * dx + dy * dy || 1)));
          const off = Math.hypot(p[0] + t * dx - x, p[1] + t * dy - y);
          if (off < (best?.off ?? EDGE)) best = { off, at: vector(v.add(a, v.sub(b, a), t), matrix) };
        }
        if (edge.kind === "circle") {
          // The middle of a hole is empty, so the rim is what must be seen.
          const s = screen(vector(edge.at, matrix));
          const off = s ? Math.hypot(s[0] - x, s[1] - y) : Infinity;
          const rim = screen(vector(edge.points[0][0], matrix));
          const wide = s && rim ? Math.hypot(rim[0] - s[0], rim[1] - s[1]) : 0;
          if (off < CORNER && off < wide * 0.5 && edge.turn > 6) {
            add(off, 0, vector(edge.points[0][0], matrix), () => ({ part: name, of: circle(), edge }));
          }
        }
        if (!best) continue;
        add(best.off, 1, best.at, () => ({ part: name, edge, of: edge.kind === "circle" ? circle() : edge.kind === "line"
          ? { type: "line", at: v.add(edge.a, v.sub(edge.b, edge.a), 0.5), way: unit(v.sub(edge.b, edge.a)), ends: [edge.a, edge.b], exact: edge.exact }
          : { type: "point", at: world(best.at.toArray(), matrix.clone().invert()), loose: true, exact: false } }));
      }
    }
    found.sort((a, b) => a.rank - b.rank || a.off - b.off);
    for (const one of found.slice(0, 6)) {
      if (!viewer.sees(one.at)) continue;
      const pick = one.make();
      return { ...pick, label: label(pick.part, pick.of) };
    }
    return met && facePick(met);
  }

  /** Whether a part may lie at a place on the screen, by the ball that holds it. */
  function under({ mesh, group }, screen, x, y) {
    const { center, radius } = mesh.geometry.boundingSphere;
    const middle = center.clone().applyMatrix4(group.matrixWorld);
    const s = screen(middle);
    if (!s) return false;
    const side = new T.Vector3().setFromMatrixColumn(viewer.camera.matrixWorld, 0).multiplyScalar(radius).add(middle);
    const edge = screen(side);
    return !edge || Math.hypot(s[0] - x, s[1] - y) < Math.hypot(edge[0] - s[0], edge[1] - s[1]) * 1.1 + CORNER;
  }

  const same = (a, b) => a && b && a.part === b.part && a.edge === b.edge && a.triangles === b.triangles &&
    (a.triangles || a.edge || a.of.at.every((x, i) => x === b.of.at[i]));

  const cover = () => {
    for (const away of veils) away();
    veils = [];
    for (const pick of picks) if (pick.triangles) veils.push(viewer.veil(pick.part, pick.triangles, 0.42));
    if (near?.triangles && !picks.some((p) => same(p, near))) veils.push(viewer.veil(near.part, near.triangles, 0.2));
  };

  const result = () => {
    if (!picks.length) return null;
    const places = picks.map((p) => placeOf(p, true));
    return places.length > 1 ? between(...places) : alone(places[0]);
  };

  // ---------------------------------------------------------------- the box

  let said = "";
  function show() {
    const found = result();
    const rows = found?.rows ?? [];
    const line = (pick, i) => `<li><span class="m-n num">${i + 1}</span><span class="clip" title="${esc(cap(pick.label))}">${esc(cap(pick.label))}</span></li>`;
    const ask = !picks.length ? "Click a face, an edge, a hole or a corner" : picks.length === 1 ? "Click another to measure between" : "";
    box.innerHTML = `
      <header><h2>Measure</h2><button type="button" class="cmd bare" data-close aria-label="Stop measuring" data-tip="Stop measuring" data-keys="Escape">${icon("close")}</button></header>
      ${picks.length ? `<ol>${picks.map(line).join("")}</ol>` : ""}
      ${rows.length ? `<dl class="num">${rows.map((r, i) => `<div class="${i ? r.minor ? "minor" : "" : "main"}"><dt>${r.name}</dt><dd>${figureOf(r, found.exact)}</dd></div>`).join("")}</dl>` : ""}
      ${rows.length && !found.exact ? `<p class="m-from">${FROM_DRAWING}</p>` : ""}
      ${viewer.apart && picks.length > 1 ? '<p class="m-from">With the parts put together</p>' : ""}
      ${ask ? `<p class="m-ask">${ask}</p>` : ""}
      ${rows.length ? `<footer><button type="button" class="btn plain" data-copy>Copy</button><kbd>Ctrl+C</kbd></footer>` : ""}`;
    // Said once for each pick, not for every step of the motion.
    const words = picks.length ? `${cap(picks.at(-1).label)}. ${rows.filter((r) => !r.minor).map((r) => `${r.name} ${written(r, found.exact)}`).join(", ")}. ${ask}` : ask;
    if (words !== said) app.say?.(said = words);
    viewer.invalidate();
  }

  const figureOf = (row, exact) => `${row.sign ? `<span class="m-sign">${row.sign}</span>` : ""}${exact ? "" : "≈ "}${figure(row.value, exact)}<span class="unit">${row.unit}</span>`;

  /** The figures again while the mechanism moves, without drawing the box anew. */
  function refresh() {
    const found = result();
    if (!found) return;
    const cells = box.querySelectorAll("dd");
    if (cells.length !== found.rows.length) return void show();
    found.rows.forEach((row, i) => {
      const next = figureOf(row, found.exact);
      if (cells[i].dataset.now !== next) cells[i].innerHTML = cells[i].dataset.now = next;
    });
  }

  async function copy() {
    const found = result();
    if (!found?.rows.length) return;
    await copyText(app, asText(picks, found));
  }

  box.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) stop();
    if (e.target.closest("[data-copy]")) copy();
  });

  // ---------------------------------------------------------------- what is drawn over the model

  function paint(pen, onScreen) {
    if (!on) return;
    const at = (p) => onScreen(project.set(...p));
    const stroke = (points, width, dash = []) => {
      const list = points.map(at);
      if (!list.every(Boolean)) return;
      pen.ctx.setLineDash(dash);
      pen.line(list, width);
      pen.ctx.setLineDash([]);
    };
    const mark = (p, strong) => {
      const s = at(p);
      if (!s) return;
      const { ctx } = pen;
      ctx.beginPath();
      ctx.rect(s[0] - 4, s[1] - 4, 8, 8);
      ctx.lineWidth = 3.5;
      ctx.strokeStyle = pen.rim;
      ctx.stroke();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = pen.ink;
      ctx.stroke();
      if (strong) {
        ctx.fillStyle = pen.ink;
        ctx.fillRect(s[0] - 2, s[1] - 2, 4, 4);
      }
    };
    pen.ink = viewer.colours.accent;
    const each = [...picks.map((pick) => [pick, true]), ...(near && !picks.some((p) => same(p, near)) ? [[near, false]] : [])];
    for (const [pick, strong] of each) {
      const matrix = viewer.placeOf(pick.part);
      const place = placeOf(pick);
      if (pick.edge) for (const run of (pick.runs ??= joined(pick.edge.points))) stroke(run.map((p) => world(p, matrix)), strong ? 2.5 : 2);
      if (place.type === "axis") {
        // The axis as a centre line, a little longer than the hole.
        const along = place.ends.map((p) => v.dot(v.sub(p, place.at), place.way));
        const past = place.r * 0.6;
        stroke([v.add(place.at, place.way, Math.min(...along) - past), v.add(place.at, place.way, Math.max(...along) + past)], 1.1, [9, 3, 2, 3]);
        cross(pen, at(place.at));
      } else if (place.type === "point" || place.type === "ball") mark(place.at, strong);
    }
    pen.ctx.setLineDash([]);
    dimension(pen, at);
  }

  function cross(pen, s) {
    if (!s) return;
    pen.line([[s[0] - 5, s[1]], [s[0] + 5, s[1]]], 1.2);
    pen.line([[s[0], s[1] - 5], [s[0], s[1] + 5]], 1.2);
  }

  /** The line that the figure stands for, with a head at either end, and the figure on it. */
  function dimension(pen, at) {
    const shown = picks.map((p) => placeOf(p));
    const found = !shown.length ? null : shown.length > 1 ? between(...shown) : alone(shown[0]);
    const row = result()?.rows[0];
    let middle = null;
    if (found?.line) {
      const [p, q] = found.line.map(at);
      if (p && q) {
        const far = Math.hypot(q[0] - p[0], q[1] - p[1]);
        // Where the line ends beside what was picked, a thin one leads on to it.
        const last = at(shown.at(-1).at);
        if (last && Math.hypot(last[0] - q[0], last[1] - q[1]) > 6) pen.line([q, last], 0.9);
        pen.line([p, q], 1.5);
        if (far > 22) for (const [from, to] of [[p, q], [q, p]]) pen.head(from, to, 8);
        middle = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, far > 1 ? Math.atan2(q[1] - p[1], q[0] - p[0]) : 0];
      }
    } else if (shown.length === 1 && shown[0].r) middle = [...(at(shown[0].at) ?? [NaN, NaN]), 0];
    tag.hidden = !(middle && row && Number.isFinite(middle[0]));
    if (tag.hidden) return;
    const text = figureOf(row, result().exact);
    if (tag.dataset.now !== text) tag.innerHTML = `<span class="num">${tag.dataset.now = text}</span>`;
    // Beside the line, on the side that looks up, so that the line stays in sight.
    const [w, h] = [tag.offsetWidth, tag.offsetHeight];
    const [nx, ny] = [Math.sin(middle[2]), -Math.cos(middle[2])];
    const side = ny > 0.05 ? -1 : 1;
    const away = Math.abs(nx) * (w / 2) + Math.abs(ny) * (h / 2) + 9;
    const { width, height } = viewer.view;
    const left = Math.min(width - w - 8, Math.max(8, middle[0] + side * nx * away - w / 2));
    const top = Math.min(height - h - 8, Math.max(8, middle[1] + side * ny * away - h / 2));
    tag.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  // ---------------------------------------------------------------- on and off

  const tool = {
    move(x, y) {
      const next = find(x, y);
      viewer.canvas.style.cursor = next ? "crosshair" : "";
      if (same(near, next) || (!near && !next)) return;
      near = next;
      cover();
      viewer.invalidate();
    },
    press(x, y) {
      near = find(x, y);
      if (!near) picks = [];
      else if (picks.length === 1 && same(picks[0], near)) picks = [];
      else picks = picks.length === 1 ? [picks[0], near] : [near];
      cover();
      show();
    },
    leave() {
      near = null;
      cover();
      viewer.invalidate();
    },
  };

  function start() {
    on = true;
    viewer.tool = tool;
    viewer.painters.add(paint);
    viewer.after.add(refresh);
    app.hover(null);
    box.hidden = false;
    layer.classList.add("measuring");
    show();
    app.emit("shown");
  }

  function stop() {
    if (!on) return;
    on = false;
    picks = [];
    near = null;
    said = "";
    cover();
    viewer.tool = null;
    viewer.painters.delete(paint);
    viewer.after.delete(refresh);
    viewer.canvas.style.cursor = "";
    const inside = box.contains(document.activeElement);
    box.hidden = tag.hidden = true;
    layer.classList.remove("measuring");
    if (inside) viewer.canvas.focus({ preventScroll: true });
    viewer.invalidate();
    app.emit("shown");
  }

  app.provide("measure", { run: () => (on ? stop() : start()), on: () => on });
  // Escape ends measuring before it lets go of what is chosen.
  app.provide("none", () => (on ? stop() : app.select(null)));
  addEventListener("keydown", (e) => {
    if (!on || e.defaultPrevented) return;
    if (e.key === "Escape" && !e.target.closest?.("input, textarea, [popover], dialog")) return stop();
    if (e.key.toLowerCase() === "c" && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && !String(getSelection())
      && !e.target.closest?.("input, textarea")) {
      e.preventDefault();
      copy();
    }
    if (e.key === "Backspace" && picks.length && !e.target.closest?.("input, textarea")) {
      e.preventDefault();
      picks.pop();
      cover();
      show();
    }
  });
  // New shapes may not have the faces that were picked.
  app.on("solids", () => {
    veils = [];
    near = null;
    picks = [];
    if (on) show();
  });
  app.on("design", ({ fresh }) => fresh && stop());
  app.on("visibility", ({ body, visible }) => {
    if (visible || !picks.some((p) => p.part === body)) return;
    picks = picks.filter((p) => p.part !== body);
    cover();
    show();
  });
  app.on("theme", () => on && cover());
  return { get on() { return on; }, stop };
}

const unit = (a) => { const l = v.long(a) || 1; return a.map((x) => x / l); };
