// Taking a design apart in the order of its assembly, backwards: what went on last comes off
// first. Where each part ends up is marks.js's explodeShifts; here is when it goes there.
// Copies of one part go together. No page needed.

const family = (name) => name.replace(/\[\d+\]$/, "");
const smooth = (t) => t * t * (3 - 2 * t);
const clamp = (t) => Math.min(1, Math.max(0, t));

/** From `shifts`, Map(name -> [x, y, z]) in the order of assembly, and the joints: what each
 *  part moves against what holds it, and between which places of the slider it moves. */
export function stagesOf(shifts, joints) {
  const parts = new Map();
  for (const [name, by] of shifts) {
    const parent = joints.find((j) => !j.closure && j.child === name && parts.has(j.parent))?.parent ?? null;
    const held = parent === null ? [0, 0, 0] : shifts.get(parent);
    parts.set(name, { parent, own: by.map((x, k) => x - held[k]), from: 0, to: 1 });
  }
  const moving = [...parts].filter(([, p]) => p.own.some((x) => Math.abs(x) > 1e-9));
  const groups = [...new Set(moving.map(([name]) => family(name)))].reverse();
  for (const [name, part] of moving) {
    const turn = groups.indexOf(family(name));
    part.from = turn / (groups.length + 1);
    part.to = (turn + 2) / (groups.length + 1);
  }
  return parts;
}

/** Where a part is, as [x, y, z] from its place, with the design `t` of the way apart. */
export function shiftAt(stages, name, t) {
  const sum = [0, 0, 0];
  for (let part = stages.get(name); part; part = stages.get(part.parent)) {
    const share = smooth(clamp((t - part.from) / (part.to - part.from)));
    for (let k = 0; k < 3; k++) sum[k] += part.own[k] * share;
  }
  return sum;
}

/** How far apart the design is at `s`, from 0 to 1, through a film that can run round. */
export const openAt = (s) => clamp(s < 0.54 ? (s - 0.06) / 0.42 : (0.96 - s) / 0.34);
