// Marks drawn over the parts: force arrows and the drive's torque arc as small solids, joint
// symbols as fine lines, labels, and where parts go in the exploded view. All keep one size on screen.

import * as T from "./vendor/three.js";

/** Lines and arrow heads on a 2D canvas, each with a thin rim in the colour behind the model. */
export class Pen {
  constructor(ctx) {
    this.ctx = ctx;
    this.ink = this.rim = "";
  }

  /** A line through points of the screen, [[x, y], ...]. */
  line(points, width = 1.5, ink = this.ink) {
    const { ctx } = this;
    ctx.beginPath();
    for (const [x, y] of points) ctx.lineTo(x, y);
    ctx.lineCap = ctx.lineJoin = "round";
    for (const [colour, wide] of [[this.rim, width + 1.6], [ink, width]]) {
      ctx.strokeStyle = colour;
      ctx.lineWidth = wide;
      ctx.stroke();
    }
  }

  /** A head at `to`, pointing away from `from`: solid, or open as two strokes. */
  head(from, to, size, { open = false, width = 1.5, ink = this.ink } = {}) {
    const [dx, dy] = [to[0] - from[0], to[1] - from[1]];
    const long = Math.hypot(dx, dy) || 1;
    const [ux, uy] = [dx / long, dy / long];
    const half = size * (open ? 0.55 : 0.4);
    const wing = (side) => [to[0] - ux * size - uy * half * side, to[1] - uy * size + ux * half * side];
    if (open) return this.line([wing(1), to, wing(-1)], width, ink);
    const { ctx } = this;
    ctx.beginPath();
    for (const [x, y] of [to, wing(1), wing(-1)]) ctx.lineTo(x, y);
    ctx.closePath();
    ctx.lineJoin = "round";
    ctx.strokeStyle = this.rim;
    ctx.lineWidth = 2.5;
    ctx.stroke();
    ctx.fillStyle = ink;
    ctx.fill();
  }
}

const circle = (radius, turn, steps) =>
  Array.from({ length: steps + 1 }, (_, i) => {
    const a = (turn * i) / steps;
    return new T.Vector3(radius * Math.cos(a), radius * Math.sin(a), 0);
  });

/** The points of a torque arc about z, `share` of the full arc from -1 to 1, in units of the radius. */
export function arc(share) {
  const size = Math.min(1, Math.abs(share));
  if (size <= 0.02) return null;
  return circle(1, 5 * size * Math.sign(share), Math.ceil(48 * size));
}

/** The symbol of a joint about z, in units of its size: lines, and arrow heads as [from, to]. */
export function jointSymbol(kind) {
  const axis = (half) => [new T.Vector3(0, 0, -half), new T.Vector3(0, 0, half)];
  if (kind === "revolute" || kind === "cylindrical" || kind === "pin_slot") {
    return { lines: [circle(1, 2 * Math.PI, 40), axis(2.6)], heads: [] };
  }
  if (kind === "prismatic") {
    const [a, b] = axis(2.2);
    return { lines: [[a, b]], heads: [[a, b], [b, a]] };
  }
  if (kind === "ball") return { lines: [circle(0.6, 2 * Math.PI, 24)], heads: [] };
  const square = [[1, 1], [-1, 1], [-1, -1], [1, -1], [1, 1]];
  return { lines: [square.map(([x, y]) => new T.Vector3(x * 0.4, y * 0.4, 0))], heads: [] };
}

/** HTML labels that stay beside points of the model. */
/** Whether a line runs through a box, both in px. */
export function crosses([x1, y1, x2, y2], left, top, right, bottom) {
  let [from, to] = [0, 1];
  for (const [start, run, low, high] of [[x1, x2 - x1, left, right], [y1, y2 - y1, top, bottom]]) {
    if (Math.abs(run) < 1e-9) {
      if (start < low || start > high) return false;
      continue;
    }
    const [a, b] = [(low - start) / run, (high - start) / run];
    from = Math.max(from, Math.min(a, b));
    to = Math.min(to, Math.max(a, b));
  }
  return from <= to;
}

export class Labels {
  constructor(root) {
    this.root = root;
    this.items = [];
  }

  clear(kind) {
    this.items = this.items.filter((item) => {
      if (kind && item.kind !== kind) return true;
      item.el.remove();
      item.line?.remove();
      return false;
    });
  }

  /** `where(target)` writes the world position into a vector. A label with `aside` takes the
   *  first side of its point that covers no other label, and is left out if none does. */
  add(kind, el, where, { lift = [0, 0], leader = false, clear = false, aside = false } = {}) {
    const item = { kind, el, where, lift, clear, aside, width: 0, height: 26, shown: true };
    if (leader) {
      item.line = document.createElement("div");
      item.line.className = "leader";
      this.root.append(item.line);
    }
    this.root.append(el);
    this.items.push(item);
    return item;
  }

  /** `ceiling` is the height, in px, above which labels that stand clear are put. `room` says
   *  how much of each side of the view is taken by what lies over it. Points for which `gone` holds
   *  are in the part that a section takes away. `lines` are what is drawn over the model, each
   *  [from, to]: a label beside a point stands clear of them where it can. */
  update(camera, width, height, ceiling, { top = 0, bottom = 0, left = 0, right = 0 } = {}, gone = () => false, lines = []) {
    const point = new T.Vector3();
    const placed = [];
    const onScreen = (v) => {
      point.copy(v).project(camera);
      return [((point.x + 1) / 2) * width, ((1 - point.y) / 2) * height];
    };
    const drawn = lines.map(([from, to]) => [...onScreen(from), ...onScreen(to)]);
    // Those that may give way come last.
    for (const item of [...this.items].sort((a, b) => a.aside - b.aside)) {
      item.where(point);
      const cut = gone(point);
      point.project(camera);
      const seen = item.shown && !cut && point.z < 1 && Math.abs(point.x) < 1.1 && Math.abs(point.y) < 1.1;
      item.el.style.display = seen ? "" : "none";
      if (item.line) item.line.style.display = seen ? "" : "none";
      if (!seen) continue;
      const x = ((point.x + 1) / 2) * width;
      const y = ((1 - point.y) / 2) * height;
      const look = `${item.el.className} ${item.el.textContent}`;
      if (item.look !== look) {
        item.look = look;
        item.width = item.el.offsetWidth;
        item.height = item.el.offsetHeight || 26;
      }
      const [w, h] = [item.width, item.height];
      const free = (left, top) => placed.every((o) =>
        left >= o.left + o.w + 4 || left + w + 4 <= o.left || top >= o.top + o.h + 2 || top + h + 2 <= o.top);
      let [x0, y0] = [x + item.lift[0], y + item.lift[1] - h / 2];
      if (item.aside) {
        const sides = [[8, -h - 4], [-w - 8, -h - 4], [8, 4], [-w - 8, 4], [-w / 2, -h - 16], [-w / 2, 16]];
        const open = sides
          .map(([dx, dy], side) => [x + dx, y + dy, side])
          .filter(([l, t]) => l >= left + 4 && l + w <= width - right - 4 && t >= top + 4 && t + h <= height - bottom - 4
            && free(l, t));
        // It keeps the side it had while that is clear, so that it does not jump about in motion.
        const clear = open.filter(([l, t]) => !drawn.some((line) => crosses(line, l - 1, t + 1, l + w + 1, t + h - 1)));
        const found = clear.find(([, , side]) => side === item.side) ?? clear[0] ?? open[0];
        item.side = found?.[2];
        item.el.style.display = found ? "" : "none";
        if (!found) continue;
        [x0, y0] = found;
      } else {
        if (item.clear) [x0, y0] = [x - w / 2, Math.max(top + 4, Math.min(ceiling - h - 14, y - 60))];
        x0 = Math.min(Math.max(x0, 6), width - w - 6);
      }
      let [at, down] = [x0, y0];
      if (item.line) {
        // Push down past labels that are already there.
        for (const other of placed) {
          if (at < other.left + other.w + 6 && at + w + 6 > other.left && Math.abs(down - other.top) < h) {
            down = other.top + other.h + 2;
          }
        }
        const [dx, dy] = [at + (item.clear ? w / 2 : 12) - x, down + (item.clear ? h : h / 2) - y];
        item.line.style.width = `${Math.hypot(dx, dy)}px`;
        item.line.style.transform = `translate(${x}px, ${y}px) rotate(${Math.atan2(dy, dx)}rad)`;
      }
      placed.push({ left: at, top: down, w, h });
      item.el.style.transform = `translate(${at}px, ${down}px)`;
      item.at = [at, down];
    }
  }
}

// ------------------------------------------------------------------ solid arrows

const UP = new T.Vector3(0, 1, 0);

/** Ink with just enough shade to read as round. `rim` is a second surface, a little larger and
 *  seen from inside, that parts the arrow from what is behind it. */
export function arrowMaterial(rim = false) {
  return new T.ShaderMaterial({
    side: rim ? T.BackSide : T.FrontSide,
    transparent: true,
    uniforms: { colour: { value: new T.Color() }, opacity: { value: 1 }, shade: { value: rim ? 0 : 0.3 } },
    vertexShader: `varying vec3 vNormal;
      void main() { vNormal = normalize(normalMatrix * normal);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `varying vec3 vNormal; uniform vec3 colour; uniform float opacity; uniform float shade;
      void main() {
        float facing = clamp(dot(normalize(vNormal), normalize(vec3(-0.35, 0.6, 0.72))), 0.0, 1.0);
        gl_FragColor = vec4(colour * (1.0 - shade + shade * facing), opacity);
      }`,
  });
}

let shapes; // a rod and a point, each one unit long along y and of radius 1
function unit() {
  shapes ??= {
    rod: new T.CylinderGeometry(1, 1, 1, 16).translate(0, 0.5, 0),
    point: new T.ConeGeometry(1, 1, 24).translate(0, 0.5, 0),
  };
  return shapes;
}

/** Lay a rod or point from `from` along `direction` (unit), `long` and `wide` mm. */
function lay(mesh, from, direction, long, wide) {
  mesh.position.copy(from);
  mesh.quaternion.setFromUnitVectors(UP, direction);
  mesh.scale.set(wide, long, wide);
}

/** A straight force arrow. An open one, for the force at a joint, has a head of two strokes. */
export class Arrow {
  constructor(open, ink, rim) {
    const { rod, point } = unit();
    this.open = open;
    this.group = new T.Group();
    const part = (shape, material, order) => {
      const mesh = new T.Mesh(shape, material);
      mesh.renderOrder = order;
      mesh.frustumCulled = false;
      this.group.add(mesh);
      return mesh;
    };
    const heads = open ? [rod, rod] : [point];
    this.ink = [part(rod, ink, 2), ...heads.map((shape) => part(shape, ink, 2))];
    this.rim = [part(rod, rim, 1), ...heads.map((shape) => part(shape, rim, 1))];
  }

  material(ink, rim) {
    for (const m of this.ink) m.material = ink;
    for (const m of this.rim) m.material = rim;
  }

  /** `px` is the length of one screen pixel here, `eye` the direction towards the camera. */
  set(from, to, px, eye) {
    const direction = to.clone().sub(from);
    const long = direction.length();
    this.group.visible = long > 4 * px;
    if (!this.group.visible) return;
    direction.divideScalar(long);
    const head = Math.min((this.open ? 10 : 15) * px, long * 0.55);
    const thin = (this.open ? 1.05 : 1.8) * px;
    const rim = 1.3 * px;
    const stop = this.open ? long : long - head * 0.9;
    lay(this.ink[0], from, direction, stop, thin);
    lay(this.rim[0], from.clone().addScaledVector(direction, -rim), direction, stop + rim, thin + rim);
    if (!this.open) {
      const base = to.clone().addScaledVector(direction, -head);
      lay(this.ink[1], base, direction, head, head * 0.36);
      lay(this.rim[1], base.clone().addScaledVector(direction, -rim), direction, head + 3 * rim, head * 0.36 + 1.4 * rim);
      return;
    }
    const side = new T.Vector3().crossVectors(direction, eye).normalize();
    for (const [i, turn] of [[1, 1], [2, -1]]) {
      const wing = direction.clone().multiplyScalar(-0.88).addScaledVector(side, 0.47 * turn).normalize();
      lay(this.ink[i], to, wing, head, thin);
      lay(this.rim[i], to, wing, head + rim, thin + rim);
    }
  }
}

/** The curved arrow of the drive's torque, along points that are redrawn as it moves. */
export class Sweep {
  constructor(ink, rim) {
    const { point } = unit();
    this.group = new T.Group();
    const make = (shape, material, order) => {
      const mesh = new T.Mesh(shape, material);
      mesh.renderOrder = order;
      mesh.frustumCulled = false;
      this.group.add(mesh);
      return mesh;
    };
    this.tube = [make(new T.BufferGeometry(), ink, 2), make(new T.BufferGeometry(), rim, 1)];
    this.head = [make(point, ink, 2), make(point, rim, 1)];
  }

  set(points, px) {
    this.group.visible = points.length > 2;
    if (!this.group.visible) return;
    const curve = new T.CatmullRomCurve3(points);
    const [thin, rim, head] = [1.5 * px, 1.3 * px, 13 * px];
    [thin, thin + rim].forEach((radius, i) => {
      this.tube[i].geometry.dispose();
      this.tube[i].geometry = new T.TubeGeometry(curve, 48, radius, 10);
    });
    const tip = points.at(-1);
    const along = curve.getTangent(1).normalize();
    lay(this.head[0], tip.clone().addScaledVector(along, -head * 0.3), along, head, head * 0.36);
    lay(this.head[1], tip.clone().addScaledVector(along, -head * 0.3 - rim), along, head + 3 * rim, head * 0.36 + 1.4 * rim);
  }
}

// ------------------------------------------------------------------ the exploded view

/** Where each part goes when the design is taken apart: along the axis of the joint that holds
 *  it, away from the ground part, far enough to stand clear of all the parts placed before it.
 *  `boxes` maps part names to {min: [x, y, z], max} at rest, `joints` are {parent, child, pos,
 *  axis}. Returns Map(name -> [x, y, z]) in mm; the ground part is not moved. */
export function explodeShifts(boxes, joints, gap) {
  const held = new Set(joints.filter((j) => j.parent !== "world" && !j.closure).map((j) => j.child));
  const fixed = joints.find((j) => j.parent === "world" && boxes.has(j.child))?.child;
  const ground = fixed ?? [...boxes.keys()].find((name) => !held.has(name)) ?? boxes.keys().next().value;
  const shifts = new Map(ground === undefined ? [] : [[ground, [0, 0, 0]]]);
  const placed = boxes.has(ground) ? [boxes.get(ground)] : [];
  const moved = (box, by) => ({ min: box.min.map((x, k) => x + by[k]), max: box.max.map((x, k) => x + by[k]) });
  // Those held by a part already placed come next, level by level.
  for (let more = true; more;) {
    more = false;
    const level = joints.filter((j) => !j.closure && shifts.has(j.parent) && boxes.has(j.child) && !shifts.has(j.child));
    for (const { parent, child, pos, axis } of level) {
      if (shifts.has(child)) continue;
      const carried = shifts.get(parent);
      const box = moved(boxes.get(child), carried);
      const centre = boxes.get(child).min.map((x, k) => (x + boxes.get(child).max[k]) / 2);
      const lean = axis.reduce((sum, a, k) => sum + a * (centre[k] - pos[k]), 0);
      const best = [1, -1]
        .map((sign) => {
          const way = axis.map((a) => a * sign);
          const far = clearance(box, way, placed, gap);
          // Down into the floor, or back through its own joint, is worth a longer way.
          const cost = far * (way[2] < -0.5 ? 1.8 : 1) * (lean * sign < -gap ? 1.25 : 1) * (way[2] > 0.5 ? 0.9 : 1);
          return { way, far, cost };
        })
        .sort((a, b) => a.cost - b.cost)[0];
      const shift = carried.map((x, k) => x + best.way[k] * best.far);
      shifts.set(child, shift);
      placed.push(moved(boxes.get(child), shift));
      more = true;
    }
  }
  return shifts;
}

/** How far a box has to go along `way` to keep `gap` from every other, and at least 1.5 gaps. */
function clearance(box, way, others, gap) {
  let far = gap * 1.5;
  for (let pass = 0; pass <= others.length; pass++) {
    let next = far;
    for (const other of others) {
      const apart = [0, 1, 2].some((k) =>
        box.min[k] + way[k] * far >= other.max[k] + gap - 1e-6 || box.max[k] + way[k] * far <= other.min[k] - gap + 1e-6);
      if (apart) continue;
      const out = [0, 1, 2]
        .filter((k) => Math.abs(way[k]) > 1e-3)
        .map((k) => (way[k] > 0 ? other.max[k] + gap - box.min[k] : other.min[k] - gap - box.max[k]) / way[k]);
      next = Math.max(next, Math.min(...out));
    }
    if (next === far) break;
    far = next;
  }
  return far;
}
