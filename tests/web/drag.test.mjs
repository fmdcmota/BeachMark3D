// Dragging a mechanism along its motion, and naming what nothing moves.
//   node --test tests/web/drag.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { looseWords, moves, nearestPhase, openWords, reachOf, unheld } from "../../src/beachmark3d/web/static/drag.js";

// A four-bar: ground 60, crank 20, coupler 50, rocker 40 mm. Seen square on, 1 px to 0.1 mm.
const STEPS = 64;
const [G, A, B, C] = [60, 20, 50, 40];
const cycle = Array.from({ length: STEPS }, (_, i) => {
  const q = (2 * Math.PI * (i + 0.5)) / STEPS;
  const pin = [A * Math.cos(q), A * Math.sin(q)];
  // The far hole: B from the crank pin and C from the rocker's pivot at (G, 0), the upper one.
  const d = Math.hypot(G - pin[0], pin[1]);
  const along = (B * B - C * C + d * d) / (2 * d);
  const off = Math.sqrt(B * B - along * along);
  const way = [(G - pin[0]) / d, -pin[1] / d];
  const far = [pin[0] + along * way[0] - off * way[1], pin[1] + along * way[1] + off * way[0]];
  return { q, pin, far, rocker: Math.atan2(far[1], far[0] - G) * (180 / Math.PI) };
});
const screen = (p) => [10 * p[0], -10 * p[1]];
const angle = (phase) => phase * 360;

test("the tip of the crank goes to the pointer, at most a sixth of a turn at a time", () => {
  const path = cycle.map((s) => screen(s.pin));
  const to = screen([10, 25]); // nearest is atan2(25, 10) = 68.2 degrees
  const first = nearestPhase(path, to, 0, reachOf(STEPS));
  assert.ok(Math.abs(angle(first) - 60) < 3, `${angle(first)}`);
  const second = nearestPhase(path, to, first, reachOf(STEPS));
  assert.ok(Math.abs(angle(second) - 68.2) < 1, `${angle(second)}`);
});

test("the rocker stops at its two ends, and a pointer beyond them changes nothing", () => {
  const path = cycle.map((s) => screen(s.far));
  const pull = (x, y, from) => {
    let at = from;
    for (let i = 0; i < 12; i++) at = nearestPhase(path, screen([x, y]), at, reachOf(STEPS));
    return at;
  };
  const rocker = (phase) => {
    const x = phase * STEPS - 0.5;
    const i = Math.floor(x + STEPS) % STEPS;
    const [a, b] = [cycle[i], cycle[(i + 1) % STEPS]];
    return a.rocker + (x - Math.floor(x)) * (b.rocker - a.rocker);
  };
  // 180 - acos((60² + 40² - 70²) / (2 x 60 x 40)) from the ground line, and the same with 30 for 70.
  const inner = 180 - Math.acos((G * G + C * C - 70 * 70) / (2 * G * C)) * (180 / Math.PI);
  const outer = 180 - Math.acos((G * G + C * C - 30 * 30) / (2 * G * C)) * (180 / Math.PI);
  assert.ok(Math.abs(inner - 93.6) < 0.1 && Math.abs(outer - 153.6) < 0.1);
  const lowPoint = [G + 200 * Math.cos(inner / 57.2958), 200 * Math.sin(inner / 57.2958)];
  const highPoint = [G + 40 * Math.cos((outer + 20) / 57.2958), 40 * Math.sin((outer + 20) / 57.2958)];
  const low = pull(...lowPoint, 0.1);
  assert.ok(Math.abs(rocker(low) - Math.min(...cycle.map((s) => s.rocker))) < 0.5, `${rocker(low)}`);
  const high = pull(...highPoint, 0.5);
  assert.ok(Math.abs(rocker(high) - outer) < 0.5, `${rocker(high)}`);
  assert.ok(Math.abs(pull(...highPoint, high) - high) < 1e-9);
});

test("what nothing moves is found and named", () => {
  const design = {
    bodies: ["frame", "crank", "pin_1", "coupler"].map((name) => ({ name })),
    joints: [{ parent: "world", child: "frame" }, { parent: "frame", child: "crank" }, { parent: "pin_1", child: "coupler" }],
  };
  assert.deepEqual(unheld(design), ["pin_1", "coupler"]);
  assert.equal(looseWords(["pin_1", "coupler"]), "Pin 1 and coupler are not moved by anything.");
  assert.equal(openWords(1), "1 question about a joint is open.");
  const still = { pos: [[0, 0, 0], [0, 0, 0]], quat: [[0, 0, 0, 1], [0, 0, 0, 1]] };
  assert.equal(moves(still), false);
  assert.equal(moves({ ...still, pos: [[0, 0, 0], [1, 0, 0]] }), true);
});
