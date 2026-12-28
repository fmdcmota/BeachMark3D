import assert from "node:assert/strict";
import { test } from "node:test";

import { compose, fitScales, scaleName, size } from "../../src/beachmark3d/web/static/sheet.js";

/** A box of `dims` at `at`, with its triangles turned outwards and its 12 edges. */
function box([a, b, c], [dx, dy, dz] = [0, 0, 0]) {
  const corner = (i) => [(i & 1 ? a : 0) + dx, (i & 2 ? b : 0) + dy, (i & 4 ? c : 0) + dz];
  const positions = Float64Array.from([...Array(8).keys()].flatMap(corner));
  const index = [0, 2, 1, 1, 2, 3, 4, 5, 6, 5, 7, 6, 0, 1, 4, 1, 5, 4, 2, 6, 3, 3, 6, 7, 0, 4, 2, 2, 4, 6, 1, 3, 5, 3, 7, 5];
  const edges = [];
  for (let i = 0; i < 8; i++) for (const bit of [1, 2, 4]) if (!(i & bit)) edges.push(...corner(i), ...corner(i | bit));
  return { positions, index, edges: Float64Array.from(edges), away: [0, 0, 0] };
}

const data = {
  name: "Two <blocks>",
  parts: [{ name: "base", ...box([60, 40, 10]) }, { name: "post", ...box([10, 12, 35.5], [5, 5, 10]), away: [0, 0, 20] }],
  lines: [{ name: "Base", count: 1, material: "pla", bodies: ["base"] }, { name: "Post", count: 1, material: null, bodies: ["post"] }],
  missing: ["lid"],
};

/** The box round the seen lines of a view, in mm of paper, and its stated scale. */
function view(svg, key) {
  const [, scale, path] = new RegExp(`data-view="${key}" data-scale="([\\d.]+)"><path class="seen" d="([^"]+)"`).exec(svg);
  const at = [...path.matchAll(/[ML]([\d.]+) ([\d.]+)/g)].map((m) => [Number(m[1]), Number(m[2])]);
  const span = (k) => [Math.min(...at.map((p) => p[k])), Math.max(...at.map((p) => p[k]))];
  return { scale: Number(scale), x: span(0), y: span(1) };
}

test("the sizes written are the solid's, and the views are true to the scale stated", () => {
  const { svg, scale, sizes } = compose(data);
  assert.deepEqual(sizes, { x: 60, y: 40, z: 45.5 });
  for (const words of ["60", "40", "45.5"]) assert.match(svg, new RegExp(`class="size"[^>]*>${words}<`));
  assert.ok(svg.includes(`Scale ${scaleName(scale)}<`));
  for (const [key, wide, tall] of [["front", 60, 45.5], ["top", 60, 40], ["side", 40, 45.5]]) {
    const v = view(svg, key);
    assert.ok(Math.abs(v.x[1] - v.x[0] - wide * v.scale) < 0.1, `${key} width`);
    assert.ok(Math.abs(v.y[1] - v.y[0] - tall * v.scale) < 0.1, `${key} height`);
  }
});

test("third angle puts the top view above the front one, first angle below, both in line", () => {
  for (const angle of ["third", "first"]) {
    const { svg } = compose(data, { angle });
    const [front, top, side] = ["front", "top", "side"].map((key) => view(svg, key));
    assert.equal(top.y[0] < front.y[0], angle === "third");
    assert.ok(side.x[0] > front.x[1]);
    assert.ok(Math.abs(top.x[0] - front.x[0]) < 0.1 && Math.abs(side.y[0] - front.y[0]) < 0.1);
    assert.ok(svg.includes(angle === "third" ? "Third angle" : "First angle"));
  }
});

test("the paper is as chosen, with a balloon for each line and what is not drawn named", () => {
  const { svg } = compose(data, { paper: "A3", upright: true, exploded: true });
  assert.match(svg, /width="297mm" height="420mm"/);
  assert.deepEqual([...svg.matchAll(/data-balloon="(\d+)"/g)].map((m) => m[1]), ["1", "2"]);
  const words = [...svg.matchAll(/<text [^>]*>([^<]*)</g)].map((m) => m[1]).join(" ");
  assert.ok(words.includes("Not drawn, for want of a shape: lid."));
  assert.ok(svg.includes("Two &lt;blocks&gt;") && svg.includes("Exploded"));
});

test("a standard scale is taken, and none where nothing fits", () => {
  const of = (width, height) => ({ front: { width, height }, top: { width, height }, side: { width, height }, iso: { width, height } });
  assert.equal(fitScales(of(50, 50), 280, 190).s, 1);
  assert.equal(fitScales(of(20000, 20000), 280, 190), null);
  assert.equal(size(8.4000001), "8.4");
});
