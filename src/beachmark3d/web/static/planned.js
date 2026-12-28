// The loads in the setup as arrows on the model, before any test has worked them out.

import { parseQuantity } from "./setup-fields.js";

const NEWTONS = { N: 1, mN: 1e-3, kN: 1e3, MN: 1e6, lbf: 4.4482216, kgf: 9.80665 };
const MM = { mm: 1, cm: 10, m: 1000, um: 1e-3, in: 25.4, ft: 304.8 };

function read(text, units, plain) {
  const value = parseQuantity(typeof text === "object" ? text?.value : text, plain);
  return value.kind === "number" ? value.number * (units[value.unit] ?? NaN) : NaN;
}

const minus = (a, b) => a.map((x, i) => x - b[i]);
const length = (v) => Math.hypot(...v);
const scaled = (v, k) => v.map((x) => x * k);

function turned([x, y, z, w], v) {
  const t = [2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])];
  return [
    v[0] + w * t[0] + y * t[2] - z * t[1],
    v[1] + w * t[1] + z * t[0] - x * t[2],
    v[2] + w * t[2] + x * t[1] - y * t[0],
  ];
}

/** How much of a load acts at `time`, from 0 to 1 through the cycle. Straight lines between points. */
function share(schedule, time) {
  if (!Array.isArray(schedule) || !schedule.length) return 1;
  const points = schedule.map((p) => p.map(Number));
  const next = points.findIndex(([t]) => t >= time);
  if (next < 0) return points.at(-1)[1];
  if (next === 0) return points[0][1];
  const [[t0, a], [t1, b]] = [points[next - 1], points[next]];
  return a + ((b - a) * (time - t0)) / (t1 - t0 || 1);
}

/** The place where a load acts, in the axes of its part, or null when it cannot be read. */
function pointOf(body, at) {
  let point = [0, 0, 0];
  if (Array.isArray(at)) point = at.map((x) => read(x, MM, "mm"));
  else if (at) point = body.frames.find((f) => f.name === at)?.pos;
  return point?.every(Number.isFinite) ? point : null;
}

export const STILL_WORDS = "This point stands still, so nothing can push against its motion. " +
  "Choose a place further from the pivot, or a direction.";

/** Whether a load against the motion acts at a place that never moves while the drive turns: every
 *  two places of it in the cycle are within 0.01 mm. False as long as no drive moves anything. */
export function standsStill(design, motion, load) {
  if (load?.direction !== "against_motion" || "moment" in load || !motion?.drive) return false;
  const body = design?.bodies.find((b) => b.name === load.body);
  const point = body && pointOf(body, load.at);
  if (!point) return false;
  const track = motion.bodies[body.name];
  if (!track) return true; // what has no motion stands still
  const places = track.pos.map((p, i) => turned(track.quat[i], point).map((x, k) => x + p[k]));
  return places.every((a, i) => places.every((b, j) => j <= i || length(minus(a, b)) < 0.01));
}

/** The forces of a load case, step by step: [{name, body, at, force}], in mm and N. */
export function plannedLoads(design, loadcase, motion) {
  const out = [];
  for (const load of loadcase.load ?? []) {
    const body = design.bodies.find((b) => b.name === load.body);
    const full = read(load.force, NEWTONS, "N");
    if (!body || !(Math.abs(full) > 0)) continue;
    const point = pointOf(body, load.at);
    if (!point) continue;

    const track = motion?.bodies[body.name] ?? { pos: [body.placement.pos], quat: [body.placement.quat] };
    const at = track.pos.map((p, i) => turned(track.quat[i], point).map((x, k) => x + p[k]));
    const count = at.length;
    const steps = at.map((_, i) => minus(at[(i + 1) % count], at[(i + count - 1) % count]));
    const fastest = Math.max(...steps.map(length));
    const force = at.map((_, i) => {
      const { direction } = load;
      const size = full * share(load.schedule, (i + 0.5) / count);
      if (direction === "against_motion") {
        // Where it turns round there is no direction, and so no force.
        return length(steps[i]) > 1e-3 * fastest ? scaled(steps[i], -size / length(steps[i])) : [0, 0, 0];
      }
      const given = (direction?.part ?? direction)?.map?.(Number);
      if (!given || !(length(given) > 0)) return [0, 0, 0];
      const v = scaled(given, size / length(given));
      return direction.part ? turned(track.quat[i], v) : v;
    });
    out.push({ name: load.name, body: body.name, at, force });
  }
  return out;
}
