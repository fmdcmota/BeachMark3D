// The smallest gap between two parts over one cycle: "The rod passes 0.4 mm from the frame at 212
// degrees." Parts that are joined, held to each other or in mesh are meant to be close, and are
// left out. The distance is between the drawn facets, in mm.

import { post } from "./api.js";
import { driveOf, plan, poseAt, seen, travel, turn } from "./clash.js";
import { nearest, tree } from "./near.js";
import { cap, esc, nice } from "./text.js";

const STEPS = 360; // of the motion, so that poses between them are near enough
const WITHIN = 0.05; // mm: how much nearer than said two parts may come between two looks
const FAR = 25; // mm beyond which no gap is looked for
const AHEAD = 5; // mm beyond the smallest so far that a look measures, to know how far to skip
const MOST_LOOKS = 3000; // per pair
const COARSE = 6; // steps between the looks of the first pass

const placed = ({ pos, quat }) => {
  const [x, y, z] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map((v) => turn(quat, v));
  return { pos, rows: [0, 1, 2].map((k) => [x[k], y[k], z[k]]) };
};
const move = (pose, p) => turn(pose.quat, p).map((v, k) => v + pose.pos[k]);

/**
 * The search, a look at a time: an iterator that returns
 * {gap, a, b, step, from, to, touching: [[a, b]], rough} with `gap` null when nothing comes
 * within FAR. `parts` are {name, solid, track} and `pairs` [i, k, how] as `plan` gives them.
 */
export function* search({ parts, pairs }) {
  const trees = new Map();
  const treeOf = (i) => {
    if (!trees.has(i)) trees.set(i, tree({ verts: parts[i].solid.positions, tris: parts[i].solid.index }));
    return trees.get(i);
  };
  const result = { gap: null, touching: [], rough: false };
  let best = FAR;
  for (const [i, k, how] of pairs) {
    const [a, b] = [parts[i], parts[k]];
    if (how !== "free" || !a.track || !b.track) continue;
    const n = a.track.pos.length;
    const rel = (s) => seen(poseAt(a.track, s), poseAt(b.track, s));
    const boxes = { a: { box: boxOf(a.solid) }, b: { box: boxOf(b.solid) } };
    const speeds = Array.from({ length: n }, (_, step) => travel(boxes.a, boxes.b, rel, step, FAR));
    if (speeds.every((v) => v < 1e-3)) continue; // they keep their places: no gap of the motion
    const [one, other] = [treeOf(i), treeOf(k)];
    let found = null;
    let least = best;
    let looks = 0;
    let last = null; // the answer of the look before
    // A rough pass first: with a good figure in hand, the close search can skip most of the cycle.
    for (let step = 0; step < n; step += COARSE) {
      const near = nearest(one, other, placed(rel(step)), least + AHEAD, last);
      last = near;
      if (near.gap < least) [least, found] = [near.gap, { ...near, step }];
      if (near.gap <= 0) break;
      yield;
    }
    for (let s = 0; s < n - 1e-6;) {
      const near = nearest(one, other, placed(rel(s)), least + AHEAD, last);
      last = near;
      if (near.gap < least) [least, found] = [near.gap, { ...near, step: s }];
      if (least <= 0) break;
      // Neither part can come nearer than `least` before one has moved as far as they are clear.
      if (++looks >= MOST_LOOKS) result.rough = true;
      let left = Math.max(near.gap - least, looks >= MOST_LOOKS ? 1 : WITHIN);
      while (left > 1e-9 && s < n - 1e-6) {
        const step = Math.floor(s + 1e-6);
        const room = step + 1 - s;
        const by = speeds[step] * room <= left ? room : left / speeds[step];
        s = by === room ? step + 1 : s + by;
        left -= by * speeds[step];
      }
      yield;
    }
    if (!found) continue;
    if (found.gap <= 0) result.touching.push([a.name, b.name]);
    else {
      best = found.gap;
      const pose = poseAt(a.track, found.step);
      // The one that goes further is said to pass the other.
      const [passes, from] = goes(b) > goes(a) ? [b.name, a.name] : [a.name, b.name];
      Object.assign(result, { gap: found.gap, a: passes, b: from, step: found.step,
        from: move(pose, found.from), to: move(pose, found.to) });
    }
    yield;
  }
  return result;
}

/** How far a part gets in the motion, roughly. */
const goes = ({ track }) => track.pos.reduce((sum, p, i) => sum + Math.hypot(...p.map((v, k) => v - track.pos[0][k]),
  ...track.quat[i].map((v, k) => 10 * (v - track.quat[0][k]))), 0);

function boxOf({ positions }) {
  const min = [Infinity, Infinity, Infinity];
  const max = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < positions.length; i++) {
    min[i % 3] = Math.min(min[i % 3], positions[i]);
    max[i % 3] = Math.max(max[i % 3], positions[i]);
  }
  return { min, max };
}

/** The finding in words. `at` is the driven value with its unit, "deg" or "mm". */
export function words({ gap, a, b }, at, unit) {
  if (gap === null) return `No two parts that move past each other come within ${FAR} mm.`;
  const far = gap < 10 ? gap.toFixed(gap < 0.095 ? 2 : 1) : gap.toFixed(0);
  const when = unit === "deg" ? `${Math.round(((at % 360) + 360) % 360)} degrees` : `${at.toFixed(1)} mm of travel`;
  return `${cap(nice(a))} passes ${far} mm from ${nice(b)} at ${when}.`;
}

export function mountGap(app, viewer, root) {
  const card = document.createElement("div");
  card.className = "gap-card";
  card.setAttribute("role", "status");
  card.hidden = true;
  root.append(card);
  let job = 0;
  let found = null; // {result, share, text}

  const line = (pen, onScreen) => {
    if (!found?.result.from || Math.abs(app.clock.t - found.share) > 0.004) return;
    const [p, q] = [found.result.from, found.result.to].map((at) => onScreen(new viewer.centre.constructor(...at)));
    if (!p || !q) return;
    pen.ink = viewer.stage.ink;
    pen.line([p, q], 2.4);
    for (const [x, y] of [p, q]) {
      pen.line([[x - 3, y - 3], [x + 3, y + 3]], 1.6);
      pen.line([[x - 3, y + 3], [x + 3, y - 3]], 1.6);
    }
  };

  const close = () => {
    job += 1;
    found = null;
    card.hidden = true;
    viewer.painters.delete(line);
    viewer.invalidate();
  };
  const show = (html) => {
    card.innerHTML = `${html}<button type="button" class="btn plain" data-close>${found ? "Close" : "Stop"}</button>`;
    card.hidden = false;
  };
  const go = () => app.clock.set({ mode: "cycle", playing: false, t: found.share });
  card.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) close();
    else if (e.target.closest("[data-go]")) go();
  });
  for (const event of ["loadcase", "solids"]) app.on(event, close);
  app.on("design", close);

  async function look() {
    close();
    const mine = job;
    const { design, files, main, params, loadcase } = app.state;
    const drive = driveOf(design, loadcase);
    if (!drive) return app.say("Choose the driven joint first: nothing moves yet");
    show("<span>Looking for the smallest gap</span>");
    try {
      const { motion } = await post("move", { files, main, params, loadcase, drive, steps: STEPS });
      if (mine !== job) return;
      const { parts, pairs, untested } = plan(design, app.solids);
      for (const part of parts) part.track = motion.bodies[part.name];
      const going = search({ parts, pairs });
      let next = going.next();
      while (!next.done) {
        const until = performance.now() + 30;
        while (!next.done && performance.now() < until) next = going.next();
        await new Promise((resolve) => setTimeout(resolve));
        if (mine !== job) return;
      }
      const result = next.value;
      const values = motion.drive.value;
      const at = result.gap === null ? 0 : values[Math.floor(result.step) % values.length];
      // Steps of the motion are the middles of equal times, see the viewer.
      const share = result.gap === null ? 0 : ((result.step + 0.5) / values.length) % 1;
      found = { result, share };
      const rest = [
        result.touching.length && `Not counted, as they touch or run into each other: ${
          result.touching.map(([a, b]) => `${nice(a)} and ${nice(b)}`).join(", ")}.`,
        untested.length && `Not looked at: ${untested.map((u) => nice(u.part)).join(", ")}.`,
        result.rough && `Looked at coarsely: it may come nearer between two looks.`,
        "Measured between the flat facets that round faces are drawn with. Joined parts and gear teeth are left out.",
      ].filter(Boolean);
      show(`<span><strong>${esc(words(result, at, motion.drive.unit))}</strong> <span class="quiet small">${
        esc(rest.join(" "))}</span></span>${result.gap === null ? "" : '<button type="button" class="btn" data-go>Show it</button>'}`);
      if (result.gap !== null) {
        viewer.painters.add(line);
        go();
        viewer.invalidate();
      }
    } catch (error) {
      if (mine !== job) return;
      close();
      app.say(`The smallest gap could not be worked out: ${error.message}`);
    }
  }
  app.provide("gap", look);
}
