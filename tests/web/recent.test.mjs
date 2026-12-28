// node --test tests/web/recent.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { ago, list, MOST_BYTES, newest, remember, trim } from "../../src/beachmark3d/web/static/recent.js";

const entry = (at, bytes = 1) => ({ name: `d${at}`, main: "main.asm.txt", files: {}, at, bytes });

test("ten designs and 20 MB are kept, the oldest going first", () => {
  const many = Array.from({ length: 14 }, (_, i) => entry(i));
  assert.deepEqual(trim(many).map((e) => e.at), [13, 12, 11, 10, 9, 8, 7, 6, 5, 4]);
  const big = [entry(1, 1), entry(2, MOST_BYTES / 2), entry(3, MOST_BYTES / 2), entry(4, MOST_BYTES + 1)];
  assert.deepEqual(trim(big).map((e) => e.at), [3, 2]);
});

test("times are said in words", () => {
  const now = 1e12;
  assert.equal(ago(now - 5e3, now), "just now");
  assert.equal(ago(now - 5 * 60e3, now), "5 minutes ago");
  assert.equal(ago(now - 25 * 3600e3, now), "yesterday");
  assert.equal(ago(now - 15 * 86400e3, now), "2 weeks ago");
});

test("without storage there is no list, and nothing fails", async () => {
  await remember("Thing", "main.asm.txt", { "main.asm.txt": "x" });
  assert.deepEqual(await list(), []);
});

test("the list written last wins, and one from before the program kept it is the oldest", () => {
  const old = [entry(1)];
  assert.deepEqual(newest(null, old), { at: 0, list: old });
  assert.equal(newest({ at: 5, list: [] }, old).at, 5);
  assert.equal(newest({ at: 5, list: [] }, { at: 9, list: old }).at, 9);
  assert.equal(newest(null, undefined), null);
});
