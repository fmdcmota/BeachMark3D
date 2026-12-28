// Shape trees to meshes ready to draw, using the manifold-3d kernel.
// Lengths in mm. No DOM and no three.js, so that this can run in a worker.
import Module from "./vendor/manifold.js";

const CHORD = 0.01; // mm a circle's facets may sit inside the true circle at quality 1
const SHARP = Math.cos((30 * Math.PI) / 180);
const TANGENT = Math.cos((16 * Math.PI) / 180); // most that the first facet of a curve turns
const SAME_PLANE = Math.cos((0.1 * Math.PI) / 180);
// A plane of width w meeting another at an angle a stands off the curve through both by
// about w * a / 8. Facets of a curve stand off by about CHORD, faces of a part by far more.
const STAND_OFF = 0.5; // mm, above which a plane is a face whatever it meets
const BESIDE_STAND_OFF = 0.03; // mm, enough for a face three times as wide as its neighbour
let kernel = null;
let loading = null;

/** Load the kernel once. */
export function ready() {
  loading ??= Module().then((module) => {
    module.setup();
    kernel = module;
  });
  return loading;
}

/** The solid a shape tree describes. */
export function build(tree, { quality = 1 } = {}) {
  // An imported mesh on its own needs no kernel, and may be drawn even with holes in it.
  if (tree?.op === "mesh") return meshNode(tree);
  return withKernel(tree, quality, (body) => toSolid(readMesh(body)));
}

/**
 * The body cut by the plane n.p = offset: [the part on the side n points to, the other part].
 * Each has `cut`, 1 on the vertices of the new faces.
 */
export function split(tree, plane, { quality = 1 } = {}) {
  const { normal, offset } = unitPlane(plane);
  return withKernel(tree, quality, (body, keep) => {
    const halves = body.splitByPlane(normal, offset);
    halves.forEach(keep);
    return halves.map((half, i) => {
      const mesh = readMesh(half);
      const outward = i === 0 ? normal.map((v) => -v) : normal;
      return toSolid(mesh, cutFaces(mesh, outward, normal, offset));
    });
  });
}

/** Outlines where the plane n.p = offset passes through the body, as loops of 3D points. */
export function section(tree, plane, { quality = 1 } = {}) {
  const { normal, offset } = unitPlane(plane);
  const w = normal;
  const seed = Math.abs(w[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0];
  const u = unit(cross(seed, w));
  const v = cross(w, u);
  return withKernel(tree, quality, (body, keep) => {
    const turned = keep(body.transform([u[0], v[0], w[0], 0, u[1], v[1], w[1], 0,
      u[2], v[2], w[2], 0, 0, 0, 0, 1]));
    const loops = keep(turned.slice(offset)).toPolygons();
    const lift = ([x, y]) => [0, 1, 2].map((k) => x * u[k] + y * v[k] + offset * w[k]);
    return { loops: loops.map((loop) => loop.map(lift)) };
  });
}

/** A solid from a triangle soup or indexed mesh, such as an uploaded STL. */
export function fromMesh(positions, index) {
  const mesh = weld(positions, index);
  if (!mesh.tris.length) throw new Error("The mesh has no triangles.");
  return toSolid(mesh);
}

/**
 * How much each pair of parts runs into each other, in mm3: [{a, b, volume}].
 * `parts` is [{name, tree, poses}], where every part has the same number of poses, each
 * {pos, quat}, and the worst of them counts. `skip(a, b)` leaves a pair out.
 */
export function overlaps(parts, { quality = 0.4, skip = () => false } = {}) {
  if (!kernel) throw new Error("The geometry kernel is not loaded: await ready() first.");
  const made = [];
  const keep = (object) => (made.push(object), object);
  const found = [];
  try {
    const bodies = [];
    for (const { name, tree, poses } of parts) {
      let body;
      try {
        body = solidNode(tree, { keep, quality, byNode: new Map(), byText: new Map() });
      } catch {
        continue; // it is not drawn either, and the model tree says why
      }
      bodies.push({ name, placed: poses.map((pose) => keep(body.transform(poseMat4(pose)))) });
    }
    for (const [i, one] of bodies.entries()) {
      for (const other of bodies.slice(i + 1)) {
        if (skip(one.name, other.name)) continue;
        let volume = 0;
        one.placed.forEach((body, k) => {
          const [p, q] = [body.boundingBox(), other.placed[k].boundingBox()];
          if ([0, 1, 2].some((n) => p.max[n] <= q.min[n] || q.max[n] <= p.min[n])) return;
          volume = Math.max(volume, keep(body.intersect(other.placed[k])).volume());
        });
        if (volume > 0) found.push({ a: one.name, b: other.name, volume });
      }
    }
  } finally {
    for (const object of made) object.delete();
  }
  return found.sort((p, q) => q.volume - p.volume);
}

/** A drawn solid as the kernel's own, for the caller to delete. */
export function kernelSolid({ positions, index }) {
  return fromKernelMesh({ op: "mesh" }, weld(positions, index));
}

/** The kernel's column-major matrix of a pose. */
export function poseMat4({ pos, quat: [x, y, z, w] }) {
  return [
    1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0,
    2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0,
    2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0,
    ...pos, 1,
  ];
}

// ---- tree evaluation -------------------------------------------------------

function withKernel(tree, quality, use) {
  if (!kernel) throw new Error("The geometry kernel is not loaded: await ready() first.");
  const made = [];
  const keep = (object) => (made.push(object), object);
  const context = { keep, quality, byNode: new Map(), byText: new Map() };
  try {
    const body = solidNode(tree, context);
    if (body.isEmpty()) fail(tree, "nothing is left of the part; check its sizes and cuts.");
    return use(body, keep);
  } finally {
    for (const object of made) object.delete();
  }
}

function fail(node, why) {
  const name = node?.id ?? node?.op ?? "shape";
  const line = node?.line === undefined ? "" : ` (line ${node.line})`;
  const error = new Error(`Cannot build "${name}"${line}: ${why}`);
  error.node = name;
  throw error;
}

function solidNode(node, context) {
  if (!node || typeof node !== "object") fail(node, "a shape is missing here.");
  let result = context.byNode.get(node);
  if (result) return result;
  if (!Object.hasOwn(SOLIDS, node.op)) fail(node, `"${node.op}" is not a known 3D operation.`);
  try {
    result = context.keep(SOLIDS[node.op](node, context));
  } catch (error) {
    if (error.node !== undefined) throw error;
    fail(node, error.message || "the geometry kernel refused it.");
  }
  context.byNode.set(node, result);
  return result;
}

// Mirrored and repeated copies often arrive as equal but separate objects.
function instance(node, context) {
  const key = JSON.stringify(node, (name, v) => (name === "id" || name === "line" ? undefined : v));
  if (!context.byText.has(key)) context.byText.set(key, solidNode(node, context));
  return context.byText.get(key);
}

function children(node, context, evaluate) {
  if (!Array.isArray(node.of) || !node.of.length) fail(node, '"of" needs a list of shapes.');
  return node.of.map((child) => evaluate(child, context));
}

const SOLIDS = {
  extrude(node, context) {
    const height = positive(node, "height");
    const scale = node.scale ?? 1;
    const twist = node.twist ?? 0;
    if (!(scale >= 0 && Number.isFinite(scale))) fail(node, '"scale" must be 0 or more.');
    if (!Number.isFinite(twist)) fail(node, '"twist" must be a number of degrees.');
    const region = regionNode(node.region, context, node);
    const steps = Math.ceil(Math.abs(twist) / 4);
    // Twisted faces are not flat: short outline edges keep their two triangles close to true.
    const outline = twist ? subdivide(region.toPolygons()) : region;
    const body = context.keep(
      kernel.Manifold.extrude(outline, height, steps, twist, [scale, scale]),
    );
    return body.transform(mat4(node, node.frame));
  },
  revolve(node, context) {
    const angle = positive(node, "angle");
    if (angle > 360) fail(node, '"angle" must be above 0 and at most 360 degrees.');
    const region = regionNode(node.region, context, node);
    const reach = Math.max(region.bounds().max[0], 0);
    const body = context.keep(
      kernel.Manifold.revolve(region, segments(reach, context), angle),
    );
    return body.transform(mat4(node, node.frame));
  },
  sphere(node, context) {
    const r = positive(node, "r");
    // The kernel's sphere has uneven facets, so it takes the count of a circle twice its size.
    const body = context.keep(kernel.Manifold.sphere(r, segments(2 * r, context)));
    return body.transform(mat4(node, node.frame));
  },
  loft: (node) => fromKernelMesh(node, loftMesh(node)),
  mesh(node) {
    const { verts, tris } = soup(node);
    return fromKernelMesh(node, weld(verts, tris));
  },
  union: (node, context) => kernel.Manifold.union(children(node, context, solidNode)),
  intersect: (node, context) => kernel.Manifold.intersection(children(node, context, solidNode)),
  cut(node, context) {
    const [base, ...tools] = children(node, context, solidNode);
    if (!tools.length) return base.translate(0, 0, 0);
    return base.subtract(context.keep(kernel.Manifold.union(tools)));
  },
  repeat(node, context) {
    if (!node.frames?.length) fail(node, '"frames" needs at least one frame.');
    const one = instance(node.of, context);
    const copies = node.frames.map((f) => context.keep(one.transform(mat4(node, f))));
    return kernel.Manifold.union(copies);
  },
  place: (node, context) => instance(node.of, context).transform(mat4(node, node.frame)),
  mirror(node, context) {
    const n = node.normal;
    const length = Array.isArray(n) ? Math.hypot(...n) : 0;
    if (!(length > 0 && n.length === 3)) fail(node, '"normal" must be a direction [x, y, z].');
    const [a, b, c] = n.map((v) => v / length);
    const d = (2 * (node.offset ?? 0)) / length;
    const frame = [
      1 - 2 * a * a, -2 * a * b, -2 * a * c, d * a,
      -2 * a * b, 1 - 2 * b * b, -2 * b * c, d * b,
      -2 * a * c, -2 * b * c, 1 - 2 * c * c, d * c,
    ];
    return instance(node.of, context).transform(mat4(node, frame));
  },
};

function regionNode(region, context, owner) {
  if (!region || !Object.hasOwn(REGIONS, region.op)) {
    fail(owner, `"${region?.op}" is not a known 2D region.`);
  }
  return context.keep(REGIONS[region.op](region, context, owner));
}

function regions(region, context, owner) {
  if (!region.of?.length) fail(owner, `the 2D ${region.op} needs a list of regions in "of".`);
  return region.of.map((child) => regionNode(child, context, owner));
}

const REGIONS = {
  circle(region, context, owner) {
    const r = region.r;
    if (!(r > 0 && Number.isFinite(r))) fail(owner, "a circle needs a radius above 0.");
    const at = points(owner, [region.at ?? [0, 0]], 1)[0];
    const circle = context.keep(kernel.CrossSection.circle(r, segments(r, context)));
    return circle.translate(at);
  },
  polygon: (region, context, owner) =>
    kernel.CrossSection.evenOdd([points(owner, region.points, 3)]),
  union: (region, context, owner) => kernel.CrossSection.union(regions(region, context, owner)),
  intersect: (region, context, owner) =>
    kernel.CrossSection.intersection(regions(region, context, owner)),
  cut(region, context, owner) {
    const [base, ...tools] = regions(region, context, owner);
    if (!tools.length) return base.translate([0, 0]);
    return base.subtract(context.keep(kernel.CrossSection.union(tools)));
  },
  offset(region, context, owner) {
    if (!Number.isFinite(region.by)) fail(owner, 'a 2D offset needs a distance in "by".');
    const of = regionNode(region.of, context, owner);
    return of.offset(region.by, "Round", 2, segments(Math.abs(region.by), context));
  },
  place(region, context, owner) {
    const of = regionNode(region.of, context, owner);
    const turned = context.keep(of.rotate(region.turn ?? 0));
    return turned.translate(points(owner, [region.at ?? [0, 0]], 1)[0]);
  },
  repeat(region, context, owner) {
    if (!region.places?.length) fail(owner, 'a 2D repeat needs a list of "places".');
    const of = regionNode(region.of, context, owner);
    const copies = region.places.map(([x, y, turn = 0]) => {
      const turned = context.keep(of.rotate(turn));
      return context.keep(turned.translate([x, y]));
    });
    return kernel.CrossSection.union(copies);
  },
};

function segments(radius, { quality }) {
  const most = Math.max(8, 96 * quality);
  const least = Math.max(8, 24 * quality);
  const sag = Math.min(CHORD / quality / Math.max(radius, 1e-9), 1);
  const wanted = Math.PI / Math.acos(1 - sag);
  // A multiple of four puts vertices on both axes, so that widths come out exact.
  return 4 * Math.round(Math.min(most, Math.max(least, wanted)) / 4);
}

function subdivide(loops) {
  const all = loops.flat();
  const span = (k) => Math.max(...all.map((p) => p[k])) - Math.min(...all.map((p) => p[k]));
  const longest = Math.max(span(0), span(1)) / 16;
  return loops.map((loop) =>
    loop.flatMap(([x, y], i) => {
      const [u, v] = loop[(i + 1) % loop.length];
      const n = Math.max(1, Math.ceil(Math.hypot(u - x, v - y) / longest));
      return Array.from({ length: n }, (_, j) => [x + ((u - x) * j) / n, y + ((v - y) * j) / n]);
    }),
  );
}

function positive(node, key) {
  const value = node[key];
  if (!(value > 0 && Number.isFinite(value))) fail(node, `"${key}" must be a number above 0.`);
  return value;
}

function points(owner, list, least) {
  const good = (p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]);
  if (!Array.isArray(list) || list.length < least || !list.every(good)) {
    fail(owner, `an outline needs at least ${least} points written as [x, y].`);
  }
  return list;
}

function checkFrame(node, f) {
  if (!Array.isArray(f) || f.length !== 12 || !f.every(Number.isFinite)) {
    fail(node, "a frame must be 12 numbers (a 3 by 4 matrix, row by row).");
  }
  return f;
}

// Ours are row-major 3x4, the kernel takes column-major 4x4.
function mat4(node, frame) {
  const f = checkFrame(node, frame);
  return [f[0], f[4], f[8], 0, f[1], f[5], f[9], 0, f[2], f[6], f[10], 0, f[3], f[7], f[11], 1];
}

// ---- meshes going into the kernel ------------------------------------------

function fromKernelMesh(node, { verts, tris }) {
  if (!closed(tris)) {
    fail(node, "its surface is not watertight; it has holes or edges shared by three faces.");
  }
  if (massProperties(verts, tris).volume < 0) flip(tris);
  return new kernel.Manifold(
    new kernel.Mesh64({
      numProp: 3,
      vertProperties: Float64Array.from(verts),
      triVerts: Uint32Array.from(tris),
    }),
  );
}

/** The numbers of a mesh that came packed: little-endian float32 "v" and uint32 "t", as base64. */
export function unpack({ v, t }) {
  const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;
  return { positions: new Float32Array(bytes(v)), index: new Uint32Array(bytes(t)) };
}

function soup(node) {
  if (typeof node.v === "string" && typeof node.t === "string") {
    const { positions, index } = unpack(node);
    if (!index.length) fail(node, 'a mesh needs "vertices" and "triangles".');
    return { verts: positions, tris: index };
  }
  const { vertices, triangles } = node;
  if (!Array.isArray(vertices) || !Array.isArray(triangles) || !triangles.length) {
    fail(node, 'a mesh needs "vertices" and "triangles".');
  }
  return { verts: vertices.flat(), tris: triangles.flat() };
}

function meshNode(node) {
  const { verts, tris } = soup(node);
  try {
    return fromMesh(verts, tris);
  } catch (error) {
    fail(node, error.message);
  }
}

function loftMesh(node) {
  const { sections } = node;
  const ring = node.closed === true;
  if (!Array.isArray(sections) || sections.length < (ring ? 3 : 2)) {
    fail(node, "a loft needs at least 2 sections, or 3 when it is closed.");
  }
  const sizes = sections[0].loops?.map((loop) => loop.length) ?? [];
  if (!sizes.length) fail(node, "a loft section needs at least one loop.");
  for (const s of sections) {
    const same = s.loops?.length === sizes.length && s.loops.every((l, i) => l.length === sizes[i]);
    if (!same) fail(node, "every loft section needs the same loops and point counts.");
    s.loops.forEach((loop) => points(node, loop, 3));
  }
  // Outside loop anticlockwise and holes clockwise, reversed alike in every section.
  const reverse = sizes.map((_, i) => {
    const areas = sections.map((s) => area(s.loops[i]));
    const first = areas.find((a) => Math.abs(a) > 1e-9) ?? 0;
    return i === 0 ? first < 0 : first > 0;
  });
  const loops = sections.map((s) =>
    s.loops.map((loop, i) => (reverse[i] ? [...loop].reverse() : loop)),
  );
  const verts = [];
  sections.forEach((s, k) => {
    const f = checkFrame(node, s.frame);
    for (const [x, y] of loops[k].flat()) {
      for (const r of [0, 4, 8]) verts.push(f[r] * x + f[r + 1] * y + f[r + 3]);
    }
  });
  const per = sizes.reduce((a, b) => a + b, 0);
  const tris = [];
  for (let k = 0; k < sections.length - (ring ? 0 : 1); k++) {
    const low = k * per;
    const high = ((k + 1) % sections.length) * per;
    let start = 0;
    for (const n of sizes) {
      for (let i = 0; i < n; i++) {
        const a = start + i;
        const b = start + ((i + 1) % n);
        tris.push(low + a, low + b, high + b, low + a, high + b, high + a);
      }
      start += n;
    }
  }
  if (!ring) {
    cap(loops[0], 0, tris, true);
    cap(loops.at(-1), (sections.length - 1) * per, tris, false);
  }
  return weld(verts, tris);
}

function cap(loops, base, tris, reversed) {
  const outside = area(loops[0]);
  if (Math.abs(outside) < 1e-9) return; // the section is a point or a line
  // Mirroring a clockwise outline keeps the point order, which the sides rely on.
  const flat = outside > 0 ? loops : loops.map((loop) => loop.map(([x, y]) => [-x, y]));
  for (const [a, b, c] of kernel.triangulate(flat)) {
    tris.push(base + a, base + (reversed ? c : b), base + (reversed ? b : c));
  }
}

function area(loop) {
  let twice = 0;
  loop.forEach(([x, y], i) => {
    const [u, v] = loop[(i + 1) % loop.length];
    twice += x * v - u * y;
  });
  return twice / 2;
}

/** Merge vertices that coincide and drop the triangles that collapse. */
function weld(positions, index) {
  const count = positions.length / 3;
  if (!Number.isInteger(count)) throw new Error("Vertex positions must come in threes (x, y, z).");
  const low = [Infinity, Infinity, Infinity];
  const high = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < positions.length; i++) {
    const v = positions[i];
    if (!Number.isFinite(v)) throw new Error("A vertex of the mesh is not a finite number.");
    low[i % 3] = Math.min(low[i % 3], v);
    high[i % 3] = Math.max(high[i % 3], v);
  }
  const near = 1e-6 * Math.hypot(...high.map((v, k) => v - low[k])) || 1e-9;
  const size = 8 * near;
  const cells = new Map();
  const verts = [];
  const moved = new Uint32Array(count);
  const find = (p) => {
    const span = p.map((v) => [Math.floor((v - near) / size), Math.floor((v + near) / size)]);
    for (let corner = 0; corner < 8; corner++) {
      if (span.some((s, k) => corner & (1 << k) && s[0] === s[1])) continue;
      const key = span.map((s, k) => s[(corner >> k) & 1]).join();
      for (const j of cells.get(key) ?? []) {
        if (p.every((v, k) => Math.abs(v - verts[3 * j + k]) <= near)) return j;
      }
    }
    return -1;
  };
  for (let i = 0; i < count; i++) {
    const p = [positions[3 * i], positions[3 * i + 1], positions[3 * i + 2]];
    let j = find(p);
    if (j < 0) {
      j = verts.length / 3;
      verts.push(...p);
      const key = p.map((v) => Math.floor(v / size)).join();
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(j);
    }
    moved[i] = j;
  }
  const corners = index?.length ?? count;
  if (corners % 3) throw new Error("Triangle corners must come in threes.");
  const tris = [];
  for (let t = 0; t < corners; t += 3) {
    const [a, b, c] = [0, 1, 2].map((k) => {
      const i = index ? index[t + k] : t + k;
      if (!(Number.isInteger(i) && i >= 0 && i < count)) {
        throw new Error(`Triangle ${t / 3} points at vertex ${i}, which does not exist.`);
      }
      return moved[i];
    });
    if (a !== b && b !== c && c !== a) tris.push(a, b, c);
  }
  return { verts, tris };
}

// Watertight and consistently wound: every directed edge meets its reverse exactly once.
function closed(tris) {
  const open = new Map();
  for (let t = 0; t < tris.length; t += 3) {
    for (let k = 0; k < 3; k++) {
      const a = tris[t + k];
      const b = tris[t + ((k + 1) % 3)];
      const key = a < b ? `${a},${b}` : `${b},${a}`;
      const seen = open.get(key) ?? [0, 0];
      seen[a < b ? 0 : 1]++;
      open.set(key, seen);
    }
  }
  return [...open.values()].every(([up, down]) => up === 1 && down === 1);
}

function flip(tris) {
  for (let t = 0; t < tris.length; t += 3) {
    [tris[t + 1], tris[t + 2]] = [tris[t + 2], tris[t + 1]];
  }
}

// ---- meshes coming out -----------------------------------------------------

function readMesh(body) {
  if (body.isEmpty()) return { verts: [], tris: [] };
  const { numProp, vertProperties, triVerts } = body.getMesh64();
  const verts = new Float64Array((vertProperties.length / numProp) * 3);
  for (let i = 0; i < verts.length; i++) {
    verts[i] = vertProperties[Math.floor(i / 3) * numProp + (i % 3)];
  }
  return { verts, tris: Array.from(triVerts) };
}

/** 1 for each triangle lying in the plane and facing `outward`. */
function cutFaces({ verts, tris }, outward, normal, offset) {
  const reach = verts.reduce((m, v) => Math.max(m, Math.abs(v)), 1);
  const on = (i) =>
    Math.abs(verts[3 * i] * normal[0] + verts[3 * i + 1] * normal[1] +
      verts[3 * i + 2] * normal[2] - offset) < 1e-7 * reach;
  const flags = new Uint8Array(tris.length / 3);
  for (let t = 0; t < flags.length; t++) {
    const corners = tris.slice(3 * t, 3 * t + 3);
    if (!corners.every(on)) continue;
    const n = faceNormal(verts, corners);
    flags[t] = dot(n, outward) > 0 || Math.hypot(...n) === 0 ? 1 : 0;
  }
  return flags;
}

function faceNormal(verts, [a, b, c]) {
  const edge = (i) => [0, 1, 2].map((k) => verts[3 * i + k] - verts[3 * a + k]);
  return cross(edge(b), edge(c));
}

/** Unit normal of each triangle, and its edges with the triangles on them. */
function topology(verts, tris) {
  const count = tris.length / 3;
  const nv = verts.length / 3;
  const normals = [];
  const areas = new Float64Array(count); // twice the area of each triangle
  const slivers = [];
  const edges = new Map();
  for (let t = 0; t < count; t++) {
    const corners = tris.slice(3 * t, 3 * t + 3);
    const n = faceNormal(verts, corners);
    const length = (areas[t] = Math.hypot(...n));
    const sides = [0, 1, 2].map((k) => {
      const a = corners[k];
      const b = corners[(k + 1) % 3];
      const key = a < b ? a * nv + b : b * nv + a;
      let edge = edges.get(key);
      if (!edge) edges.set(key, (edge = { a, b, faces: [] }));
      edge.faces.push(t);
      const d = [0, 1, 2].map((j) => verts[3 * a + j] - verts[3 * b + j]);
      return { edge, length: Math.hypot(...d) };
    });
    const longest = sides.reduce((m, s) => (s.length > m.length ? s : m));
    if (length <= 1e-7 * longest.length ** 2) slivers.push([t, longest.edge]);
    normals.push(length > 0 ? n.map((v) => v / length) : [0, 0, 0]);
  }
  // A sliver has no direction of its own: it takes the one across its longest side.
  for (const [t, edge] of slivers) {
    const other = edge.faces.find((f) => f !== t);
    if (other !== undefined) normals[t] = normals[other];
  }
  return { normals, areas, edges: [...edges.values()] };
}

/**
 * The flat faces among the planes of a mesh: those that meet a neighbour smoothly but are
 * no facet of a curve. Gives the plane each triangle lies in, which of those planes are
 * flat faces, and by plane its unit normal.
 */
function flatFaces(verts, tris, { normals, areas, edges }) {
  const count = tris.length / 3;
  const plane = new Int32Array(count);
  for (let t = 0; t < count; t++) plane[t] = t;
  const root = (i) => {
    while (plane[i] !== i) i = plane[i] = plane[plane[i]];
    return i;
  };
  const smooth = [];
  for (const edge of edges) {
    if (edge.faces.length !== 2) continue;
    const [s, t] = edge.faces;
    const cos = dot(normals[s], normals[t]);
    if (cos > SAME_PLANE) plane[root(s)] = root(t);
    else if (cos > SHARP) smooth.push(edge);
  }
  // Each plane's triangles as a chain, and its normal weighted by their areas.
  const head = new Int32Array(count).fill(-1);
  const next = new Int32Array(count);
  const unit = new Float64Array(3 * count);
  for (let t = 0; t < count; t++) {
    const at = (plane[t] = root(t));
    next[t] = head[at];
    head[at] = t;
    for (let k = 0; k < 3; k++) unit[3 * at + k] += areas[t] * normals[t][k];
  }
  for (let at = 0; at < count; at++) {
    if (head[at] < 0) continue;
    const length = Math.hypot(unit[3 * at], unit[3 * at + 1], unit[3 * at + 2]) || 1;
    for (let k = 0; k < 3; k++) unit[3 * at + k] /= length;
  }
  // How far a plane reaches from an edge of its outline.
  const width = (at, a, b) => {
    const x = verts[3 * a];
    const y = verts[3 * a + 1];
    const z = verts[3 * a + 2];
    const u = verts[3 * b] - x;
    const v = verts[3 * b + 1] - y;
    const w = verts[3 * b + 2] - z;
    let most = 0;
    for (let t = head[at]; t >= 0; t = next[t]) {
      for (let k = 0; k < 3; k++) {
        const i = 3 * tris[3 * t + k];
        const p = verts[i] - x;
        const q = verts[i + 1] - y;
        const r = verts[i + 2] - z;
        const out = (q * w - r * v) ** 2 + (r * u - p * w) ** 2 + (p * v - q * u) ** 2;
        if (out > most) most = out;
      }
    }
    return Math.sqrt(most / (u * u + v * v + w * w || 1));
  };
  const flat = new Uint8Array(count);
  for (const { a, b, faces } of smooth) {
    const s = plane[faces[0]];
    const t = plane[faces[1]];
    if (s === t || (flat[s] && flat[t])) continue;
    const cos =
      unit[3 * s] * unit[3 * t] + unit[3 * s + 1] * unit[3 * t + 1] +
      unit[3 * s + 2] * unit[3 * t + 2];
    const angle = Math.acos(Math.min(1, cos));
    const ws = width(s, a, b);
    const wt = width(t, a, b);
    const stands = (w, other) =>
      (w * angle) / 8 > STAND_OFF || ((w * angle) / 8 > BESIDE_STAND_OFF && w > 3 * other);
    if (stands(ws, wt)) flat[s] = 1;
    if (stands(wt, ws)) flat[t] = 1;
  }
  return { plane, flat, unit };
}

function toSolid({ verts, tris }, cutFlags) {
  let mass = massProperties(verts, tris);
  const watertight = closed(tris);
  if (mass.volume < 0) {
    flip(tris);
    mass = massProperties(verts, tris);
  }
  const topo = topology(verts, tris);
  const { normals, edges } = topo;
  const flag = (t) => (cutFlags ? cutFlags[t] : 0);
  // Corners joined across smooth edges share one output vertex.
  const parent = Int32Array.from(tris, (_, i) => i);
  const root = (i) => {
    while (parent[i] !== i) i = parent[i] = parent[parent[i]];
    return i;
  };
  const cornerAt = (t, v) => 3 * t + (tris[3 * t] === v ? 0 : tris[3 * t + 1] === v ? 1 : 2);
  const lines = [];
  for (const { a, b, faces } of edges) {
    const [s, t] = faces;
    const smooth =
      faces.length === 2 && flag(s) === flag(t) && dot(normals[s], normals[t]) > SHARP;
    if (smooth) {
      for (const v of [a, b]) parent[root(cornerAt(s, v))] = root(cornerAt(t, v));
    } else {
      for (const v of [a, b]) lines.push(verts[3 * v], verts[3 * v + 1], verts[3 * v + 2]);
    }
  }
  // A flat face is shaded with its own normal to its edges, and a curve that runs into it
  // at a tangent takes that normal there.
  const { plane, flat, unit } = flatFaces(verts, tris, topo);
  const beside = new Map(); // smoothed corner -> the flat faces that meet there
  for (let i = 0; i < tris.length; i++) {
    const face = plane[(i / 3) | 0];
    if (!flat[face]) continue;
    const r = root(i);
    const faces = beside.get(r);
    if (!faces) beside.set(r, [face]);
    else if (!faces.includes(face)) faces.push(face);
  }
  const facing = (face, n) =>
    unit[3 * face] * n[0] + unit[3 * face + 1] * n[1] + unit[3 * face + 2] * n[2];
  const faceAt = (t, r) => {
    if (flat[plane[t]]) return plane[t];
    const faces = beside.get(r);
    if (!faces) return -1;
    const best = faces.reduce((a, b) => (facing(b, normals[t]) > facing(a, normals[t]) ? b : a));
    return facing(best, normals[t]) > TANGENT ? best : -1;
  };
  const slot = new Map();
  const index = new Uint32Array(tris.length);
  const positions = [];
  const sums = [];
  const cut = [];
  for (let i = 0; i < tris.length; i++) {
    const t = (i / 3) | 0;
    const r = root(i);
    const face = faceAt(t, r);
    const key = r + tris.length * (face + 1);
    let at = slot.get(key);
    if (at === undefined) {
      at = slot.size;
      slot.set(key, at);
      const v = tris[i];
      positions.push(verts[3 * v], verts[3 * v + 1], verts[3 * v + 2]);
      if (face < 0) sums.push(0, 0, 0);
      else sums.push(unit[3 * face], unit[3 * face + 1], unit[3 * face + 2]);
      cut.push(flag(t));
    }
    index[i] = at;
    if (face >= 0) continue;
    const weight = cornerAngle(verts, tris, t, i % 3);
    for (let k = 0; k < 3; k++) sums[3 * at + k] += weight * normals[t][k];
  }
  for (let i = 0; i < sums.length; i += 3) {
    const length = Math.hypot(sums[i], sums[i + 1], sums[i + 2]);
    if (length === 0) sums[i + 2] = 1;
    else for (let k = 0; k < 3; k++) sums[i + k] /= length;
  }
  const solid = {
    positions: Float32Array.from(positions),
    normals: Float32Array.from(sums),
    index,
    edges: Float32Array.from(lines),
    ...mass,
    triangles: tris.length / 3,
    watertight,
  };
  if (cutFlags) solid.cut = Float32Array.from(cut);
  return solid;
}

function cornerAngle(verts, tris, t, k) {
  const at = tris[3 * t + k];
  const arm = (j) => {
    const i = tris[3 * t + ((k + j) % 3)];
    return [0, 1, 2].map((c) => verts[3 * i + c] - verts[3 * at + c]);
  };
  const u = arm(1);
  const v = arm(2);
  return Math.atan2(Math.hypot(...cross(u, v)), dot(u, v));
}

/** Volume, centre of mass, inertia about it and bounds, by the divergence theorem. */
function massProperties(verts, tris) {
  const min = [Infinity, Infinity, Infinity];
  const max = [-Infinity, -Infinity, -Infinity];
  for (const i of tris) {
    for (let k = 0; k < 3; k++) {
      min[k] = Math.min(min[k], verts[3 * i + k]);
      max[k] = Math.max(max[k], verts[3 * i + k]);
    }
  }
  if (!tris.length) {
    min.fill(0);
    max.fill(0);
  }
  // Summing about the middle of the box keeps rounding small far from the origin.
  const middle = min.map((v, k) => (v + max[k]) / 2);
  let volume = 0;
  const first = [0, 0, 0];
  const second = [0, 0, 0, 0, 0, 0, 0, 0, 0];
  const p = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  const sum = [0, 0, 0];
  for (let t = 0; t < tris.length; t += 3) {
    for (let j = 0; j < 3; j++) {
      for (let k = 0; k < 3; k++) p[j][k] = verts[3 * tris[t + j] + k] - middle[k];
    }
    const det = dot(p[0], cross(p[1], p[2]));
    volume += det / 6;
    for (let k = 0; k < 3; k++) {
      sum[k] = p[0][k] + p[1][k] + p[2][k];
      first[k] += (det / 24) * sum[k];
    }
    for (let r = 0; r < 3; r++) {
      for (let c = 0; c < 3; c++) {
        second[3 * r + c] +=
          (det / 120) *
          (p[0][r] * p[0][c] + p[1][r] * p[1][c] + p[2][r] * p[2][c] + sum[r] * sum[c]);
      }
    }
  }
  const size = Math.max(...max.map((v, k) => v - min[k]), 0);
  const solid = Math.abs(volume) > 1e-9 * size ** 3;
  const offset = first.map((v) => (solid ? v / volume : 0));
  const central = second.map((v, i) => v - volume * offset[(i / 3) | 0] * offset[i % 3]);
  const trace = central[0] + central[4] + central[8];
  const sign = volume < 0 ? -1 : 1;
  const inertia = central.map((v, i) => (solid ? sign * ((i % 4 ? 0 : trace) - v) : 0));
  return {
    volume,
    com: middle.map((v, k) => v + offset[k]),
    inertia,
    bounds: { min, max },
  };
}

function unitPlane({ normal, offset = 0 }) {
  const length = Array.isArray(normal) ? Math.hypot(...normal) : 0;
  if (!(length > 0) || !Number.isFinite(offset)) {
    throw new Error("A cutting plane needs a direction [x, y, z] and an offset in mm.");
  }
  return { normal: normal.map((v) => v / length), offset: offset / length };
}

function cross(a, b) {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

function dot(a, b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

function unit(a) {
  const length = Math.hypot(...a);
  return a.map((v) => v / length);
}
