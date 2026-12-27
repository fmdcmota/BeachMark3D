// Marks drawn over the parts: force arrows, the drive's torque arc, joint symbols and labels.

import * as T from "./vendor/three.js";

const Z = new T.Vector3(0, 0, 1);
const SHAFT = new T.CylinderGeometry(1, 1, 1, 14).rotateX(Math.PI / 2).translate(0, 0, 0.5);
const HEAD = new T.ConeGeometry(1, 1, 18).rotateX(Math.PI / 2).translate(0, 0, 0.5);

function ink(color, opacity = 1) {
  return new T.MeshBasicMaterial({
    color, opacity, transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
  });
}

/** An arrow from a point, whose length and direction change every frame. */
export class Arrow extends T.Group {
  constructor(color) {
    super();
    this.shaft = new T.Mesh(SHAFT, ink(color, 0.92));
    this.tip = new T.Mesh(HEAD, ink(color, 0.92));
    this.add(this.shaft, this.tip);
    this.renderOrder = 20;
    this.shaft.renderOrder = this.tip.renderOrder = 20;
  }

  /** `length` and `thick` in mm. `into` ends the arrow at the point instead of starting there. */
  point(at, direction, length, thick, into = false) {
    this.visible = length > thick;
    if (!this.visible) return;
    const head = Math.min(thick * 7, length * 0.55);
    this.quaternion.setFromUnitVectors(Z, direction);
    this.position.copy(at);
    if (into) this.position.addScaledVector(direction, -length);
    this.shaft.scale.set(thick, thick, length - head);
    this.tip.scale.set(thick * 2.7, thick * 2.7, head);
    this.tip.position.z = length - head;
  }
}

/** A curved arrow about a joint's axis, as long as the torque is large. */
export class Turn extends T.Group {
  constructor(color, radius) {
    super();
    const steps = 96;
    this.steps = steps;
    this.radius = radius;
    this.ring = new T.Mesh(arcGeometry(radius, radius * 0.035, 5, steps), ink(color, 0.92));
    this.tip = new T.Mesh(HEAD, ink(color, 0.92));
    this.tip.scale.set(radius * 0.11, radius * 0.11, radius * 0.27);
    this.add(this.ring, this.tip);
    this.ring.renderOrder = this.tip.renderOrder = 20;
  }

  /** `share` of the full arc, from -1 to 1. */
  set(share) {
    const size = Math.min(1, Math.abs(share));
    this.visible = size > 0.02;
    const end = 5 * size;
    this.scale.set(1, share < 0 ? -1 : 1, 1);
    this.ring.geometry.setDrawRange(0, Math.ceil(this.steps * size) * 6 * 8);
    this.tip.position.set(this.radius * Math.cos(end), this.radius * Math.sin(end), 0);
    this.tip.quaternion.setFromUnitVectors(Z, new T.Vector3(-Math.sin(end), Math.cos(end), 0));
  }
}

/** Part of a torus, with its indices running along the arc so that it can be cut short. */
function arcGeometry(radius, tube, arc, steps, sides = 8) {
  const points = [];
  const index = [];
  for (let i = 0; i <= steps; i++) {
    const a = (arc * i) / steps;
    for (let j = 0; j < sides; j++) {
      const b = (2 * Math.PI * j) / sides;
      const r = radius + tube * Math.cos(b);
      points.push(r * Math.cos(a), r * Math.sin(a), tube * Math.sin(b));
      if (i === steps) continue;
      const [p, q] = [i * sides + j, i * sides + ((j + 1) % sides)];
      index.push(p, q, p + sides, q, q + sides, p + sides);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.Float32BufferAttribute(points, 3));
  g.setIndex(index);
  return g;
}

/** The symbol of a joint: a ring that turns, an arrow pair that slides, or a dot. */
export function jointMark(kind, size) {
  const group = new T.Group();
  const add = (geometry, opacity = 0.9) => {
    const mesh = new T.Mesh(geometry, ink("#ffffff", opacity));
    mesh.renderOrder = 18;
    group.add(mesh);
    return mesh;
  };
  if (kind === "revolute" || kind === "cylindrical" || kind === "pin_slot") {
    add(new T.TorusGeometry(size, size * 0.055, 8, 56));
    add(new T.CylinderGeometry(size * 0.03, size * 0.03, size * 3.4, 8).rotateX(Math.PI / 2), 0.75);
  } else if (kind === "prismatic") {
    add(new T.CylinderGeometry(size * 0.05, size * 0.05, size * 2, 8).rotateX(Math.PI / 2));
    for (const way of [1, -1]) {
      const tip = add(new T.ConeGeometry(size * 0.2, size * 0.5, 16).rotateX((way * Math.PI) / 2));
      tip.position.z = way * size * 1.2;
    }
  } else if (kind === "ball") {
    add(new T.SphereGeometry(size * 0.35, 20, 14), 0.8);
  } else {
    add(new T.BoxGeometry(size * 0.35, size * 0.35, size * 0.35), 0.6);
  }
  const target = new T.Mesh(new T.SphereGeometry(size * 1.15, 10, 8), ink("#ffffff", 0));
  target.visible = false; // seen by the picker only
  group.add(target);
  group.userData.target = target;
  return group;
}

/** HTML labels that stay beside points of the model. */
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

  /** `where(target)` writes the world position into a vector. */
  add(kind, el, where, { lift = [0, 0], leader = false, clear = false } = {}) {
    const item = { kind, el, where, lift, clear, width: 0, shown: true };
    if (leader) {
      item.line = document.createElement("div");
      item.line.className = "leader";
      this.root.append(item.line);
    }
    this.root.append(el);
    this.items.push(item);
    return item;
  }

  /** `ceiling` is the height, in px, above which labels that stand clear are put. */
  update(camera, width, height, ceiling) {
    const point = new T.Vector3();
    const placed = [];
    for (const item of this.items) {
      item.where(point);
      point.project(camera);
      const seen = item.shown && point.z < 1 && Math.abs(point.x) < 1.1 && Math.abs(point.y) < 1.1;
      item.el.style.display = seen ? "" : "none";
      if (item.line) item.line.style.display = seen ? "" : "none";
      if (!seen) continue;
      const x = ((point.x + 1) / 2) * width;
      const y = ((1 - point.y) / 2) * height;
      if (item.look !== item.el.className) {
        item.look = item.el.className;
        item.width = item.el.offsetWidth;
      }
      const w = item.width;
      const h = 26;
      let [left, top] = [x + item.lift[0], y + item.lift[1] - h / 2];
      if (item.clear) [left, top] = [x - w / 2, Math.max(64, Math.min(ceiling - h - 14, y - 60))];
      left = Math.min(Math.max(left, 6), width - w - 6);
      if (item.line) {
        // Push down past labels that are already there.
        for (const other of placed) {
          if (left < other.left + other.w + 6 && left + w + 6 > other.left && Math.abs(top - other.top) < h) {
            top = other.top + h;
          }
        }
        placed.push({ left, top, w });
        const [dx, dy] = [left + (item.clear ? w / 2 : 12) - x, top + (item.clear ? h : h / 2) - y];
        item.line.style.width = `${Math.hypot(dx, dy)}px`;
        item.line.style.transform = `translate(${x}px, ${y}px) rotate(${Math.atan2(dy, dx)}rad)`;
      }
      item.el.style.transform = `translate(${left}px, ${top}px)`;
    }
  }
}
