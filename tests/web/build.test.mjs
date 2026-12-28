import assert from "node:assert/strict";
import { test } from "node:test";

import {
  copy, drawnHere, empty, freeName, length, meshSnap, remove, setLength, snap,
} from "../../src/beachmark3d/web/static/build.js";

const plan = () => ({
  ...empty(),
  points: {
    A: { x: 0, y: 0, fixed: true },
    B: { x: 3, y: 4, fixed: false },
    C: { x: 10, y: 4, fixed: false },
  },
  links: [{ id: "1", points: ["A", "B"] }, { id: "2", points: ["B", "C"] }],
  slides: [{ id: "1", point: "C", on: null, angle: 0 }],
  drive: { link: "1" },
  loads: [{ point: "C", force: 5, direction: "against" }],
});

test("points are named in turn and snap to the grid", () => {
  assert.equal(freeName({}), "A");
  assert.equal(freeName({ A: 1, B: 1 }), "C");
  assert.equal(snap(7.4, 5), 5);
  assert.equal(snap(-0.1, 5), 0);
});

test("a typed length moves the free end along the link", () => {
  const p = plan();
  setLength(p, p.links[0], 10);
  assert.equal(length(p, "A", "B"), 10);
  assert.deepEqual([p.points.B.x, p.points.B.y], [6, 8]);
  assert.deepEqual([p.points.A.x, p.points.A.y], [0, 0]);
});

test("deleting a link takes what hung on it alone", () => {
  const p = plan();
  remove(p, { kind: "link", id: "2" });
  assert.deepEqual(Object.keys(p.points), ["A", "B", "C"]); // C still slides
  remove(p, { kind: "point", id: "C" });
  assert.deepEqual([p.slides.length, p.loads.length], [0, 0]);
  remove(p, { kind: "link", id: "1" });
  assert.deepEqual(p.drive, {});
  assert.deepEqual(Object.keys(p.points), ["A"]); // a pivot stays
});

test("a copy of a link has its own points", () => {
  const p = plan();
  const made = copy(p, { kind: "link", id: "1" }, 5);
  assert.deepEqual(made, { kind: "link", id: "3" });
  assert.deepEqual(p.links[2].points, ["D", "E"]);
  assert.equal(length(p, "D", "E"), 5);
});

test("a gear near another snaps to where their teeth mesh", () => {
  const p = { ...empty(), points: { A: { x: 0, y: 0, fixed: true } }, gears: [{ id: "1", point: "A", teeth: 20, module: 1.5 }] };
  assert.deepEqual(meshSnap(p, { x: 48, y: 0 }, 40, 1.5), { x: 45, y: 0 });
  assert.deepEqual(meshSnap(p, { x: 90, y: 0 }, 40, 1.5), { x: 90, y: 0 });
  assert.deepEqual(meshSnap(p, { x: 48, y: 0 }, 40, 2), { x: 48, y: 0 });
});

test("only an assembly drawn here can be changed here", () => {
  const app = (text) => ({ state: { main: "main.asm.txt", files: { "main.asm.txt": text } } });
  assert.equal(drawnHere(app("partdown 3\n// built-here: {}\n")), true);
  assert.equal(drawnHere(app("partdown 3\n")), false);
});
