// node --test tests/web/solid.test.mjs
import assert from "node:assert/strict";
import { before, test } from "node:test";

import {
  build,
  fromMesh,
  overlaps,
  ready,
  section,
  split,
} from "../../src/beachmark3d/web/static/solid.js";

before(() => ready());

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const at = (x, y, z) => [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z];
const rect = (x0, y0, x1, y1) => ({
  op: "polygon",
  points: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
});
const circle = (r, c = [0, 0]) => ({ op: "circle", r, at: c });
const extrude = (region, height, frame = I, more = {}) => ({
  op: "extrude", region, height, frame, ...more,
});
const box = (x, y, z, frame = I) => extrude(rect(0, 0, x, y), z, frame);

function close(actual, expected, tolerance = 1e-4, what = "") {
  const scale = Math.max(Math.abs(expected), 1);
  assert.ok(
    Math.abs(actual - expected) <= tolerance * scale,
    `${what} got ${actual}, expected ${expected}`,
  );
}
const closeAll = (actual, expected, tolerance) =>
  expected.forEach((v, i) => close(actual[i], v, tolerance, `item ${i}`));

// Area of a regular n-gon inside a circle of radius r.
const ngon = (r, n) => (n / 2) * r * r * Math.sin((2 * Math.PI) / n);

function checkNormals(solid) {
  const { positions: p, normals: n, index } = solid;
  for (let i = 0; i < n.length; i += 3) close(Math.hypot(n[i], n[i + 1], n[i + 2]), 1, 1e-5);
  // Every vertex normal leans the same way as the faces wound around it.
  for (let t = 0; t < index.length; t += 3) {
    const [a, b, c] = [0, 1, 2].map((k) => index[t + k]);
    const u = [0, 1, 2].map((k) => p[3 * b + k] - p[3 * a + k]);
    const v = [0, 1, 2].map((k) => p[3 * c + k] - p[3 * a + k]);
    const f = [
      u[1] * v[2] - u[2] * v[1],
      u[2] * v[0] - u[0] * v[2],
      u[0] * v[1] - u[1] * v[0],
    ];
    if (Math.hypot(...f) < 1e-6) continue;
    for (const i of [a, b, c]) {
      assert.ok(f[0] * n[3 * i] + f[1] * n[3 * i + 1] + f[2] * n[3 * i + 2] > 0);
    }
  }
}

test("box: volume, centre, inertia, twelve edges, crisp normals", () => {
  const s = build(box(10, 20, 30));
  close(s.volume, 6000);
  closeAll(s.com, [5, 10, 15]);
  // V (b^2 + c^2) / 12 for each axis.
  closeAll(s.inertia, [650000, 0, 0, 0, 500000, 0, 0, 0, 250000]);
  assert.deepEqual(s.bounds, { min: [0, 0, 0], max: [10, 20, 30] });
  assert.equal(s.triangles, 12);
  assert.equal(s.edges.length, 12 * 6);
  assert.equal(s.positions.length, 24 * 3);
  assert.equal(s.watertight, true);
  checkNormals(s);
  for (const v of s.normals) assert.ok(Math.abs(v) < 1e-6 || Math.abs(Math.abs(v) - 1) < 1e-6);
});

test("cylinder: polygon volume and two circles, no straight lines", () => {
  const s = build(extrude(circle(10), 5));
  // Chord error 0.01 on r = 10 asks for 70.2 segments, rounded to a multiple of 4.
  const n = 72;
  close(s.volume, ngon(10, n) * 5, 1e-6);
  close(s.volume, Math.PI * 500, 2e-3);
  closeAll(s.com, [0, 0, 2.5]);
  close(s.inertia[8], (s.volume * 100) / 2, 3e-3); // V r^2 / 2
  assert.equal(s.edges.length, 2 * n * 6);
  for (let i = 0; i < s.edges.length; i += 6) close(s.edges[i + 2], s.edges[i + 5]);
  checkNormals(s);
  const fine = build(extrude(circle(10), 5), { quality: 0.5 });
  assert.ok(fine.triangles < s.triangles);
});

test("tube by 2D cut, 3D cut and a tool that misses", () => {
  const ring = { op: "cut", of: [circle(10), circle(6)] };
  const a = build(extrude(ring, 4));
  close(a.volume, Math.PI * (100 - 36) * 4, 3e-3);
  const b = build({
    op: "cut",
    of: [extrude(circle(10), 4), extrude(circle(6), 6, at(0, 0, -1)), box(1, 1, 1, at(50, 0, 0))],
  });
  close(b.volume, a.volume, 1e-4);
  assert.equal(b.edges.length, a.edges.length);
  checkNormals(b);
});

test("half revolve of a rectangle touching the axis", () => {
  const s = build({ op: "revolve", region: rect(0, 0, 10, 4), angle: 180, frame: I });
  close(s.volume, (Math.PI * 100 * 4) / 2, 2e-3);
  // Centroid of a half disc is 4r / 3 pi from the straight side, on +y.
  closeAll(s.com, [0, 40 / (3 * Math.PI), 2], 2e-3);
  checkNormals(s);
});

test("frustum from a scaled square, and a point from scale 0", () => {
  const square = rect(-5, -5, 5, 5);
  const s = build(extrude(square, 12, I, { scale: 0.5 }));
  // h/3 (A1 + sqrt(A1 A2) + A2) with A1 = 100, A2 = 25.
  close(s.volume, 700);
  // h (A1 + 2 sqrt(A1 A2) + 3 A2) / (4 (A1 + sqrt(A1 A2) + A2))
  close(s.com[2], (12 * 275) / 700);
  const pyramid = build(extrude(square, 12, I, { scale: 0 }));
  close(pyramid.volume, 400);
  close(pyramid.com[2], 3);
  assert.equal(pyramid.edges.length, 8 * 6);
});

test("twisting keeps the volume", () => {
  const s = build(extrude(rect(-2, -2, 2, 2), 10, I, { twist: 45 }));
  close(s.volume, 160, 5e-3);
});

// Square sections of side 2 whose centres run round a helix of radius 10.
function helix(loop, turns, steps, rise, closed = false) {
  const sections = [];
  for (let i = 0; i < steps + (closed ? 0 : 1); i++) {
    const a = (2 * Math.PI * turns * i) / steps;
    const [c, s] = [Math.cos(a), Math.sin(a)];
    // Local x is radial, local y is up, so the sections stand in the plane through the axis.
    sections.push({ loops: loop, frame: [c, 0, s, 10 * c, s, 0, -c, 10 * s, 0, 1, 0, rise * a] });
  }
  return { op: "loft", sections, ...(closed && { closed: true }) };
}
const square = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
const hole = [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]];

test("helical loft by Pappus, whichever way the loops are wound", () => {
  // Each straight step is a prism; area x centroid path, with the chord polygon for the path.
  const steps = 144;
  const path = 2 * 144 * 10 * Math.sin((2 * Math.PI) / steps);
  for (const loop of [square, [...square].reverse()]) {
    const s = build(helix([loop], 2, 2 * steps, 1));
    close(s.volume, 4 * path, 2e-3);
    closeAll(s.com, [0, 0, 2 * Math.PI], 1e-3);
    checkNormals(s);
  }
  for (const [outer, inner] of [[square, hole], [[...square].reverse(), [...hole].reverse()]]) {
    close(build(helix([outer, inner], 1, steps, 1)).volume, 3 * (path / 2), 2e-3);
  }
});

test("closed loft makes a ring with no caps", () => {
  const s = build(helix([square], 1, 96, 0, true));
  close(s.volume, 4 * 2 * Math.PI * 10, 2e-3);
  assert.equal(s.triangles, 96 * 8);
  assert.equal(s.edges.length, 4 * 96 * 6);
});

test("loft to a point", () => {
  const tip = [[0, 0], [0, 0], [0, 0], [0, 0]];
  const sections = [{ loops: [square], frame: I }, { loops: [tip], frame: at(0, 0, 6) }];
  close(build({ op: "loft", sections }).volume, 8); // 4 x 6 / 3
});

test("sphere", () => {
  const s = build({ op: "sphere", r: 5, frame: at(1, 2, 3) });
  close(s.volume, (4 / 3) * Math.PI * 125, 6e-3);
  closeAll(s.com, [1, 2, 3]);
  close(s.inertia[0], (2 / 5) * s.volume * 25, 6e-3);
  assert.equal(s.edges.length, 0);
  checkNormals(s);
});

test("mirrored L keeps a positive volume", () => {
  const points = [[0, 0], [20, 0], [20, 5], [5, 5], [5, 15], [0, 15]];
  const ell = extrude({ op: "polygon", points }, 2);
  // Two rectangles: 20x5 at (10, 2.5) and 5x10 at (2.5, 10).
  const centre = [(100 * 10 + 50 * 2.5) / 150, (100 * 2.5 + 50 * 10) / 150];
  const one = build(ell);
  const other = build({ op: "mirror", of: ell, normal: [2, 0, 0], offset: -4 });
  close(one.volume, 300);
  close(other.volume, 300);
  closeAll(one.com, [...centre, 1]);
  closeAll(other.com, [-4 - centre[0], centre[1], 1]); // plane x = -2
  close(other.inertia[1], -one.inertia[1]);
  checkNormals(other);
  const both = build({ op: "union", of: [ell, { op: "mirror", of: ell, normal: [1, 0, 0] }] });
  close(both.volume, 600);
});

test("repeat of four pegs, place and 2D repeat", () => {
  const peg = box(2, 2, 6, at(-1, -1, 0));
  const frames = [at(10, 0, 0), at(-10, 0, 0), at(0, 10, 0), at(0, -10, 0)];
  const s = build({ op: "repeat", of: peg, frames });
  close(s.volume, 96);
  closeAll(s.com, [0, 0, 3]);
  // About z: 4 pegs x (V (4 + 4) / 12 + V 100), V = 24.
  close(s.inertia[8], 4 * (16 + 2400));
  assert.equal(s.edges.length, 48 * 6);
  close(build({ op: "place", of: peg, frame: at(5, 0, 0) }).com[0], 5);
  const places = [[0, 0, 0], [10, 0, 90]];
  const flat = { op: "repeat", of: rect(1, 0, 3, 1), places };
  const flatSolid = build(extrude(flat, 1));
  close(flatSolid.volume, 4);
  closeAll(flatSolid.com, [(2 + 9.5) / 2, (0.5 + 2) / 2, 0.5]);
});

test("2D offset, place and intersect", () => {
  const grown = build(extrude({ op: "offset", of: rect(0, 0, 10, 10), by: 1 }, 1));
  close(grown.volume, 100 + 40 + Math.PI, 1e-3);
  const turned = { op: "place", of: rect(0, 0, 4, 2), at: [1, 1], turn: 90 };
  closeAll(build(extrude(turned, 1)).com, [0, 3, 0.5]);
  const both = { op: "intersect", of: [rect(0, 0, 4, 4), rect(2, 2, 6, 6)] };
  close(build(extrude(both, 1)).volume, 4);
  close(build({ op: "intersect", of: [box(4, 4, 4), box(4, 4, 4, at(3, 0, 0))] }).volume, 16);
});

test("split halves add up and flag only the cut faces", () => {
  const tube = extrude({ op: "cut", of: [circle(10), circle(6)] }, 8);
  const whole = build(tube);
  const halves = split(tube, { normal: [0, 0, 2], offset: 6 }); // the plane z = 3
  close(halves[0].volume + halves[1].volume, whole.volume, 1e-6);
  close(halves[0].volume, (whole.volume * 5) / 8, 1e-6);
  for (const half of halves) {
    assert.equal(half.cut.length, half.positions.length / 3);
    assert.ok(half.cut.includes(1) && half.cut.includes(0));
    half.cut.forEach((flag, i) => {
      if (!flag) return;
      close(half.positions[3 * i + 2], 3);
      close(Math.abs(half.normals[3 * i + 2]), 1);
    });
    checkNormals(half);
  }
  // A cut almost along a face stays sharp.
  const slant = split(box(10, 10, 10), { normal: [0.1, 0, 1], offset: 5 });
  close(slant[0].volume + slant[1].volume, 1000, 1e-6);
  const missed = split(box(1, 1, 1), { normal: [1, 0, 0], offset: 5 });
  assert.equal(missed[0].triangles, 0);
  close(missed[1].volume, 1);
});

test("section gives the loops of the cut", () => {
  const tube = extrude({ op: "cut", of: [circle(10), circle(6)] }, 8);
  const { loops } = section(tube, { normal: [0, 0, 1], offset: 2 });
  assert.equal(loops.length, 2);
  for (const loop of loops) for (const p of loop) close(p[2], 2);
  const side = section(box(2, 3, 4), { normal: [1, 0, 0], offset: 1 }).loops;
  assert.equal(side.length, 1);
  for (const p of side[0]) close(p[0], 1);
});

// A 2 mm cube as a triangle soup, the way an STL holds it.
function cube() {
  const solid = build(box(2, 2, 2));
  return Array.from(solid.index).flatMap((i) => Array.from(solid.positions.slice(3 * i, 3 * i + 3)));
}

test("fromMesh: closed, inside out and with a face missing", () => {
  const s = fromMesh(Float32Array.from(cube()));
  assert.equal(s.watertight, true);
  close(s.volume, 8);
  closeAll(s.com, [1, 1, 1]);
  close(s.inertia[0], (8 * 8) / 12);
  assert.equal(s.edges.length, 12 * 6);
  assert.equal(s.positions.length, 24 * 3);
  const inverted = Array.from({ length: 36 }, (_, i) => i - (i % 3) + [0, 2, 1][i % 3]);
  close(fromMesh(cube(), inverted).volume, 8);
  const soup = cube();
  const points = Array.from({ length: 36 }, (_, i) => soup.slice(3 * i, 3 * i + 3));
  const triangles = Array.from({ length: 12 }, (_, t) => [0, 1, 2].map((k) => points[3 * t + k]));
  const open = triangles.filter((t) => !t.every((p) => p[2] === 2)).flat(2);
  const lidless = fromMesh(open);
  assert.equal(lidless.watertight, false);
  // Five of the six pyramids from the middle of the box.
  close(lidless.volume, (8 * 5) / 6);
  assert.equal(lidless.edges.length, 12 * 6);
});

test("mesh nodes, alone and inside a boolean", () => {
  const vertices = [[0, 0, 0], [6, 0, 0], [0, 6, 0], [0, 0, 6]];
  const triangles = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]];
  const mesh = { op: "mesh", vertices, triangles };
  close(build(mesh).volume, 36);
  close(build({ op: "union", of: [mesh, box(1, 1, 1, at(10, 0, 0))] }).volume, 37);
  const open = { op: "mesh", vertices, triangles: triangles.slice(1), id: "scan" };
  assert.equal(build(open).watertight, false);
  assert.throws(() => build({ op: "union", of: [open] }), /"scan".*watertight/);
});

test("a packed mesh, as an imported part has it", () => {
  const packed = (Kind, numbers) => Buffer.from(Kind.from(numbers).buffer).toString("base64");
  const node = {
    op: "mesh",
    v: packed(Float32Array, [0, 0, 0, 6, 0, 0, 0, 6, 0, 0, 0, 6]),
    t: packed(Uint32Array, [0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3]),
  };
  close(build(node).volume, 36);
  close(build({ op: "union", of: [node, box(1, 1, 1, at(10, 0, 0))] }).volume, 37);
  assert.throws(() => build({ ...node, t: "" }), /needs/);
});

test("bad trees name the place", () => {
  const bad = (tree, node, words) =>
    assert.throws(
      () => build(tree),
      (e) => e.node === node && words.test(e.message),
    );
  bad({ op: "twirl" }, "twirl", /not a known/);
  bad({ ...box(1, 1, 0), id: "boss" }, "boss", /height/);
  bad({ op: "union", of: [box(1, 1, 1), { op: "sphere", r: -1, frame: I }] }, "sphere", /above 0/);
  bad(extrude({ op: "blob" }, 1), "extrude", /2D region/);
  bad(extrude(rect(0, 0, 1, 1), 1, [1, 0, 0]), "extrude", /12 numbers/);
  bad(extrude({ op: "polygon", points: [[0, 0]] }, 1), "extrude", /3 points/);
  bad({ op: "cut", of: [box(1, 1, 1), box(3, 3, 3, at(-1, -1, -1))] }, "cut", /nothing is left/);
  const sections = [{ loops: [square], frame: I }, { loops: [square.slice(1)], frame: I }];
  bad({ op: "loft", sections }, "loft", /same loops/);
  assert.throws(() => fromMesh([0, 0, 0], [0, 1, 2]), /does not exist/);
  close(build(box(1, 1, 1)).volume, 1);
});

test("a part with twenty operations builds quickly", (t) => {
  const holes = Array.from({ length: 16 }, (_, i) =>
    extrude(circle(2), 12, at(8 + 12 * (i % 4), 8 + 12 * (i >> 2), -1)),
  );
  const boss = extrude(circle(6), 8, at(26, 26, 10));
  const plate = box(52, 52, 10);
  const tree = { op: "cut", of: [{ op: "union", of: [plate, boss] }, ...holes] };
  const times = Array.from({ length: 7 }, () => {
    const start = performance.now();
    build(tree);
    return performance.now() - start;
  }).sort((a, b) => a - b);
  const s = build(tree);
  t.diagnostic(`median ${times[3].toFixed(1)} ms, ${s.triangles} triangles`);
  checkNormals(s);
  assert.ok(times[3] < 1000); // a loose bound: this only catches something badly wrong
});

test("parts that run into each other are found, at their worst moment", () => {
  const cube = (size) => box(size, size, size);
  const still = { pos: [0, 0, 0], quat: [0, 0, 0, 1] };
  const quarter = { pos: [5, 0, 0], quat: [0, 0, Math.SQRT1_2, Math.SQRT1_2] };
  const parts = [
    { name: "a", tree: cube(10), poses: [still, still] },
    // Clear of a at first; then turned by 90 deg about z, so that it covers x from 1 to 5.
    { name: "b", tree: cube(4), poses: [{ ...still, pos: [20, 0, 0] }, quarter] },
    { name: "c", tree: cube(3), poses: [{ ...still, pos: [0, 0, -3] }, { ...still, pos: [0, 0, -3] }] },
  ];
  const found = overlaps(parts);
  assert.equal(found.length, 1); // c only touches a
  assert.deepEqual([found[0].a, found[0].b], ["a", "b"]);
  close(found[0].volume, 64);
  assert.deepEqual(overlaps(parts, { skip: (a, b) => a === "a" && b === "b" }), []);
});

// A rectangle from -x to x and -y to y with corners of radius r, 18 pieces to each corner.
function rounded(x, y, r) {
  const points = [[x - r, -y + r], [x - r, y - r], [-x + r, y - r], [-x + r, -y + r]].flatMap(
    ([cx, cy], corner) =>
      Array.from({ length: 19 }, (_, i) => {
        const a = ((corner - 1 + i / 18) * Math.PI) / 2;
        return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
      }),
  );
  return { op: "polygon", points };
}

// Each triangle with its unit face normal, its corners and their vertex normals.
function facets({ positions: p, normals: n, index }) {
  const out = [];
  for (let t = 0; t < index.length; t += 3) {
    const ids = [0, 1, 2].map((k) => index[t + k]);
    const at = ids.map((i) => [0, 1, 2].map((j) => p[3 * i + j]));
    const u = at[1].map((v, j) => v - at[0][j]);
    const v = at[2].map((x, j) => x - at[0][j]);
    const f = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const length = Math.hypot(...f);
    if (length < 1e-6) continue;
    out.push({
      ids,
      at,
      face: f.map((x) => x / length),
      shaded: ids.map((i) => [0, 1, 2].map((j) => n[3 * i + j])),
    });
  }
  return out;
}

const degrees = (a, b) =>
  (Math.acos(Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))) * 180) / Math.PI;

// Every triangle in the plane where coordinate `axis` is `value` is shaded flat.
function flatAt(solid, axis, value) {
  const there = facets(solid).filter((t) => t.at.every((q) => Math.abs(q[axis] - value) < 1e-3));
  assert.ok(there.length > 0, `no face at ${axis} = ${value}`);
  for (const t of there) {
    for (const m of t.shaded) assert.ok(degrees(m, t.face) < 0.5, `${degrees(m, t.face)} degrees`);
  }
}

test("flat faces stay flat up to the rounded corners, which stay smooth", () => {
  const walls = { op: "cut", of: [rounded(100, 58, 5), rounded(97, 55, 3)] };
  const s = build(extrude(walls, 36));
  for (const [axis, values] of [[0, [-100, -97, 97, 100]], [1, [-58, -55, 55, 58]], [2, [0, 36]]]) {
    for (const value of values) flatAt(s, axis, value);
  }
  // Round the outer corner at (95, 53): each vertex has one normal, pointing out from its axis.
  const corner = facets(s).filter(
    (t) =>
      Math.abs(t.face[2]) < 0.5 &&
      t.at.every((q) => q[0] > 94.999 && q[1] > 52.999 && Math.hypot(q[0] - 95, q[1] - 53) > 4.9),
  );
  assert.equal(corner.length, 36);
  const seen = new Map();
  for (const t of corner) {
    t.at.forEach((q, k) => {
      const out = [(q[0] - 95) / 5, (q[1] - 53) / 5, 0];
      assert.ok(degrees(t.shaded[k], out) < 2.6, `${degrees(t.shaded[k], out)} degrees`);
      const key = q.join();
      assert.equal(seen.get(key) ?? t.ids[k], t.ids[k], "a vertex of the arc is split");
      seen.set(key, t.ids[k]);
    });
  }
  assert.equal(seen.size, 38);
});

test("two faces that meet at a shallow angle are each flat", () => {
  const bent = { op: "polygon", points: [[0, 0], [40, 0], [80, 14], [80, 30], [0, 30]] };
  const s = build(extrude(bent, 10));
  flatAt(s, 1, 0);
  flatAt(s, 1, 30);
  const slope = facets(s).filter((t) => t.face[1] < -0.5 && t.face[0] > 0.1);
  assert.equal(slope.length, 2);
  for (const t of slope) for (const m of t.shaded) assert.ok(degrees(m, t.face) < 0.5);
});

test("a flat on a round shaft is flat, and the round side does not lean on to it", () => {
  const trimmed = { op: "cut", of: [circle(10), rect(9, -10, 12, 10)] };
  const s = build(extrude(trimmed, 20));
  flatAt(s, 0, 9);
  for (const t of facets(s)) {
    if (Math.abs(t.face[2]) > 0.5 || t.face[0] > 0.999) continue;
    t.at.forEach((q, k) => {
      const out = [q[0] / 10, q[1] / 10, 0];
      assert.ok(degrees(t.shaded[k], out) < 5, `${degrees(t.shaded[k], out)} degrees`);
    });
  }
});

