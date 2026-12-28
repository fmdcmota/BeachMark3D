// How near the surfaces of two triangle meshes come. The solid kernel takes milliseconds to
// say that two parts are clear of each other, and it is asked thousands of times per pair.

const LEAF = 4; // triangles
const TOUCH = 1e-3; // mm: faces this near count as meeting, and the kernel decides
// Parts that rest on each other would meet at every look, so one of the two is taken this
// much smaller. An overlap too shallow to report may then pass, and no deeper one.
const SHRINK = 0.02; // mm
const PIECES = 12; // along the longest side of a part: longer triangles are cut, as their boxes
// would overlap everything

/** The mesh with its surface moved in a little. */
export function shrunk({ verts, tris }) {
  // Each direction of a face at a corner counts once, however large or finely cut the face is,
  // so that every face there moves in.
  const ways = Array.from({ length: verts.length / 3 }, () => new Map());
  for (let t = 0; t < tris.length; t += 3) {
    const [a, b, c] = [0, 1, 2].map((k) => 3 * tris[t + k]);
    const u = [0, 1, 2].map((i) => verts[b + i] - verts[a + i]);
    const v = [0, 1, 2].map((i) => verts[c + i] - verts[a + i]);
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const long = Math.hypot(...n);
    if (!(long > 1e-9)) continue;
    const unit = n.map((x) => x / long);
    for (let k = 0; k < 3; k++) ways[tris[t + k]].set(unit.map((x) => Math.round(100 * x)).join(), unit);
  }
  const moved = Float64Array.from(verts);
  ways.forEach((found, i) => {
    const sum = [0, 1, 2].map((k) => [...found.values()].reduce((total, n) => total + n[k], 0));
    const long = Math.hypot(...sum) || 1;
    for (let k = 0; k < 3; k++) moved[3 * i + k] -= (SHRINK * sum[k]) / long;
  });
  return { tris, verts: moved };
}

/** Each triangle as nine numbers, halved until no side is longer than `most`. */
function cut({ verts, tris }, most) {
  const done = [];
  const todo = [];
  for (let t = 0; t < tris.length; t += 3) {
    todo.push([0, 1, 2].flatMap((k) => [0, 1, 2].map((i) => verts[3 * tris[t + k] + i])));
    while (todo.length) {
      const triangle = todo.pop();
      const sides = [0, 3, 6].map((i) =>
        Math.hypot(...[0, 1, 2].map((k) => triangle[((i + 3) % 9) + k] - triangle[i + k])));
      const long = sides.indexOf(Math.max(...sides));
      if (sides[long] <= most) {
        done.push(triangle);
        continue;
      }
      const [a, b, c] = [0, 1, 2].map((k) => triangle.slice(3 * ((long + k) % 3), 3 * ((long + k) % 3) + 3));
      const middle = a.map((v, k) => (v + b[k]) / 2);
      todo.push([...a, ...middle, ...c], [...middle, ...b, ...c]);
    }
  }
  return done;
}

/** A tree of boxes over the triangles of a mesh, {verts, tris}. */
export function tree(mesh) {
  const span = [0, 1, 2].map((k) => {
    let [low, high] = [Infinity, -Infinity];
    for (let i = k; i < mesh.verts.length; i += 3) {
      low = Math.min(low, mesh.verts[i]);
      high = Math.max(high, mesh.verts[i]);
    }
    return high - low;
  });
  const node = (triangles) => {
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    for (const triangle of triangles) {
      for (let i = 0; i < 9; i++) {
        if (triangle[i] < min[i % 3]) min[i % 3] = triangle[i];
        if (triangle[i] > max[i % 3]) max[i % 3] = triangle[i];
      }
    }
    const made = { mid: min.map((v, k) => (v + max[k]) / 2), half: min.map((v, k) => (max[k] - v) / 2) };
    made.size = Math.max(...made.half);
    if (triangles.length <= LEAF) return Object.assign(made, { triangles });
    const long = made.half.indexOf(Math.max(...made.half));
    const middle = (t) => t[long] + t[long + 3] + t[long + 6];
    triangles.sort((a, b) => middle(a) - middle(b));
    const half = triangles.length >> 1;
    made.parts = [node(triangles.slice(0, half)), node(triangles.slice(half))];
    return made;
  };
  return node(cut(mesh, Math.max(...span) / PIECES).map((t) => boxed(Float64Array.from({ length: 15 }, (_, i) => t[i]))));
}

const edges = new Float64Array(18); // three sides of one triangle, then three of the other
let queries = 0;

/** The gap between two triangles along (x, y, z), or -Infinity where that is no direction. */
function along(a, b, x, y, z) {
  const long = Math.sqrt(x * x + y * y + z * z);
  if (long < 1e-9) return -Infinity;
  const p = a[0] * x + a[1] * y + a[2] * z;
  const q = a[3] * x + a[4] * y + a[5] * z;
  const r = a[6] * x + a[7] * y + a[8] * z;
  const s = b[0] * x + b[1] * y + b[2] * z;
  const t = b[3] * x + b[4] * y + b[5] * z;
  const w = b[6] * x + b[7] * y + b[8] * z;
  const over = (s < t ? (s < w ? s : w) : t < w ? t : w) - (p > q ? (p > r ? p : r) : q > r ? q : r);
  const under = (p < q ? (p < r ? p : r) : q < r ? q : r) - (s > t ? (s > w ? s : w) : t > w ? t : w);
  return (over > under ? over : under) / long;
}

/** The gap along the direction at right angles to sides `i` and `j`. */
const between = (a, b, i, j) =>
  along(a, b, edges[i + 1] * edges[j + 2] - edges[i + 2] * edges[j + 1],
    edges[i + 2] * edges[j] - edges[i] * edges[j + 2], edges[i] * edges[j + 1] - edges[i + 1] * edges[j]);

/** A triangle of nine numbers with its box after them: low x, y, z and high x, y, z. */
function boxed(triangle) {
  for (let k = 0; k < 3; k++) {
    triangle[9 + k] = Math.min(triangle[k], triangle[k + 3], triangle[k + 6]);
    triangle[12 + k] = Math.max(triangle[k], triangle[k + 3], triangle[k + 6]);
  }
  return triangle;
}

/** At least how far apart two boxed triangles are: the gap along an axis that parts them, the
 *  first that shows `enough`, or else the widest. Zero or less where they meet. */
function gapOf(a, b, enough) {
  // Their boxes settle most pairs: the axes of the world.
  let widest = -Infinity;
  for (let k = 9; k < 12; k++) {
    const over = b[k] - a[k + 3];
    const under = a[k] - b[k + 3];
    const gap = over > under ? over : under;
    if (gap >= enough) return gap;
    if (gap > widest) widest = gap;
  }
  for (let i = 0; i < 9; i++) {
    const next = i < 6 ? i + 3 : i - 6;
    edges[i] = a[next] - a[i];
    edges[9 + i] = b[next] - b[i];
  }
  // The two faces, then every side against every side.
  for (let n = 0; n < 11 && widest < enough; n++) {
    const gap = n === 0 ? between(a, b, 0, 3) : n === 1 ? between(a, b, 9, 12)
      : between(a, b, 3 * Math.floor((n - 2) / 3), 9 + 3 * ((n - 2) % 3));
    if (gap > widest) widest = gap;
  }
  return widest;
}

/**
 * The gap in mm between the surfaces of two trees, `b` turned by the matrix `rows` and then
 * shifted by `pos`. It is never more than the true gap and never more than `most`, and it is
 * 0 where the surfaces meet.
 */
export function gapBetween(a, b, { pos, rows }, most) {
  let best = most;
  const [r0, r1, r2] = rows;
  const move = (p, i, out) => {
    const x = p[i];
    const y = p[i + 1];
    const z = p[i + 2];
    out[i] = r0[0] * x + r0[1] * y + r0[2] * z + pos[0];
    out[i + 1] = r1[0] * x + r1[1] * y + r1[2] * z + pos[1];
    out[i + 2] = r2[0] * x + r2[1] * y + r2[2] * z + pos[2];
  };
  queries += 1;
  // Where a triangle of b is, worked out once in each call.
  const place = (triangle) => {
    if (triangle.query !== queries) {
      triangle.query = queries;
      triangle.moved ??= new Float64Array(15);
      for (let i = 0; i < 9; i += 3) move(triangle, i, triangle.moved);
      boxed(triangle.moved);
    }
    return triangle.moved;
  };
  const mid = [0, 0, 0];
  const visit = (one, other) => {
    if (best <= 0) return;
    move(other.mid, 0, mid);
    let apart = 0;
    for (let k = 0; k < 3; k++) {
      const row = rows[k];
      const half = Math.abs(row[0]) * other.half[0] + Math.abs(row[1]) * other.half[1] + Math.abs(row[2]) * other.half[2];
      const d = Math.abs(mid[k] - one.mid[k]) - half - one.half[k];
      if (d > 0) apart += d * d;
    }
    if (apart >= best * best) return;
    if (one.parts && (!other.parts || one.size >= other.size)) {
      visit(one.parts[0], other);
      visit(one.parts[1], other);
    } else if (other.parts) {
      visit(one, other.parts[0]);
      visit(one, other.parts[1]);
    } else {
      for (const t of one.triangles) {
        for (const s of other.triangles) {
          const gap = gapOf(t, place(s), best);
          if (gap < best) best = gap <= TOUCH ? 0 : gap;
          if (best <= 0) return;
        }
      }
    }
  };
  visit(a, b);
  return best;
}

// ---------------------------------------------------------------- the distance itself
// gapBetween gives at least so much. These give the true distance between the facets, after
// C. Ericson, Real-Time Collision Detection, 2005, 5.1.5 (point and triangle) and 5.1.9 (segments).

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const along3 = (a, d, t) => [a[0] + d[0] * t, a[1] + d[1] * t, a[2] + d[2] * t];
const unit = (x) => Math.min(1, Math.max(0, x));
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

const SAME = 0.005; // mm: two distances this close are not told apart

/** The nearest points of the segments p1 q1 and p2 q2. */
function segments(p1, q1, p2, q2) {
  const [d1, d2, r] = [sub(q1, p1), sub(q2, p2), sub(p1, p2)];
  const [a, e, f] = [dot(d1, d1), dot(d2, d2), dot(d2, r)];
  let [s, t] = [0, 0];
  if (a <= 1e-12) t = e > 1e-12 ? unit(f / e) : 0;
  else {
    const c = dot(d1, r);
    if (e <= 1e-12) s = unit(-c / a);
    else {
      const b = dot(d1, d2);
      const denom = a * e - b * b;
      s = denom > 1e-12 * a * e ? unit((b * f - c * e) / denom) : 0;
      t = (b * s + f) / e;
      if (t < 0) [t, s] = [0, unit(-c / a)];
      else if (t > 1) [t, s] = [1, unit((b - c) / a)];
    }
  }
  return [along3(p1, d1, s), along3(p2, d2, t)];
}

/** The point of triangle a b c nearest to p. */
function onTriangle(p, a, b, c) {
  const [ab, ac, ap] = [sub(b, a), sub(c, a), sub(p, a)];
  const [d1, d2] = [dot(ab, ap), dot(ac, ap)];
  if (d1 <= 0 && d2 <= 0) return a;
  const bp = sub(p, b);
  const [d3, d4] = [dot(ab, bp), dot(ac, bp)];
  if (d3 >= 0 && d4 <= d3) return b;
  const vc = d1 * d4 - d3 * d2;
  if (vc <= 0 && d1 >= 0 && d3 <= 0) return along3(a, ab, d1 / (d1 - d3));
  const cp = sub(p, c);
  const [d5, d6] = [dot(ab, cp), dot(ac, cp)];
  if (d6 >= 0 && d5 <= d6) return c;
  const vb = d5 * d2 - d1 * d6;
  if (vb <= 0 && d2 >= 0 && d6 <= 0) return along3(a, ac, d2 / (d2 - d6));
  const va = d3 * d6 - d5 * d4;
  if (va <= 0 && d4 >= d3 && d5 >= d6) return along3(b, sub(c, b), (d4 - d3) / (d4 - d3 + (d5 - d6)));
  const sum = va + vb + vc;
  return along3(along3(a, ab, vb / sum), ac, vc / sum);
}

/** Where segment p q goes through triangle a b c, or null. */
function pierces(p, q, a, b, c) {
  const n = cross(sub(b, a), sub(c, a));
  const [from, to] = [dot(n, sub(p, a)), dot(n, sub(q, a))];
  if (from * to > 0 || from === to) return null;
  const x = along3(p, sub(q, p), from / (from - to));
  const inside = [[a, b], [b, c], [c, a]].every(([u, v]) => dot(n, cross(sub(v, u), sub(x, u))) >= 0);
  return inside ? x : null;
}

/** {gap, from, to} between two triangles of three points each. */
export function triangles(s, t) {
  let found = { gap: Infinity };
  const take = (from, to) => {
    const gap = Math.hypot(...sub(from, to));
    if (gap < found.gap) found = { gap, from, to };
  };
  for (let i = 0; i < 3; i++) {
    for (let k = 0; k < 3; k++) take(...segments(s[i], s[(i + 1) % 3], t[k], t[(k + 1) % 3]));
    take(s[i], onTriangle(s[i], ...t));
    take(onTriangle(t[i], ...s), t[i]);
    const x = pierces(s[i], s[(i + 1) % 3], ...t) ?? pierces(t[i], t[(i + 1) % 3], ...s);
    if (x) return { gap: 0, from: x, to: x };
  }
  return found;
}

/**
 * The nearest points of two trees, `b` placed as for gapBetween: {gap, from, to} in the axes of
 * `a`, or {gap: most} when nothing is nearer than `most`. The answer is within SAME of the true
 * one. `last` is an answer for a pose close by: its two triangles are tried first.
 */
export function nearest(a, b, { pos, rows }, most, last) {
  let found = { gap: most };
  const [r0, r1, r2] = rows;
  const at = (x, y, z) => [r0[0] * x + r0[1] * y + r0[2] * z + pos[0],
    r1[0] * x + r1[1] * y + r1[2] * z + pos[1], r2[0] * x + r2[1] * y + r2[2] * z + pos[2]];
  const corners = (p) => [[p[0], p[1], p[2]], [p[3], p[4], p[5]], [p[6], p[7], p[8]]];
  /** How far apart the boxes of two nodes are, at the least. */
  const boxes = (one, other) => {
    const mid = at(...other.mid);
    // Seen along the axes of `a`, and then along those of `b`: the larger of the two says more.
    let turned = 0;
    for (let k = 0; k < 3; k++) {
      let d = 0;
      let half = 0;
      for (let j = 0; j < 3; j++) {
        d += rows[j][k] * (mid[j] - one.mid[j]);
        half += Math.abs(rows[j][k]) * one.half[j];
      }
      d = Math.abs(d) - half - other.half[k];
      if (d > 0) turned += d * d;
    }
    let apart = 0;
    for (let k = 0; k < 3; k++) {
      const row = rows[k];
      const half = Math.abs(row[0]) * other.half[0] + Math.abs(row[1]) * other.half[1] + Math.abs(row[2]) * other.half[2];
      const d = Math.abs(mid[k] - one.mid[k]) - half - one.half[k];
      if (d > 0) apart += d * d;
    }
    return Math.sqrt(Math.max(apart, turned));
  };
  const moved = (s) => corners(s).map((p) => at(...p));
  const compare = (t, s, placedS) => {
    const near = triangles(corners(t), placedS);
    if (near.gap < found.gap) found = Object.assign(near, { t, s });
  };
  if (last?.t) compare(last.t, last.s, moved(last.s));
  const visit = (one, other) => {
    if (one.parts && (!other.parts || one.size >= other.size)) {
      // The nearer half first, so that the other can often be passed over.
      for (const [d, part] of one.parts.map((p) => [boxes(p, other), p]).sort((x, y) => x[0] - y[0])) {
        if (d < found.gap - SAME) visit(part, other);
      }
    } else if (other.parts) {
      for (const [d, part] of other.parts.map((p) => [boxes(one, p), p]).sort((x, y) => x[0] - y[0])) {
        if (d < found.gap - SAME) visit(one, part);
      }
    } else {
      for (const s of other.triangles) {
        const placed = moved(s);
        const box = boxed(Float64Array.from({ length: 15 }, (_, i) => placed[Math.floor(i / 3) % 3][i % 3]));
        for (const t of one.triangles) {
          if (found.gap <= 0) return;
          if (gapOf(t, box, found.gap - SAME) >= found.gap - SAME) continue; // the cheap test first
          compare(t, s, placed);
        }
      }
    }
  };
  if (boxes(a, b) < found.gap - SAME) visit(a, b);
  return found;
}
