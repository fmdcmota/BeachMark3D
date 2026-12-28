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
