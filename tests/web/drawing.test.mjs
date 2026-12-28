import assert from "node:assert/strict";
import { test } from "node:test";

import { anchors, balloonPlaces, circles, extent, jointCircles, paint, project, VIEWS } from "../../src/beachmark3d/web/static/drawing.js";

/** A box from [0, 0, 0] to `size`, moved by `at`: its triangles turned outwards, and its 12 edges. */
export function box([a, b, c], [dx, dy, dz] = [0, 0, 0]) {
  const corner = (i) => [(i & 1 ? a : 0) + dx, (i & 2 ? b : 0) + dy, (i & 4 ? c : 0) + dz];
  const positions = Float64Array.from([...Array(8).keys()].flatMap(corner));
  const index = [0, 2, 1, 1, 2, 3, 4, 5, 6, 5, 7, 6, 0, 1, 4, 1, 5, 4, 2, 6, 3, 3, 6, 7, 0, 4, 2, 2, 4, 6, 1, 3, 5, 3, 7, 5];
  const edges = [];
  for (let i = 0; i < 8; i++) for (const bit of [1, 2, 4]) if (!(i & bit)) edges.push(...corner(i), ...corner(i | bit));
  return { positions, index, edges };
}

const total = (lines) => lines.reduce((sum, [x1, y1, x2, y2]) => sum + Math.hypot(x2 - x1, y2 - y1), 0);

test("the size of a view is the size of the solid", () => {
  const parts = [box([30, 20, 10]), box([5, 5, 40], [30, 0, 0])];
  assert.deepEqual([extent(parts, VIEWS.front).width, extent(parts, VIEWS.front).height], [35, 40]);
  assert.deepEqual([extent(parts, VIEWS.top).width, extent(parts, VIEWS.top).height], [35, 20]);
  assert.deepEqual([extent(parts, VIEWS.left).width, extent(parts, VIEWS.left).height], [20, 40]);
});

test("a box seen from the front is its four edges, and what is behind it is left out", () => {
  const front = project([box([30, 5, 20])], VIEWS.front, 8);
  assert.ok(Math.abs(total(front.lines) - 100) < 1);
  // A smaller box behind it adds nothing; one beside it adds its outline.
  const hidden = project([box([30, 5, 20]), box([10, 5, 8], [10, 10, 6])], VIEWS.front, 8);
  assert.ok(Math.abs(total(hidden.lines) - 100) < 1, `${total(hidden.lines)}`);
  const beside = project([box([30, 5, 20]), box([10, 5, 8], [40, 10, 0])], VIEWS.front, 8);
  assert.ok(Math.abs(total(beside.lines) - 136) < 1);
});

test("a balloon points where its part is seen, and nowhere for a part that is covered", () => {
  const square = (x0, y0, x1, y1, d) => ({ points: [x0, y0, d, x1, y0, d, x1, y1, d, x0, y1, d], index: [0, 1, 2, 0, 2, 3] });
  const picture = paint([square(0, 0, 40, 40, 5), square(10, 10, 30, 30, 1), square(12, 12, 20, 20, 9)], 40, 40);
  const [back, middle, covered] = anchors(picture, [[0], [1], [2]]);
  assert.ok(back[0] < 10 || back[0] > 30 || back[1] < 10 || back[1] > 30);
  assert.ok(Math.abs(middle[0] - 20) <= 1 && Math.abs(middle[1] - 20) <= 1);
  assert.equal(covered, null);
});

const crossing = (a, b, c, d) => {
  const side = (p, q, r) => Math.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]));
  return side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0;
};

test("no two leaders cross, and every balloon stands outside the drawing on its own", () => {
  let seed = 1;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  for (let round = 0; round < 30; round++) {
    const points = Array.from({ length: 2 + (round % 25) }, () => [100 + 300 * random(), 100 + 200 * random()]);
    const places = balloonPlaces(points, { x: 100, y: 100, w: 300, h: 200 }, 10);
    places.forEach((p, i) => {
      assert.ok(p[0] < 100 || p[0] > 400 || p[1] < 100 || p[1] > 300);
      for (let j = 0; j < i; j++) {
        assert.ok(Math.hypot(p[0] - places[j][0], p[1] - places[j][1]) >= 20);
        assert.ok(!crossing(points[i], p, points[j], places[j]), `round ${round}`);
      }
    });
  }
});

/** The sharp edges of a round hole or pin of diameter `d` along Z, at `centre`, in 48 steps. */
export function ring(d, [x, y, z]) {
  const at = (i) => [x + (d / 2) * Math.cos((i * Math.PI) / 24), y + (d / 2) * Math.sin((i * Math.PI) / 24), z];
  return [...Array(48).keys()].flatMap((i) => [...at(i), ...at(i + 1)]);
}

test("a circle of edges gives its diameter, and a square does not pass for one", () => {
  const [found, none] = circles([...ring(8.4, [5, 5, 3]), ...box([10, 10, 10]).edges]);
  assert.ok(Math.abs(found.d - 8.4) < 1e-9);
  assert.equal(none, undefined);
});

test("a joint takes the circles on its axis that are near its size", () => {
  const parts = [{ name: "bush", edges: [...ring(8.4, [0, 0, 0]), ...ring(30, [0, 0, 0])] },
    { name: "pin", edges: [...ring(8, [0, 0, 5]), ...ring(4, [20, 0, 0])] }];
  const joint = { name: "hinge", parent: "bush", child: "pin", pos: [0, 0, 1], axis: [0, 0, 1], d: 8 };
  assert.deepEqual(jointCircles(parts, [joint]).map((c) => [c.part, Number(c.d.toFixed(2))]), [["bush", 8.4], ["pin", 8]]);
});
