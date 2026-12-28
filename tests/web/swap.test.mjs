// A file in place of a drawn part: node --test tests/web

import test from "node:test";
import assert from "node:assert/strict";
import { doubts } from "../../src/beachmark3d/web/static/swap.js";

const solid = (min, max, watertight = true) => ({ watertight, bounds: { min, max } });
const plate = solid([0, 0, 0], [80, 40, 5]);

test("a file that is the part, printed a little differently, is not asked about", () => {
  assert.deepEqual(doubts(plate, solid([0, 0, 0], [80, 40, 5])), []);
  assert.deepEqual(doubts(plate, solid([0, 0, 0], [84, 40, 5.8])), []); // a rib more
  assert.deepEqual(doubts(undefined, solid([0, 0, 0], [1, 1, 1])), []); // it takes no part's place
});

test("an open surface, another size and another place are each said", () => {
  assert.match(doubts(plate, solid([0, 0, 0], [80, 40, 5], false)).join(), /^Its surface is not closed/);
  // Saved in inches, and saved lying on another side.
  assert.deepEqual(doubts(plate, solid([0, 0, 0], [3.15, 1.57, 0.197])),
    ["It measures 3.15 × 1.57 × 0.197 mm. The part is drawn as 80 × 40 × 5 mm."]);
  assert.equal(doubts(plate, solid([0, 0, 0], [5, 40, 80])).length, 1);
  assert.deepEqual(doubts(plate, solid([30, 40, 0], [110, 80, 5])), ["It lies 50 mm from where the part is drawn."]);
});
