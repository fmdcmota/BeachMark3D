// Finds where parts run into each other anywhere in the motion. The search runs in workers,
// which are this same module, so that the view keeps moving. Lengths in mm.

import { post } from "./api.js";
import { gapBetween, shrunk, tree } from "./near.js";
import { kernelSolid, poseMat4, ready } from "./solid.js";

const FLOOR = 0.05; // mm of overlap that faces in contact and round facets give by themselves
const SPACING = 0.5; // mm a part may move between two looks, so that no deeper hit slips through
const MOST_LOOKS = 4000; // per pair: a shaft that spins many times is looked at more coarsely
const NEAR = 20; // mm beyond which the distance between two parts is not measured
const CLOSE = 0.002; // mm: what is asked of parts that were near, as the true gap is slow to find
const MOST_WORKERS = 4; // the view needs a processor too
const STEPS = 360; // of the motion that is asked for, so that poses between them are near enough
const PATIENCE = 60000; // ms without a word from the search before it is given up
const ALIVE = 2000; // ms between words from a search that is still busy with one pair
const PER_PAIR = 30000; // ms for one pair, after which it is named as not looked at
const WHOLE = 150000; // ms after which no further pair is begun
const SLOW = Symbol("too long");

// ---------------------------------------------------------------- what to test

/**
 * The parts that can be tested and the pairs of them, as [a, b, how]. `how` is "free",
 * "joined" (their fixed groups share a moving joint, so they may overlap by their fit) or
 * "still" (fixed to one another through other parts). Pairs that are meant to touch are left
 * out: parts fixed to each other, and teeth.
 */
export function plan(design, solids) {
  const parts = [];
  const untested = [];
  for (const body of design.bodies) {
    const solid = solids.get(body.name);
    if (!body.shape && !solid) untested.push({ part: body.name, why: "not_drawn" });
    else if (!solid?.triangles) untested.push({ part: body.name, why: "not_drawn" });
    else if (!solid.watertight) untested.push({ part: body.name, why: "open_mesh" });
    else if (body.shape_complete === false) untested.push({ part: body.name, why: "incomplete" });
    else parts.push({ name: body.name, solid, rest: body.placement, teeth: Boolean(body.gear?.teeth) });
  }
  const group = new Map(); // body -> the body that stands for all that are fixed together
  const root = (name) => (group.has(name) ? root(group.get(name)) : name);
  for (const j of design.joints) {
    if (j.kind === "fixed" && root(j.parent) !== root(j.child)) group.set(root(j.parent), root(j.child));
  }
  const key = (a, b) => [a, b].sort().join("\n");
  const moving = design.joints.filter((j) => j.kind !== "fixed");
  const joined = new Set(moving.map((j) => key(root(j.parent), root(j.child))));
  const direct = new Set(design.joints.filter((j) => j.kind === "fixed").map((j) => key(j.parent, j.child)));
  const teeth = new Set(design.meshes.map((m) => key(m.part_a, m.part_b)));
  // A pinion and its rack are tied by `follows` and no mesh.
  const child = (name) => design.joints.find((j) => j.name === name)?.child;
  for (const j of moving) {
    const [a, b] = [j.child, child(j.follows)];
    if (b && design.bodies.some((body) => (body.name === a || body.name === b) && body.gear?.teeth)) {
      teeth.add(key(a, b));
    }
  }
  const pairs = [];
  let meshed = 0;
  parts.forEach((one, i) => {
    for (let k = i + 1; k < parts.length; k++) {
      const other = parts[k];
      const names = key(one.name, other.name);
      if (teeth.has(names)) meshed += 1;
      else if (!direct.has(names)) {
        const [a, b] = [root(one.name), root(other.name)];
        pairs.push([i, k, a === b ? "still" : joined.has(key(a, b)) ? "joined" : "free"]);
      }
    }
  });
  return { parts, pairs, untested, meshed };
}

// ---------------------------------------------------------------- poses

const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

function turn([x, y, z, w], p) {
  const t = cross([x, y, z], p).map((v) => 2 * v);
  const u = cross([x, y, z], t);
  return p.map((v, k) => v + w * t[k] + u[k]);
}

const times = ([ax, ay, az, aw], [bx, by, bz, bw]) => [
  aw * bx + ax * bw + ay * bz - az * by,
  aw * by - ax * bz + ay * bw + az * bx,
  aw * bz + ax * by - ay * bx + az * bw,
  aw * bw - ax * bx - ay * by - az * bz,
];

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const back = ([x, y, z, w]) => [-x, -y, -z, w];
const move = ({ pos, quat }, p) => turn(quat, p).map((v, k) => v + pos[k]);
const unmove = ({ pos, quat }, p) => turn(back(quat), p.map((v, k) => v - pos[k]));

/** Pose `b` as seen from pose `a`. */
const seen = (a, b) => ({ pos: unmove(a, b.pos), quat: times(back(a.quat), b.quat) });

/** The pose at step `s` of a track, which may lie between two steps and go round. */
function poseAt({ pos, quat }, s) {
  const n = pos.length;
  const k = Math.floor(s) % n;
  const next = (k + 1) % n;
  const u = s - Math.floor(s);
  if (u === 0) return { pos: pos[k], quat: quat[k] };
  const sign = quat[k].reduce((sum, v, i) => sum + v * quat[next][i], 0) < 0 ? -1 : 1;
  const q = quat[k].map((v, i) => v * (1 - u) + sign * u * quat[next][i]);
  const long = Math.hypot(...q);
  return { pos: pos[k].map((v, i) => v * (1 - u) + u * pos[next][i]), quat: q.map((v) => v / long) };
}

const corners = ({ min, max }, by = 0) =>
  Array.from({ length: 8 }, (_, i) => [0, 1, 2].map((k) => ((i >> k) & 1 ? max[k] + by : min[k] - by)));

/** The box round a box that has been moved. */
function boxAt(box, pose) {
  const points = corners(box).map((p) => move(pose, p));
  return {
    min: [0, 1, 2].map((k) => Math.min(...points.map((p) => p[k]))),
    max: [0, 1, 2].map((k) => Math.max(...points.map((p) => p[k]))),
  };
}

const apart = (a, b) =>
  Math.hypot(...[0, 1, 2].map((k) => Math.max(0, a.min[k] - b.max[k], b.min[k] - a.max[k])));

export { poseAt, seen, travel, turn };

// ---------------------------------------------------------------- how deep

/** How thick an overlap is: the least width across its faces, but for a thin shell, such as
 *  the fit of a pin, twice its volume over its surface says more. Also the middle of it. */
function measure(overlap) {
  let deepest = { depth: 0, at: [0, 0, 0] };
  const pieces = overlap.decompose();
  for (const piece of pieces) {
    const volume = piece.volume();
    if (!(volume > 0)) continue;
    const { numProp, vertProperties: v, triVerts } = piece.getMesh64();
    const point = (i) => [v[numProp * i], v[numProp * i + 1], v[numProp * i + 2]];
    const ways = new Map();
    for (let t = 0; t < triVerts.length; t += 3) {
      const [a, b, c] = [0, 1, 2].map((k) => point(triVerts[t + k]));
      const n = cross(b.map((x, k) => x - a[k]), c.map((x, k) => x - a[k]));
      const long = Math.hypot(...n);
      if (long > 1e-9) ways.set(n.map((x) => Math.round((4 * x) / long)).join(), n.map((x) => x / long));
    }
    const points = Array.from({ length: v.length / numProp }, (_, i) => point(i));
    let width = (6 * volume) / piece.surfaceArea();
    for (const n of ways.values()) {
      let [low, high] = [Infinity, -Infinity];
      for (const p of points) {
        const along = p[0] * n[0] + p[1] * n[1] + p[2] * n[2];
        low = Math.min(low, along);
        high = Math.max(high, along);
      }
      width = Math.min(width, high - low);
    }
    if (width > deepest.depth) {
      const { min, max } = piece.boundingBox();
      deepest = { depth: width, at: min.map((x, k) => (x + max[k]) / 2) };
    }
  }
  for (const piece of pieces) piece.delete();
  return deepest;
}

// ---------------------------------------------------------------- the search

/** Two parts, `b` seen from `a`. */
function pair(a, b) {
  const own = { min: a.box.min, max: a.box.max };
  /** {depth, at, gap} with `b` at `pose`. */
  let inside = true; // one part may hold the other without their surfaces meeting
  let near = false;
  return (pose) => {
    const clear = apart(own, boxAt(b.box, pose));
    if (clear > 0) return { depth: 0, gap: clear };
    const [x, y, z] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map((v) => turn(pose.quat, v));
    const rows = [0, 1, 2].map((k) => [x[k], y[k], z[k]]);
    const gap = gapBetween(a.tree, b.inner, { pos: pose.pos, rows }, near ? CLOSE : NEAR);
    near = gap < 4 * SPACING;
    if (gap > 0 && !inside) return { depth: 0, gap };
    const there = b.body.transform(poseMat4(pose));
    const overlap = a.body.intersect(there);
    const volume = overlap.volume();
    inside = volume > 1e-6;
    const found = inside ? { gap: 0, ...measure(overlap) } : { depth: 0, gap };
    overlap.delete();
    there.delete();
    return found;
  };
}

/** How far a point of one box can move against the other between steps `k` and `k + 1`. */
function travel(a, b, rel, k, gap) {
  const [now, next] = [rel(k), rel(k + 1)];
  const far = (points) => Math.max(...points.map((q) => Math.hypot(...move(next, q).map((v, i) => v - move(now, q)[i]))));
  // Only what is near the other part matters, so the smaller of the two bounds will do.
  return Math.min(far(corners(b.box)), far(corners(a.box, gap).map((p) => unmove(now, p))));
}

/** How far a part gets in the motion, roughly. */
const travelled = ({ track }) =>
  (track?.pos ?? []).reduce((sum, p, i) => sum + Math.hypot(...p.map((v, k) => v - track.pos[0][k]),
    ...track.quat[i].map((v, k) => 10 * (v - track.quat[0][k]))), 0);

function search(one, other, how, drive, tick) {
  // The one that moves more is said to hit the other.
  const [a, b] = travelled(other) > travelled(one) ? [other, one] : [one, other];
  const look = pair(a, b);
  const drawn = seen(a.rest, b.rest);
  const at = look(drawn);
  const found = [];
  const report = (kind, depth, s, middle, fit = 0, always = false) => {
    const n = drive?.length ?? 1;
    const [k, u] = [Math.floor(s) % n, s - Math.floor(s)];
    const rel = kind === "moving" ? seen(poseAt(a.track, s), poseAt(b.track, s)) : drawn;
    const pose = kind === "moving" ? poseAt(a.track, s) : a.rest;
    found.push({
      a: a.name, b: b.name, kind, always, depth_mm: depth, fit_mm: fit,
      share: (s % n) / n,
      at_value: kind === "moving" ? drive[k] + u * (drive[(k + 1) % n] - drive[k]) : 0,
      point_a: middle, point_b: unmove(rel, middle), world: move(pose, middle),
    });
  };
  if (at.depth > FLOOR && how !== "joined") report(how === "still" ? "fixed" : "drawn", at.depth, 0, at.at);
  if (how === "still" || !a.track || !b.track) return found;

  const n = a.track.pos.length;
  const rel = (s) => seen(poseAt(a.track, s), poseAt(b.track, s));
  const moves = [];
  let total = 0;
  for (let k = 0; k < n; k++) total += moves[k] = travel(a, b, rel, k, SPACING);
  if (total < FLOOR) return found; // they keep their places
  const spacing = Math.max(SPACING, total / MOST_LOOKS);
  // A shaft that goes round again comes back to poses that have been looked at.
  const reach = Math.hypot(...[0, 1, 2].map((k) => Math.max(Math.abs(b.box.min[k]), Math.abs(b.box.max[k]))));
  const seenBefore = new Map();
  const hits = (s) => {
    tick();
    const pose = rel(s);
    const sign = pose.quat.find((q) => Math.abs(q) > 0.5) < 0 ? -1 : 1;
    const key = [...pose.pos, ...pose.quat.map((q) => sign * 2 * reach * q)].map((v) => Math.round(v / FLOOR)).join();
    let now = seenBefore.get(key);
    if (!now) seenBefore.set(key, (now = look(pose)));
    return { s, ...now };
  };
  const looks = [];
  for (let s = 0; s < n - 1e-6;) {
    const now = hits(s);
    looks.push(now);
    // Parts that are clear of each other cannot meet before one has moved that far.
    const reach = Math.max(now.gap, spacing);
    const wide = now.gap > spacing;
    let left = reach;
    while (left > 1e-9 && s < n - 1e-6) {
      const k = Math.floor(s + 1e-6);
      const speed = wide ? travel(a, b, rel, k, reach) : moves[k];
      const room = k + 1 - s;
      const step = speed * room <= left ? room : left / speed;
      s = step === room ? k + 1 : s + step;
      left -= step * speed;
    }
  }
  // A fit is there all the way round, so for joined parts only what comes and goes counts.
  // The drawing may show them already run into their end stop.
  const fit = how === "joined" ? Math.min(at.depth, ...looks.map((l) => l.depth)) : at.depth;
  const hit = (l) => l.depth > fit + FLOOR;
  let first = looks.findIndex(hit);
  if (first < 0) return found;
  const always = looks.every(hit);
  // A hit that runs over the start of the cycle begins near its end.
  if (first === 0 && !always) first = (looks.findLastIndex((l) => !hit(l)) + 1) % looks.length;
  let start = looks[first];
  if (!always) {
    let free = looks.at(first - 1).s;
    if (free > start.s) free -= n;
    let s = start.s;
    for (let i = 0; i < 12 && (s - free) * moves[(Math.floor(free) + n) % n] > 0.1; i++) {
      const middle = (free + s) / 2;
      const there = hits((middle + n) % n);
      if (hit(there)) [s, start] = [middle, there];
      else free = middle;
    }
  }
  const depth = looks.reduce((most, l) => Math.max(most, l.depth), start.depth);
  report("moving", depth, always ? 0 : start.s, start.at, fit, always);
  return found;
}

/**
 * Searches pairs of `parts`, each {name, solid, rest, track}. `track` is {pos, quat} for each
 * step of the motion and `drive` the driven value at each. A part is built when first needed.
 * A pair that takes longer than `limit` is given up, and is the `slow` of what `find` returns.
 * `alive` is called now and then while a long pair is searched.
 */
function searcher({ parts, drive, limit = PER_PAIR }, alive) {
  const built = new Map();
  const get = (i) => {
    if (built.has(i)) return built.get(i);
    const body = kernelSolid(parts[i].solid);
    const { numProp, vertProperties, triVerts } = body.getMesh64();
    const mesh = { verts: vertProperties.filter((_, k) => k % numProp < 3), tris: triVerts };
    built.set(i, { ...parts[i], body, box: body.boundingBox(), tree: tree(mesh), inner: tree(shrunk(mesh)) });
    return built.get(i);
  };
  return {
    find([i, k, how]) {
      const began = Date.now();
      let said = began;
      const tick = () => {
        const now = Date.now();
        if (now - began > limit) throw SLOW;
        if (now - said > ALIVE) {
          said = now;
          alive?.();
        }
      };
      try {
        return search(get(i), get(k), how, drive, tick);
      } catch (error) {
        if (error !== SLOW) throw error;
        return Object.assign([], { slow: [parts[i].name, parts[k].name] });
      }
    },
    free() {
      for (const { body } of built.values()) body.delete();
    },
  };
}

/** Every clash among `pairs`, as [a, b, how] of `plan`. */
export function findClashes({ parts, pairs, drive, limit }) {
  const { find, free } = searcher({ parts, drive, limit });
  try {
    const each = pairs.map(find);
    const slow = each.flatMap((one) => (one.slow ? [one.slow] : []));
    return slow.length ? Object.assign(each.flat(), { slow }) : each.flat();
  } finally {
    free();
  }
}

// ---------------------------------------------------------------- in the app

/** The drive that gives every position of the motion. How fast it runs does not matter. */
export function driveOf(design, loadcase) {
  const { joint, sweep } = loadcase.drive ?? {};
  const found = design.joints.find((j) => j.name === joint);
  if (!found) return null;
  const limit = found.limit?.map((x) => `${x} ${found.kind === "prismatic" ? "mm" : "deg"}`);
  if (sweep ?? limit) return { joint, sweep: sweep ?? limit, stroke_time: "2 s" };
  return found.kind === "revolute" ? { joint, speed: "20 rpm" } : null;
}

/** The search shared among workers, each taking the next pair when it is free: {found, slow},
 *  `slow` being the pairs of names that took too long to be looked at, or a rejection. `stop` is given what ends them all. */
async function inWorkers({ parts, pairs, drive }, stop, heard) {
  const count = Math.max(1, Math.min(MOST_WORKERS, (navigator.hardwareConcurrency ?? 2) - 1, pairs.length));
  const workers = Array.from({ length: count }, () => new Worker(new URL(import.meta.url), { type: "module" }));
  const end = () => workers.forEach((worker) => worker.terminate());
  stop(end);
  // The quickest pairs first, so that as few as can be are left when the time is up.
  const size = ([i, k]) => parts[i].solid.triangles + parts[k].solid.triangles;
  const waiting = [...pairs].sort((p, q) => size(p) - size(q));
  const found = [];
  const slow = [];
  const began = Date.now();
  try {
    await Promise.all(workers.map((worker) => new Promise((yes, no) => {
      const next = () => {
        if (Date.now() - began > WHOLE) slow.push(...waiting.splice(0).map(([i, k]) => [parts[i].name, parts[k].name]));
        if (waiting.length) worker.postMessage({ pair: waiting.shift() });
        else yes();
      };
      worker.onmessage = ({ data }) => {
        if (data.alive) return heard();
        if (!data.found) return no(new Error("the search failed"));
        heard();
        found.push(...data.found);
        if (data.slow) slow.push(data.slow);
        next();
      };
      worker.onerror = no;
      worker.postMessage({ parts, drive });
      next();
    })));
    return { found, slow };
  } finally {
    end();
  }
}

/** Search a design after it is drawn and whenever its sizes or drive change, and go to the
 *  moment of a clash that is picked in the results. `app.clashes()` gives what the test takes. */
export function watchClashes(app, { patience = PATIENCE } = {}) {
  let job = null; // {key, done, stop}
  let drawn = 0;
  let timer;
  const keyNow = () => {
    const { design, params, loadcase } = app.state;
    return JSON.stringify([drawn, params, design && driveOf(design, loadcase), loadcase.gear]);
  };

  function start() {
    const key = keyNow();
    if (job?.key === key) return job.done;
    job?.stop();
    const { design, files, main, params, loadcase } = app.state;
    let end = () => {};
    let finish;
    const done = new Promise((yes) => (finish = yes));
    job = {
      key,
      done,
      stop() {
        end();
        finish(null);
      },
    };
    done.then((answer) => {
      mine.over = true;
      clearTimeout(silence);
      // A search that failed is not an answer: the next test looks again.
      if (answer?.failed && job === mine) job = null;
    });
    const mine = job;
    // Given up when nothing at all has been answered for a while.
    let silence;
    const heard = () => {
      clearTimeout(silence);
      if (mine.over) return;
      silence = setTimeout(() => {
        end();
        finish({ failed: true });
      }, patience);
    };
    heard();
    (async () => {
      const drive = driveOf(design, loadcase);
      const { parts, pairs, untested, meshed } = plan(design, app.solids);
      if (!drive) return finish({ failed: true });
      const { motion } = await post("move", { files, main, params, loadcase, drive, steps: STEPS });
      if (job !== mine || mine.over) return;
      heard();
      for (const part of parts) part.track = motion.bodies[part.name];
      const { found, slow } = await inWorkers({ parts, pairs, drive: motion.drive.value }, (ends) => (end = ends), heard);
      const late = slow.map(([a, b]) => ({ part: a, other: b, why: "too_long" }));
      finish({ found, untested: [...untested, ...late], meshed });
    })().catch(() => finish({ failed: true }));
    return done;
  }

  /** Give up a search that is of other sizes, unless a test is waiting for it. */
  const drop = () => {
    if (!job || job.wanted || job.key === keyNow()) return;
    job.stop();
    job = null;
  };
  const soon = () => {
    drop();
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!app.state.design || !app.solids.size) return;
      // A test under way gets its answer first.
      if (job?.wanted && !job.over) job.done.then(soon);
      else start();
    }, 300);
  };
  app.on("design", ({ fresh }) => {
    if (!fresh) return drop(); // a size was changed
    clearTimeout(timer);
    job?.stop();
    job = null;
  });
  app.on("solids", () => {
    drawn += 1;
    soon();
  });
  app.on("loadcase", soon);
  app.on("select", (ref) => {
    const place = ref?.kind === "mode" ? app.state.result?.places[ref.name] : null;
    if (place?.kind === "clash") app.clock.set({ mode: "cycle", playing: false, t: place.t });
  });
  /** What the search finds for the parts as they are now, for a test that begins. */
  app.clashes = () => {
    start();
    job.wanted = true;
    return job.done.then((answer) => answer ?? { failed: true });
  };
}

if (globalThis.WorkerGlobalScope && globalThis instanceof globalThis.WorkerGlobalScope) {
  const loaded = ready();
  let find = null;
  globalThis.onmessage = async ({ data }) => {
    try {
      await loaded;
      if (data.parts) find = searcher(data, () => globalThis.postMessage({ alive: true })).find;
      else {
        const found = find(data.pair);
        globalThis.postMessage({ found, slow: found.slow });
      }
    } catch (error) {
      console.error(error);
      globalThis.postMessage({});
    }
  };
}
