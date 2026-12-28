import assert from "node:assert/strict";
import test from "node:test";
import { mpa, pack, scale, unpacked, verdict } from "../../src/beachmark3d/web/static/stress.js";

test("numbers go to the program and back unchanged", () => {
  const points = Float32Array.from({ length: 30000 }, (_, i) => i / 7);
  assert.deepEqual(unpacked(pack(points), Float32Array), points);
});

test("stresses are written to two or three figures", () => {
  assert.deepEqual([123.4, 12.34, 1.234, 0.0123, 0].map(mpa), ["123", "12.3", "1.23", "0.012", "0"]);
});

test("the reserve scale stands in MPa, with yield at one times", () => {
  const of = scale("reserve", 50, 4);
  assert.deepEqual(of.ticks.map(([, text]) => text), ["≤5.00", "16.7", "50.0", "over"]);
  assert.equal(of.colour(50), of.colour(80));
  assert.notEqual(of.colour(5), of.colour(40));
});

test("spread over the part, its peak is the top of the scale", () => {
  const of = scale("part", 50, 4);
  assert.equal(of.ticks.at(-1)[1], "4.00");
  assert.equal(of.colour(4), of.ramp(1));
  assert.equal(scale("reserve", null, 4).ticks.at(-1)[1], "4.00");
});

test("a peak that cannot be relied on is said to be one", () => {
  const found = { where: ["at a sharp inner corner"], elsewhere: 2, change: 0.22, unsure: true, layers: { known: false, ratio: 0.33 }, reserve: 2 };
  const lines = verdict(found);
  assert.match(lines[0][1], /sharp inner corner.*2\.00 MPa/);
  assert.match(lines[1][1], /Unsure.*22%/);
  assert.equal(lines[2][0], "fails");
  assert.match(lines[2][1], /0\.7×/);
});

test("a small rounded corner is never settled and its reserve is not safe", () => {
  const found = { where: [], change: 0.02, unsure: true, rounded: 1, boxes: 1.2, peak: 12, reserve: 8, layers: { known: true, reserve: 5, stress: 3 } };
  const words = verdict(found).map(([, text]) => text).join(" ");
  assert.match(words, /higher than shown/);
  assert.doesNotMatch(words, /A finer grid moved the peak by 2\.0%\./);
  assert.ok(verdict(found).every(([level, text]) => !/reserve/i.test(text) || level));
  assert.match(words, /less than 5\.0×/);
});
