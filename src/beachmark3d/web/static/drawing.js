// The geometry of a drawing, from the drawn solids: which edges are seen from a direction, where a
// balloon can point at a part, where the balloons go, and the circles that give diameters.
// A picture of depths, painted triangle by triangle, says what is in front. No page needed.

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a) => a.map((x) => x / (Math.hypot(...a) || 1));
const cell = (p, fine) => p.map((x) => Math.round(x * fine)).join(" ");

/** The directions of the views: right and up on the paper, and towards the eye. */
export const VIEWS = {
  front: view([0, -1, 0]), top: view([0, 0, 1], [0, 1, 0]), right: view([1, 0, 0]), left: view([-1, 0, 0]),
  iso: view([1, -1, 1]),
};

function view(to, upwards = [0, 0, 1]) {
  const eye = unit(to);
  const right = unit(cross(upwards, eye));
  return { right, up: cross(eye, right), eye };
}

/** Points moved by a 4 by 4 matrix, column by column as three.js keeps them, or by a shift. */
export function placed(points, m, shift = [0, 0, 0]) {
  const out = new Float64Array(points.length);
  for (let i = 0; i < points.length; i += 3) {
    const [x, y, z] = [points[i], points[i + 1], points[i + 2]];
    for (let k = 0; k < 3; k++) out[i + k] = m[k] * x + m[4 + k] * y + m[8 + k] * z + m[12 + k] + shift[k];
  }
  return out;
}

/** The box round the parts as seen from a view: [low, high] along right, up and towards the eye. */
export function extent(parts, { right, up, eye }) {
  const low = [Infinity, Infinity, Infinity];
  const high = [-Infinity, -Infinity, -Infinity];
  for (const { positions: p } of parts) {
    for (let i = 0; i < p.length; i += 3) {
      [right, up, eye].forEach((axis, k) => {
        const v = axis[0] * p[i] + axis[1] * p[i + 1] + axis[2] * p[i + 2];
        low[k] = Math.min(low[k], v);
        high[k] = Math.max(high[k], v);
      });
    }
  }
  return { low, high, width: high[0] - low[0], height: high[1] - low[1] };
}

/** Which part is in front at each pixel. `shown` is one array [x, y, depth, …] for each part,
 *  x and y in pixels and depth growing away from the eye, `index` its triangles. */
export function paint(shown, width, height) {
  const depth = new Float64Array(width * height).fill(Infinity);
  const part = new Int32Array(width * height).fill(-1);
  shown.forEach(({ points: p, index }, id) => {
    for (let t = 0; t < index.length; t += 3) {
      const [a, b, c] = [3 * index[t], 3 * index[t + 1], 3 * index[t + 2]];
      const area = (p[b] - p[a]) * (p[c + 1] - p[a + 1]) - (p[c] - p[a]) * (p[b + 1] - p[a + 1]);
      if (!area) continue;
      const x0 = Math.max(0, Math.floor(Math.min(p[a], p[b], p[c])));
      const x1 = Math.min(width - 1, Math.ceil(Math.max(p[a], p[b], p[c])));
      const y0 = Math.max(0, Math.floor(Math.min(p[a + 1], p[b + 1], p[c + 1])));
      const y1 = Math.min(height - 1, Math.ceil(Math.max(p[a + 1], p[b + 1], p[c + 1])));
      for (let y = y0; y <= y1; y++) {
        for (let x = x0; x <= x1; x++) {
          const u = ((p[b] - x - 0.5) * (p[c + 1] - y - 0.5) - (p[c] - x - 0.5) * (p[b + 1] - y - 0.5)) / area;
          const v = ((p[c] - x - 0.5) * (p[a + 1] - y - 0.5) - (p[a] - x - 0.5) * (p[c + 1] - y - 0.5)) / area;
          if (u < -1e-9 || v < -1e-9 || u + v > 1 + 1e-9) continue;
          const d = u * p[a + 2] + v * p[b + 2] + (1 - u - v) * p[c + 2];
          if (d < depth[y * width + x]) {
            depth[y * width + x] = d;
            part[y * width + x] = id;
          }
        }
      }
    }
  });
  return { depth, part, width, height };
}

/** Whether a point is seen: nothing next to where it falls is nearer than it, on all sides. */
export function seen({ depth, width, height }, x, y, d, slack) {
  let farthest = -Infinity;
  for (let j = Math.floor(y - 0.5); j <= Math.floor(y - 0.5) + 1; j++) {
    for (let i = Math.floor(x - 0.5); i <= Math.floor(x - 0.5) + 1; i++) {
      if (i < 0 || j < 0 || i >= width || j >= height) return true;
      farthest = Math.max(farthest, depth[j * width + i]);
    }
  }
  return d <= farthest + slack;
}

/** The edges between a face turned to the eye and one turned away: the outline of a round side. */
export function silhouette({ positions: p, index }, eye) {
  const ids = new Map();
  const id = Int32Array.from({ length: p.length / 3 }, (_, i) => {
    const key = cell([p[3 * i], p[3 * i + 1], p[3 * i + 2]], 1e4);
    if (!ids.has(key)) ids.set(key, i);
    return ids.get(key);
  });
  const edges = new Map();
  const at = (i) => [p[3 * i], p[3 * i + 1], p[3 * i + 2]];
  for (let t = 0; t < index.length; t += 3) {
    const [a, b, c] = [id[index[t]], id[index[t + 1]], id[index[t + 2]]];
    const front = dot(unit(cross(sub(at(b), at(a)), sub(at(c), at(a)))), eye) > 1e-6;
    for (const [i, j] of [[a, b], [b, c], [c, a]]) {
      const key = i < j ? `${i} ${j}` : `${j} ${i}`;
      const found = edges.get(key);
      if (found) found.other = front;
      else edges.set(key, { i, j, front });
    }
  }
  const out = [];
  for (const { i, j, front, other } of edges.values()) {
    if (other !== undefined && other !== front) out.push(...at(i), ...at(j));
  }
  return out;
}

/** A view of parts, {positions, index, edges} already placed, with `scale` pixels to the mm:
 *  the lines that are seen, as [x1, y1, x2, y2] in mm from the view's top left, and its picture. */
export function project(parts, way, scale) {
  const box = extent(parts, way);
  const margin = 2;
  const width = Math.ceil(box.width * scale) + 2 * margin;
  const height = Math.ceil(box.height * scale) + 2 * margin;
  const onto = (v) => [
    (dot(v, way.right) - box.low[0]) * scale + margin,
    (box.high[1] - dot(v, way.up)) * scale + margin,
    box.high[2] - dot(v, way.eye),
  ];
  const shown = parts.map(({ positions: p, index }) => {
    const points = new Float64Array(p.length);
    for (let i = 0; i < p.length; i += 3) points.set(onto([p[i], p[i + 1], p[i + 2]]), i);
    return { points, index };
  });
  const picture = paint(shown, width, height);
  const slack = 1.5 / scale;
  const lines = [];
  const had = new Set();
  const mm = (x) => Math.round(((x - margin) / scale) * 1000) / 1000;
  const take = (a, b) => {
    const line = [mm(a[0]), mm(a[1]), mm(b[0]), mm(b[1])];
    if (Math.hypot(line[2] - line[0], line[3] - line[1]) * scale < 0.3) return;
    const ends = [`${line[0].toFixed(2)},${line[1].toFixed(2)}`, `${line[2].toFixed(2)},${line[3].toFixed(2)}`];
    const key = ends.sort().join(" ");
    if (!had.has(key)) lines.push(line);
    had.add(key);
  };
  for (const part of parts) {
    for (const edges of [part.edges, silhouette(part, way.eye)]) {
      for (let i = 0; i < edges.length; i += 6) {
        const a = onto([edges[i], edges[i + 1], edges[i + 2]]);
        const b = onto([edges[i + 3], edges[i + 4], edges[i + 5]]);
        const steps = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 1.5));
        const point = (t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
        let from = null;
        for (let n = 0; n < steps; n++) {
          if (seen(picture, ...point((n + 0.5) / steps), slack)) from ??= n;
          else if (from !== null) {
            take(point(from / steps), point(n / steps));
            from = null;
          }
        }
        if (from !== null) take(point(from / steps), b);
      }
    }
  }
  return { lines, picture, width: box.width, height: box.height, box, onto: (v) => {
    const [x, y, d] = onto(v);
    return [mm(x), mm(y), x, y, d];
  } };
}

/** For each group of parts (ids into the picture), the pixel that lies deepest inside what is seen
 *  of them, as [x, y], or null where nothing of them is seen. A balloon points there. */
export function anchors({ part, width, height }, groups) {
  const group = new Int32Array(width * height).fill(-1);
  const of = new Map(groups.flatMap((ids, g) => ids.map((id) => [id, g])));
  for (let i = 0; i < part.length; i++) group[i] = of.get(part[i]) ?? -1;
  // Steps to the nearest pixel of something else, in two passes over the picture.
  const deep = new Int32Array(width * height);
  const pass = (from, to, step) => {
    const back = -step;
    for (let i = from; i !== to; i += step) {
      const g = group[i];
      if (g < 0) continue;
      const x = i % width;
      const y = (i / width) | 0;
      const inX = x + back >= 0 && x + back < width;
      const inY = y + back >= 0 && y + back < height;
      const up = i + back * width;
      let near = inX && group[i + back] === g ? deep[i + back] : 0;
      near = Math.min(near, inY && group[up] === g ? deep[up] : 0);
      near = Math.min(near, inY && inX && group[up + back] === g ? deep[up + back] : 0);
      near = Math.min(near, inY && x - back >= 0 && x - back < width && group[up - back] === g ? deep[up - back] : 0);
      deep[i] = step > 0 ? near + 1 : Math.min(deep[i], near + 1);
    }
  };
  pass(0, part.length, 1);
  pass(part.length - 1, -1, -1);
  const best = groups.map(() => null);
  for (let i = 0; i < part.length; i++) {
    const g = group[i];
    if (g >= 0 && (!best[g] || deep[i] > best[g][2])) best[g] = [i % width, (i / width) | 0, deep[i]];
  }
  return best.map((b) => b && [b[0] + 0.5, b[1] + 0.5]);
}

/** A place for the balloon of each point, on a rectangle `gap` outside `box` {x, y, w, h}, so that
 *  no two leaders cross. Each leader is made short; two that cross could both be made shorter by
 *  changing places, so when no change shortens them, none cross. */
export function balloonPlaces(points, box, r, gap = 3 * r) {
  const [x0, y0, x1, y1] = [box.x - gap, box.y - gap, box.x + box.w + gap, box.y + box.h + gap];
  const slots = [];
  const along = (ax, ay, bx, by) => {
    const long = Math.hypot(bx - ax, by - ay);
    const count = Math.max(1, Math.floor(long / (2.6 * r)));
    for (let i = 0; i < count; i++) slots.push([ax + ((bx - ax) * i) / count, ay + ((by - ay) * i) / count]);
  };
  along(x0, y0, x1, y0);
  along(x1, y0, x1, y1);
  along(x1, y1, x0, y1);
  along(x0, y1, x0, y0);
  if (points.length > slots.length) return balloonPlaces(points, box, r, gap + 3 * r);
  const long = (p, s) => Math.hypot(p[0] - slots[s][0], p[1] - slots[s][1]);
  const free = new Set(slots.keys());
  const at = points.map((p) => {
    let best = null;
    for (const s of free) if (best === null || long(p, s) < long(p, best)) best = s;
    free.delete(best);
    return best;
  });
  for (let more = true; more;) {
    more = false;
    points.forEach((p, i) => {
      for (const s of free) {
        if (long(p, s) < long(p, at[i]) - 1e-9) {
          free.add(at[i]);
          free.delete(s);
          at[i] = s;
          more = true;
        }
      }
      points.forEach((q, j) => {
        if (long(p, at[j]) + long(q, at[i]) < long(p, at[i]) + long(q, at[j]) - 1e-9) {
          [at[i], at[j]] = [at[j], at[i]];
          more = true;
        }
      });
    });
  }
  return at.map((s) => slots[s]);
}

/** The circles among a part's sharp edges: {centre, normal, d}. A circle is a closed run of edges
 *  whose corners all lie the same way from their middle, in one plane. */
export function circles(edges) {
  const corners = new Map();
  const corner = (i) => {
    const p = [edges[i], edges[i + 1], edges[i + 2]];
    const key = cell(p, 1e3);
    if (!corners.has(key)) corners.set(key, { p, next: [] });
    return corners.get(key);
  };
  for (let i = 0; i < edges.length; i += 6) {
    const [a, b] = [corner(i), corner(i + 3)];
    a.next.push(b);
    b.next.push(a);
  }
  const had = new Set();
  const out = [];
  for (const start of corners.values()) {
    if (had.has(start)) continue;
    const run = [start];
    had.add(start);
    let simple = start.next.length === 2;
    for (let i = 0; i < run.length; i++) {
      for (const next of run[i].next) {
        simple &&= next.next.length === 2;
        if (!had.has(next)) run.push((had.add(next), next));
      }
    }
    if (!simple || run.length < 8) continue;
    const centre = [0, 1, 2].map((k) => run.reduce((sum, c) => sum + c.p[k], 0) / run.length);
    const radii = run.map((c) => Math.hypot(...sub(c.p, centre)));
    const r = radii.reduce((a, b) => a + b) / radii.length;
    if (radii.some((x) => Math.abs(x - r) > 0.002 * r + 0.002)) continue;
    const normal = unit(cross(sub(run[0].p, centre), sub(run[0].next[0].p, centre)));
    if (run.some((c) => Math.abs(dot(sub(c.p, centre), normal)) > 0.01)) continue;
    out.push({ centre, normal, d: 2 * r });
  }
  return out;
}

/** The pin and hole diameters at each joint: the circles of the two parts that share its axis.
 *  Where the setup settles the joint's size, those near it; else the smallest of each part.
 *  `parts` are placed, `joints` {name, child, parent, pos, axis, d}. */
export function jointCircles(parts, joints) {
  const found = new Map(parts.map((part) => [part.name, circles(part.edges)]));
  return joints.flatMap((joint) => [joint.parent, joint.child].flatMap((name) => {
    const coaxial = (found.get(name) ?? []).filter((c) => Math.abs(dot(c.normal, joint.axis)) > 0.999
      && Math.hypot(...cross(sub(c.centre, joint.pos), joint.axis)) < 0.05);
    const near = joint.d ? coaxial.filter((c) => Math.abs(c.d - joint.d) <= Math.max(1, 0.25 * joint.d))
      : [...coaxial].sort((a, b) => a.d - b.d).slice(0, 1);
    const once = new Map(near.map((c) => [c.d.toFixed(2), c]));
    return [...once.values()].map((c) => ({ ...c, joint: joint.name, part: name }));
  }));
}

export { dot, sub, cross, unit };
