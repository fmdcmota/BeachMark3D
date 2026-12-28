// What a drawn part is made of, as one would measure it: flat and round faces, straight edges, circles
// and corners. Sizes come from the shapes of the design where they fit what is drawn, and else from the
// drawn triangles, which `exact` tells apart. Lengths in mm, in the axes of the part. No page needed.

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const long = (a) => Math.hypot(a[0], a[1], a[2]);
const unit = (a) => { const l = long(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

const NEAR = 0.015; // mm that a corner of the drawing may lie off a circle of the design
const fitNear = (r) => 0.002 + Math.min(r, 20) * 3e-4; // and off one that is found from the drawing alone
const CHORD = 0.975; // of the radius: a straight piece that cuts deeper is no facet of the circle
const SMOOTH = Math.cos((25 * Math.PI) / 180);
const FLAT = Math.cos((0.1 * Math.PI) / 180);

// ------------------------------------------------------------------ the circles of the design

const IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const times = (a, b) => {
  const out = [];
  for (let r = 0; r < 3; r++) for (let c = 0; c < 4; c++) {
    out.push(a[4 * r] * b[c] + a[4 * r + 1] * b[4 + c] + a[4 * r + 2] * b[8 + c] + (c === 3 ? a[4 * r + 3] : 0));
  }
  return out;
};
const put = (m, [x, y, z]) => [0, 4, 8].map((r) => m[r] * x + m[r + 1] * y + m[r + 2] * z + m[r + 3]);
const turn = (m, [x, y, z]) => [0, 4, 8].map((r) => m[r] * x + m[r + 1] * y + m[r + 2] * z);

/** The circle through three points of a plane as {x, y, r}, or null when they are in line. */
export function circleOf([ax, ay], [bx, by], [cx, cy]) {
  const d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
  if (Math.abs(d) < 1e-12) return null;
  const [a, b, c] = [ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy];
  const x = (a * (by - cy) + b * (cy - ay) + c * (ay - by)) / d;
  const y = (a * (cx - bx) + b * (ax - cx) + c * (bx - ax)) / d;
  return { x, y, r: Math.hypot(ax - x, ay - y) };
}

/** The arcs in an outline, which the reader wrote as points: five or more in even steps and turns, all on
 *  one circle. The side of a gear tooth bends ever less, and is none. */
function arcs(points) {
  const n = points.length;
  if (n < 5) return [];
  const step = points.map((p, i) => {
    const q = points[(i + 1) % n];
    return [q[0] - p[0], q[1] - p[1], Math.hypot(q[0] - p[0], q[1] - p[1])];
  });
  const bend = step.map((s, i) => {
    const t = step[(i + 1) % n];
    return Math.atan2(s[0] * t[1] - s[1] * t[0], s[0] * t[0] + s[1] * t[1]);
  });
  const even = (i) => {
    const [s, t] = [step[i], step[(i + 1) % n]];
    const [b, c] = [bend[i], bend[(i + 1) % n]];
    return Math.abs(b) > 0.01 && Math.abs(b) < 0.6 && Math.abs(s[2] - t[2]) < 0.01 * s[2] && Math.abs(b - c) < 0.02 * Math.abs(b);
  };
  const out = [];
  const seen = new Set();
  for (let i = 0; i < n; i++) {
    if (seen.has(i) || !even(i) || (even((i + n - 1) % n) && i)) continue;
    let count = 0;
    while (count < n && even((i + count) % n)) seen.add((i + count++) % n);
    if (count < 2) continue;
    const last = Math.min(count + 2, n - 1);
    const run = Array.from({ length: last + 1 }, (_, k) => points[(i + k) % n]);
    const found = circleOf(run[0], run[last >> 1], run[last]);
    if (found && run.every(([x, y]) => Math.abs(Math.hypot(x - found.x, y - found.y) - found.r) < 2e-3)) out.push(found);
  }
  return out;
}

/** The circles in a 2D region, and the straight pieces of its outlines. */
function flatParts(region, out = { circles: [], lines: [] }, grown = 0) {
  if (!region) return out;
  const each = (child, by = grown) => flatParts(child, { circles: [], lines: [] }, by);
  const merge = (part, move = (p) => p) => {
    for (const c of part.circles) {
      const [x, y] = move([c.x, c.y]);
      out.circles.push({ x, y, r: c.r });
    }
    for (const l of part.lines) out.lines.push(l.map(move));
  };
  const place = (x, y, degrees) => {
    const a = (degrees * Math.PI) / 180;
    const [c, s] = [Math.cos(a), Math.sin(a)];
    return ([u, v]) => [x + u * c - v * s, y + u * s + v * c];
  };
  if (region.op === "circle") {
    const [x, y] = region.at ?? [0, 0];
    // Grown or shrunk by an offset. What does not fit the drawing is never used, so both ways are given.
    for (const r of grown ? [region.r + grown, region.r - grown] : [region.r]) if (r > 0) out.circles.push({ x, y, r });
  } else if (region.op === "polygon") {
    const points = region.points ?? [];
    for (const { x, y, r } of arcs(points)) {
      for (const by of grown ? [grown, -grown] : [0]) if (r + by > 0) out.circles.push({ x, y, r: r + by });
    }
    if (grown) for (const [x, y] of points) out.circles.push({ x, y, r: Math.abs(grown) });
    points.forEach((p, i) => out.lines.push([p, points[(i + 1) % points.length]]));
  } else if (region.op === "offset") merge(each(region.of, grown + region.by));
  else if (region.op === "place") merge(each(region.of), place(...(region.at ?? [0, 0]), region.turn ?? 0));
  else if (region.op === "repeat") {
    const part = each(region.of);
    for (const [x, y, degrees = 0] of region.places ?? []) merge(part, place(x, y, degrees));
  } else for (const child of region.of ?? []) merge(each(child));
  return out;
}

/** Every cylinder and ball that the shape tree of a part names: {at, axis, r} and {at, r}. */
export function roundsOf(tree) {
  const cylinders = [];
  const balls = [];
  const rod = (m, x, y, r) => {
    const axis = unit(turn(m, [0, 0, 1]));
    const at = put(m, [x, y, 0]);
    const foot = add(at, axis, -dot(at, axis)); // the same for every piece of one line
    const known = cylinders.some((c) => Math.abs(c.r - r) < 1e-6 && Math.abs(dot(c.axis, axis)) > 1 - 1e-9 && long(sub(c.at, foot)) < 1e-5);
    if (!known) cylinders.push({ at: foot, axis, r });
  };
  const walk = (node, m) => {
    if (!node || typeof node !== "object") return;
    const here = node.frame ? times(m, node.frame) : m;
    if (node.op === "extrude") {
      if ((node.scale ?? 1) === 1 && !node.twist) for (const { x, y, r } of flatParts(node.region).circles) rod(here, x, y, r);
    } else if (node.op === "revolve") {
      for (const [[x, y], [u, v]] of flatParts(node.region).lines) {
        if (Math.abs(x - u) < 1e-9 && Math.abs(y - v) > 1e-9 && Math.abs(x) > 1e-9) rod(here, 0, 0, Math.abs(x));
      }
    } else if (node.op === "sphere") balls.push({ at: put(here, [0, 0, 0]), r: node.r });
    else if (node.op === "place") walk(node.of, here);
    else if (node.op === "repeat") for (const f of node.frames ?? []) walk(node.of, times(m, f));
    else if (node.op === "mirror") {
      const n = unit(node.normal ?? [0, 0, 1]);
      const d = (2 * (node.offset ?? 0)) / long(node.normal ?? [0, 0, 1]);
      const back = [0, 1, 2].flatMap((r) => [...[0, 1, 2].map((c) => (r === c) - 2 * n[r] * n[c]), d * n[r]]);
      walk(node.of, times(m, back));
    } else for (const child of [node.of ?? []].flat()) walk(child, m);
  };
  walk(tree, IDENTITY);
  return { cylinders, balls };
}

const imported = (node) => Boolean(node) && (node.op === "mesh" || [node.of ?? []].flat().some(imported));

// ------------------------------------------------------------------ what is drawn

/** How far a point is from the axis of a cylinder, and how far along it. */
export function fromAxis(p, { at, axis }) {
  const v = sub(p, at);
  const along = dot(v, axis);
  return { off: Math.sqrt(Math.max(0, dot(v, v) - along * along)), along };
}

export class Features {
  /** `solid` is what solid.js made, `shape` the tree it was made from, if there is one. */
  constructor(solid, shape = null) {
    this.solid = solid;
    this.rounds = shape ? roundsOf(shape) : { cylinders: [], balls: [] };
    this.exact = Boolean(shape) && !imported(shape); // its flat faces and corners are the design's own
    this.found = new Map(); // triangle -> its face
  }

  corner(i) {
    const { positions } = this.solid;
    return [positions[3 * i], positions[3 * i + 1], positions[3 * i + 2]];
  }

  triangle(t) {
    const { index } = this.solid;
    return [this.corner(index[3 * t]), this.corner(index[3 * t + 1]), this.corner(index[3 * t + 2])];
  }

  /** Normals of the triangles, and which three each one touches. */
  get mesh() {
    if (this.known) return this.known;
    const { index, positions } = this.solid;
    const ids = new Map();
    const id = new Uint32Array(positions.length / 3);
    for (let i = 0; i < id.length; i++) {
      const key = `${Math.round(positions[3 * i] * 1e4)},${Math.round(positions[3 * i + 1] * 1e4)},${Math.round(positions[3 * i + 2] * 1e4)}`;
      if (!ids.has(key)) ids.set(key, ids.size);
      id[i] = ids.get(key);
    }
    const count = index.length / 3;
    const [normals, areas, beside] = [[], new Float64Array(count), new Int32Array(3 * count).fill(-1)];
    const open = new Map();
    for (let t = 0; t < count; t++) {
      const [a, b, c] = this.triangle(t);
      const n = cross(sub(b, a), sub(c, a));
      areas[t] = long(n) / 2;
      normals.push(unit(n));
      for (let k = 0; k < 3; k++) {
        const [p, q] = [id[index[3 * t + k]], id[index[3 * t + ((k + 1) % 3)]]];
        const key = p < q ? p * ids.size + q : q * ids.size + p;
        const other = open.get(key);
        if (other === undefined) open.set(key, 3 * t + k);
        else {
          beside[3 * t + k] = (other / 3) | 0;
          beside[other] = t;
          open.delete(key);
        }
      }
    }
    return (this.known = { normals, areas, beside, count });
  }

  /** The triangles joined to `t` for which `fits` holds, each asked about once. */
  #spread(t, fits) {
    const { beside } = this.mesh;
    const seen = new Set([t]);
    const queue = [t];
    for (let i = 0; i < queue.length; i++) {
      for (let k = 0; k < 3; k++) {
        const next = beside[3 * queue[i] + k];
        if (next < 0 || seen.has(next) || !fits(next)) continue;
        seen.add(next);
        queue.push(next);
      }
    }
    return queue;
  }

  /** How badly a triangle fits a cylinder, in mm, or Infinity when it is no part of it. */
  #off(t, round, near = NEAR) {
    const n = this.mesh.normals[t];
    if (Math.abs(dot(n, round.axis)) > 0.03) return Infinity;
    let sum = 0;
    const corners = this.triangle(t);
    for (const [i, p] of corners.entries()) {
      const off = Math.abs(fromAxis(p, round).off - round.r);
      if (off > near) return Infinity;
      if (fromAxis(add(p, sub(corners[(i + 1) % 3], p), 0.5), round).off < round.r * CHORD) return Infinity;
      sum += off;
    }
    const middle = this.triangle(t).reduce((m, p) => add(m, p, 1 / 3), [0, 0, 0]);
    const v = sub(middle, round.at);
    const out = unit(sub(v, round.axis.map((x) => x * dot(v, round.axis))));
    return Math.abs(dot(out, n)) > 0.95 ? sum : Infinity;
  }

  /** The face that triangle `t` is part of: {kind: "flat", normal, at}, {kind: "round", at, axis, r,
   *  from, to, hole, turn} with `from` and `to` along the axis and `turn` how much of the circle is
   *  there in rad, {kind: "ball", at, r}, or {kind: "curved"} for one that is none of these. All have
   *  `triangles` and `exact`. */
  faceAt(t) {
    if (this.found.has(t)) return this.found.get(t);
    const face = this.#ball(t) ?? this.#round(t) ?? this.#flat(t);
    for (const other of face.triangles) this.found.set(other, face);
    return face;
  }

  /** The round faces that the design states, each once, the longest first. */
  get stated() {
    if (this.turned) return this.turned;
    const faces = new Set();
    for (let t = 0; t < this.mesh.count; t++) {
      const face = this.faceAt(t);
      if (face.kind === "round" && face.exact) faces.add(face);
    }
    return (this.turned = [...faces].sort((a, b) => b.to - b.from - (a.to - a.from)));
  }

  /** The round face that ends in a circle of `edges`, or null for one cut into something flat. */
  behind({ at, axis, r, points }) {
    const [a, b] = points[0];
    const on = (p, q) => long(sub(p, q)) < 2e-3;
    for (let t = 0; t < this.mesh.count; t++) {
      const corners = this.triangle(t);
      if (!corners.some((p) => on(p, a)) || !corners.some((p) => on(p, b))) continue;
      const face = this.faceAt(t);
      if (face.kind === "round" && Math.abs(face.r - r) < NEAR && Math.abs(dot(face.axis, axis)) > 0.999 &&
        fromAxis(at, face).off < NEAR) return face;
    }
    return null;
  }

  #ball(t) {
    const on = (ball, other) => this.triangle(other).every((p) => Math.abs(long(sub(p, ball.at)) - ball.r) < NEAR);
    const ball = this.rounds.balls.find((b) => on(b, t));
    return ball ? { kind: "ball", ...ball, exact: true, triangles: this.#spread(t, (other) => on(ball, other)) } : null;
  }

  #round(t) {
    let best = null;
    for (const round of this.rounds.cylinders) {
      const off = this.#off(t, round);
      if (off < (best?.off ?? Infinity)) best = { round, off };
    }
    // A flat strip has its corners on many circles. Three places round it make sure of one.
    const own = best && this.#cylinder(t, best.round, NEAR, true);
    if (own?.places > 2) return own;
    if (!this.#bends(t)) return null;
    const fitted = this.#fit(t);
    const found = fitted && this.#cylinder(t, fitted, fitNear(fitted.r), false);
    if (found?.turn > 0.35) return found;
    const triangles = this.#spread(t, (other) => this.#bends(other));
    return { kind: "curved", exact: false, triangles };
  }

  /** Whether a triangle is a facet of something round: it is then shaded as part of a curve. */
  #bends(t) {
    const { index, normals } = this.solid;
    const n = this.mesh.normals[t];
    return [0, 1, 2].some((k) => {
      const i = 3 * index[3 * t + k];
      return n[0] * normals[i] + n[1] * normals[i + 1] + n[2] * normals[i + 2] < FLAT;
    });
  }

  #cylinder(t, round, near, exact) {
    const triangles = this.#spread(t, (other) => this.#off(other, round, near) < Infinity);
    let [from, to] = [Infinity, -Infinity];
    const side = unit(cross(round.axis, Math.abs(round.axis[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
    const up = cross(round.axis, side);
    const angles = new Set();
    for (const other of triangles) {
      for (const p of this.triangle(other)) {
        const { along } = fromAxis(p, round);
        [from, to] = [Math.min(from, along), Math.max(to, along)];
        const v = sub(p, round.at);
        angles.add(Math.round(Math.atan2(dot(v, up), dot(v, side)) * 1e3) / 1e3);
      }
    }
    const v = sub(this.triangle(t)[0], round.at);
    const hole = dot(sub(v, round.axis.map((x) => x * dot(v, round.axis))), this.mesh.normals[t]) < 0;
    return { kind: "round", ...round, from, to, hole, turn: covered([...angles]), places: angles.size, exact, triangles };
  }

  /** A cylinder through the facets beside a flat strip, where the design has none to offer. */
  #fit(t) {
    const { normals, beside } = this.mesh;
    const strip = this.#coplanar(t);
    const inside = new Set(strip);
    const seams = [];
    for (const s of strip) {
      for (let k = 0; k < 3; k++) {
        const next = beside[3 * s + k];
        if (next < 0 || inside.has(next)) continue;
        const bend = dot(normals[s], normals[next]);
        if (bend > SMOOTH && bend < FLAT) seams.push({ next, ends: [this.triangle(s)[k], this.triangle(s)[(k + 1) % 3]] });
      }
    }
    if (seams.length < 2) return null;
    const axis = unit(sub(seams[0].ends[1], seams[0].ends[0]));
    const side = unit(cross(axis, Math.abs(axis[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
    const up = cross(axis, side);
    const flat = (p) => [dot(p, side), dot(p, up)];
    const away = seams.find((s) => long(cross(sub(s.ends[0], seams[0].ends[0]), axis)) > 1e-4);
    if (!away) return null;
    const beyond = this.#coplanar(seams[0].next).flatMap((s) => this.triangle(s))
      .sort((p, q) => long(cross(sub(q, away.ends[0]), axis)) - long(cross(sub(p, away.ends[0]), axis)))[0];
    let circle = circleOf(flat(away.ends[0]), flat(seams[0].ends[0]), flat(beyond));
    if (!circle || circle.r > 1e4) return null;
    const as = ({ x, y, r }) => ({ at: add(side.map((v) => v * x), up, y), axis, r });
    const on = (c) => this.#spread(t, (other) => this.#off(other, as(c), fitNear(c.r)) < Infinity);
    const members = on(circle);
    const facets = new Set(members.map((s) => normals[s].map((x) => Math.round(x * 200)).join()));
    if (facets.size < 5 || !members.includes(t)) return null;
    // The middle of all its corners settles it.
    circle = bestCircle(members.flatMap((s) => this.triangle(s)).map(flat)) ?? circle;
    return as(circle);
  }

  #coplanar(t) {
    const { normals } = this.mesh;
    const n = normals[t];
    const level = dot(this.triangle(t)[0], n);
    return this.#spread(t, (s) => dot(normals[s], n) > FLAT && this.triangle(s).every((p) => Math.abs(dot(p, n) - level) < 2e-3));
  }

  #flat(t) {
    const triangles = this.#coplanar(t);
    // The largest triangle tells the direction best.
    const { normals, areas } = this.mesh;
    const best = triangles.reduce((a, b) => (areas[b] > areas[a] ? b : a));
    return { kind: "flat", normal: normals[best], at: this.triangle(best)[0], exact: this.exact, triangles };
  }

  /** Every flat face as {normal, level, area}, the largest first; coplanar ones apart are one. */
  get flats() {
    if (this.sides) return this.sides;
    const { normals, areas, count } = this.mesh;
    const by = new Map();
    for (let t = 0; t < count; t++) {
      if (areas[t] < 1e-9) continue;
      const n = normals[t];
      const level = dot(this.triangle(t)[0], n);
      const key = [...n.map((x) => Math.round(x * 2000)), Math.round(level * 200)].join();
      const face = by.get(key);
      if (!face) by.set(key, { normal: n, level, area: areas[t], best: t });
      else {
        face.area += areas[t];
        if (areas[t] > areas[face.best]) Object.assign(face, { best: t, normal: n, level });
      }
    }
    return (this.sides = [...by.values()].sort((a, b) => b.area - a.area));
  }

  // ---------------------------------------------------------------- edges and corners

  /** The edges: {kind: "line", a, b}, {kind: "circle", at, axis, r, turn, points} and {kind: "curve",
   *  points}, with `points` as pairs. Every one has `exact`. */
  get edges() {
    if (this.drawn) return this.drawn;
    const { edges } = this.solid;
    const count = edges.length / 6;
    const end = (i, k) => [edges[6 * i + 3 * k], edges[6 * i + 3 * k + 1], edges[6 * i + 3 * k + 2]];
    const key = (p) => p.map((x) => Math.round(x * 1e4)).join();
    const at = new Map();
    for (let i = 0; i < count; i++) for (const k of [0, 1]) {
      const id = key(end(i, k));
      if (at.has(id)) at.get(id).push(i);
      else at.set(id, [i]);
    }
    const used = new Uint8Array(count);
    const grow = (i, fits) => {
      const out = [i];
      used[i] = 1;
      for (let n = 0; n < out.length; n++) for (const k of [0, 1]) {
        for (const next of at.get(key(end(out[n], k)))) {
          if (used[next] || !fits(next)) continue;
          used[next] = 1;
          out.push(next);
        }
      }
      return out;
    };
    const pairs = (list) => list.map((i) => [end(i, 0), end(i, 1)]);
    const onCircle = (c, level, near) => (i) => {
      const [p, q] = [fromAxis(end(i, 0), c), fromAxis(end(i, 1), c)];
      if (Math.abs(p.off - c.r) > near || Math.abs(q.off - c.r) > near) return false;
      if (Math.abs(p.along - level) > 2e-3 || Math.abs(q.along - level) > 2e-3) return false;
      const middle = fromAxis(add(end(i, 0), sub(end(i, 1), end(i, 0)), 0.5), c);
      return middle.off > c.r * CHORD; // not a straight cut across it
    };
    const circle = (list, c, level, exact) => {
      const points = pairs(list);
      const side = unit(cross(c.axis, Math.abs(c.axis[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
      const up = cross(c.axis, side);
      const angles = points.flat().map((p) => Math.atan2(dot(sub(p, c.at), up), dot(sub(p, c.at), side)));
      return { kind: "circle", at: add(c.at, c.axis, level), axis: c.axis, r: c.r, turn: covered(angles), points, exact };
    };
    const out = [];
    for (let i = 0; i < count; i++) {
      if (used[i]) continue;
      const [a, b] = [end(i, 0), end(i, 1)];
      const known = this.rounds.cylinders.find((c) => onCircle(c, fromAxis(a, c).along, NEAR)(i));
      if (known) {
        const level = fromAxis(a, known).along;
        out.push(circle(grow(i, onCircle(known, level, NEAR)), known, level, true));
        continue;
      }
      const way = unit(sub(b, a));
      const straight = grow(i, (n) => [0, 1].every((k) => long(cross(sub(end(n, k), a), way)) < 1e-3));
      const ends = pairs(straight).flat().sort((p, q) => dot(p, way) - dot(q, way));
      out.push({ kind: "line", a: ends[0], b: ends.at(-1), points: pairs(straight), exact: this.exact });
    }
    return (this.drawn = this.#curves(out, key));
  }

  /** Short straight pieces that run on into each other are one curve, and perhaps a circle. */
  #curves(list, key) {
    const at = new Map();
    const lines = list.filter((e) => e.kind === "line");
    for (const e of lines) for (const p of [e.a, e.b]) {
      const id = key(p);
      if (at.has(id)) at.get(id).push(e);
      else at.set(id, [e]);
    }
    const way = (e) => unit(sub(e.b, e.a));
    const next = (e, p) => {
      const others = at.get(key(p)).filter((o) => o !== e);
      if (others.length !== 1) return null;
      const bend = Math.abs(dot(way(e), way(others[0])));
      const [s, t] = [long(sub(e.b, e.a)), long(sub(others[0].b, others[0].a))];
      return bend > SMOOTH && s < 3 * t && t < 3 * s ? others[0] : null;
    };
    const used = new Set();
    const out = list.filter((e) => e.kind !== "line");
    for (const e of lines) {
      if (used.has(e)) continue;
      used.add(e);
      const run = [e];
      for (let n = 0; n < run.length; n++) for (const p of [run[n].a, run[n].b]) {
        const more = next(run[n], p);
        if (more && !used.has(more)) {
          used.add(more);
          run.push(more);
        }
      }
      if (run.length < 4) {
        out.push(...run);
        continue;
      }
      const points = run.map(({ a, b }) => [a, b]);
      out.push(asCircle(points) ?? { kind: "curve", points, exact: false });
    }
    return out;
  }

  /** The corners where straight edges end. */
  get corners() {
    if (this.tips) return this.tips;
    const seen = new Map();
    for (const e of this.edges) {
      if (e.kind !== "line") continue;
      for (const p of [e.a, e.b]) seen.set(p.map((x) => Math.round(x * 1e3)).join(), p);
    }
    return (this.tips = [...seen.values()]);
  }
}

/** How much of the way round some angles cover, in rad: all of it but the widest gap. */
function covered(angles) {
  const sorted = [...angles].sort((a, b) => a - b);
  let gap = sorted[0] + 2 * Math.PI - sorted.at(-1);
  for (let i = 1; i < sorted.length; i++) gap = Math.max(gap, sorted[i] - sorted[i - 1]);
  return gap < 0.6 ? 2 * Math.PI : 2 * Math.PI - gap;
}

/** The circle that points of a plane lie on best, by least squares, as {x, y, r}. */
export function bestCircle(points) {
  const n = points.length;
  const [mx, my] = [0, 1].map((k) => points.reduce((sum, p) => sum + p[k], 0) / n);
  let [uu, vv, uv, uuu, vvv, uvv, vuu] = [0, 0, 0, 0, 0, 0, 0];
  for (const [x, y] of points) {
    const [u, v] = [x - mx, y - my];
    uu += u * u; vv += v * v; uv += u * v;
    uuu += u * u * u; vvv += v * v * v; uvv += u * v * v; vuu += v * u * u;
  }
  const d = uu * vv - uv * uv;
  if (Math.abs(d) < 1e-12) return null;
  const [p, q] = [(uuu + uvv) / 2, (vvv + vuu) / 2];
  const [a, b] = [(p * vv - q * uv) / d, (q * uu - p * uv) / d];
  return { x: a + mx, y: b + my, r: Math.sqrt(a * a + b * b + (uu + vv) / n) };
}

/** A run of short edges as a circle, when they lie on one. */
function asCircle(points) {
  const all = points.flat();
  const [a] = all;
  const far = all.reduce((m, p) => (long(sub(p, a)) > long(sub(m, a)) ? p : m), a);
  const off = (p) => long(cross(sub(p, a), sub(far, a)));
  const wide = all.reduce((m, p) => (off(p) > off(m) ? p : m), a);
  const axis = unit(cross(sub(far, a), sub(wide, a)));
  if (!(long(axis) > 0.5) || off(wide) < 1e-6) return null;
  const level = dot(a, axis);
  const side = unit(sub(far, a));
  const up = cross(axis, side);
  const found = bestCircle(all.map((p) => [dot(p, side), dot(p, up)]));
  if (!found) return null;
  const at = add(add(side.map((x) => x * found.x), up, found.y), axis, level);
  const near = fitNear(found.r);
  const fits = all.every((p) => Math.abs(dot(p, axis) - level) < near && Math.abs(long(sub(p, at)) - found.r) < near);
  if (!fits) return null;
  const turn = covered(all.map((p) => Math.atan2(dot(sub(p, at), up), dot(sub(p, at), side))));
  return turn > 0.35 ? { kind: "circle", at, axis, r: found.r, turn, points, exact: false } : null;
}
