// Marks drawn over the parts: force arrows, the drive's torque arc, joint symbols and labels.
// The marks are painted flat, at one width on screen, and stay visible over any part.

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
    for (const [colour, wide] of [[this.rim, width + 2.5], [ink, width]]) {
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

  /** A straight arrow. Its head never takes more than half of it. */
  arrow(from, to, { open = false, width = 2 } = {}) {
    const long = Math.hypot(to[0] - from[0], to[1] - from[1]);
    if (long < 4) return;
    const size = Math.min(11, long * 0.5);
    // A solid head hides the end of the shaft, so the shaft stops inside it.
    const k = open ? 0 : (size * 0.7) / long;
    this.line([from, [to[0] + (from[0] - to[0]) * k, to[1] + (from[1] - to[1]) * k]], width);
    this.head(from, to, size, { open, width });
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
      const look = `${item.el.className} ${item.el.textContent}`;
      if (item.look !== look) {
        item.look = look;
        item.width = item.el.offsetWidth;
      }
      const w = item.width;
      const h = 26;
      let [left, top] = [x + item.lift[0], y + item.lift[1] - h / 2];
      if (item.clear) [left, top] = [x - w / 2, Math.max(4, Math.min(ceiling - h - 14, y - 60))];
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
