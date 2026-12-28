// The springs of the setup drawn in the model: a coil that stretches between its two parts, and a
// flat coil round the joint of a twist spring.

import * as T from "./vendor/three.js";
import { parseQuantity } from "./setup-fields.js";

const millimetres = (text, fallback) => {
  const read = parseQuantity(String(text ?? ""), "mm");
  return read.kind === "number" ? read.number : fallback;
};

/** Where an end sits in the axes of its part, mm, or null if that cannot be told yet. */
export function endPlace(design, part, at) {
  if (Array.isArray(at)) {
    const point = at.map((x) => millimetres(x, null));
    return point.includes(null) ? null : point;
  }
  if (part === "world") return null;
  return design?.bodies.find((b) => b.name === part)?.frames?.find((f) => f.name === at)?.pos ?? null;
}

/** The centre line of a coil along z from 0 to `length`, with a straight lead at each end. */
export function coilLine(length, radius, turns, lead = 0.1) {
  const points = [[0, 0, 0], [0, 0, lead * length]];
  const steps = Math.ceil(turns * 16);
  for (let i = 0; i <= steps; i++) {
    const a = (2 * Math.PI * turns * i) / steps;
    points.push([radius * Math.cos(a), radius * Math.sin(a), length * (lead + ((1 - 2 * lead) * i) / steps)]);
  }
  points.push([0, 0, (1 - lead) * length], [0, 0, length]);
  return points;
}

function tube(points, wire) {
  const path = new T.CatmullRomCurve3(points.map((p) => new T.Vector3(...p)), false, "centripetal");
  return new T.TubeGeometry(path, points.length * 2, wire / 2, 6, false);
}

export function mountSprings(app, viewer) {
  const held = new T.Group();
  const steel = new T.MeshStandardMaterial({ color: 0x8d949c, metalness: 0.6, roughness: 0.4 });
  let drawn = [];
  const Z = new T.Vector3(0, 0, 1);

  const worldOf = (part, point) => {
    const v = new T.Vector3(...point);
    const group = viewer.bodies.get(part)?.group;
    return group ? v.applyQuaternion(group.quaternion).add(group.position) : v;
  };

  function place() {
    if (held.parent !== viewer.marks) viewer.marks.add(held); // another design empties the marks
    held.visible = !viewer.apart;
    for (const s of drawn) {
      // The parts may not be in the view yet when the spring is read.
      if (s.joint) {
        const mark = viewer.joints.get(s.joint)?.mark;
        s.mesh.visible = !!mark;
        if (!mark) continue;
        s.mesh.position.copy(mark.position);
        s.mesh.quaternion.copy(mark.quaternion);
        continue;
      }
      s.mesh.visible = s.ends.every((e) => e.part === "world" || viewer.bodies.has(e.part));
      if (!s.mesh.visible) continue;
      const [a, b] = s.ends.map((e) => worldOf(e.part, e.point));
      const along = b.clone().sub(a);
      const length = along.length();
      if (!s.mesh.geometry.attributes.position) {
        s.length = length || 1;
        s.mesh.geometry = tube(coilLine(s.length, s.radius, s.turns), s.wire);
      }
      s.mesh.position.copy(a);
      s.mesh.quaternion.setFromUnitVectors(Z, along.normalize());
      s.mesh.scale.set(1, 1, length / s.length);
    }
  }

  function build() {
    for (const s of drawn) s.mesh.geometry.dispose();
    held.clear();
    drawn = [];
    const design = app.state.design;
    if (!design) return viewer.invalidate();
    for (const spring of Object.values(app.state.loadcase?.spring ?? {})) {
      const radius = millimetres(spring.coil_d, viewer.size * 0.04) / 2;
      const wire = millimetres(spring.wire_d, radius * 0.25);
      const turns = Math.min(Math.max(Number(spring.coils) || 8, 2), 30);
      if (spring.kind === "twist") {
        const high = Math.max(turns, 3) * wire;
        const points = coilLine(high, radius, Math.min(turns, 8), 0).map(([x, y, z]) => [x, y, z - high / 2]);
        const mesh = new T.Mesh(tube(points, wire), steel);
        held.add(mesh);
        drawn.push({ mesh, joint: spring.joint });
        continue;
      }
      const ends = ["a", "b"].map((side) => ({ part: spring[side], point: endPlace(design, spring[side], spring[`${side}_at`]) }));
      if (ends.some((e) => !e.point)) continue;
      const mesh = new T.Mesh(new T.BufferGeometry(), steel);
      held.add(mesh);
      drawn.push({ mesh, ends, radius, wire, turns });
    }
    place();
    viewer.stale = true;
    viewer.invalidate();
  }

  viewer.onPose = place;
  for (const event of ["loadcase", "solids", "motion", "design"]) app.on(event, build);
}
