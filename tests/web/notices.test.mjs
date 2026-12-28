// node --test tests/web/notices.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { missingAlert, testWords, withoutMissing } from "../../src/beachmark3d/web/static/notices.js";

const design = { missing: [{ file: "rod.part.txt", parts: ["rod"], joints: ["crank_pin", "wrist_pin"] }] };

test("a test under way says what it is at, and how long is left once that can be said", () => {
  assert.equal(testWords(null, 400), "Testing, 400 samples");
  assert.equal(testWords({ share: 0.452, words: "Trying changes", left: 12.4 }, 400), "Trying changes, 45%, about 12 s left");
  assert.equal(testWords({ share: null, words: "Looking for parts that hit each other", left: null }, 400),
    "Looking for parts that hit each other");
});

test("a missing file is named with what cannot be had without it", () => {
  assert.equal(missingAlert({ missing: [] }), "");
  const said = missingAlert(design).replace(/<[^>]+>/g, "");
  assert.ok(said.startsWith(
    "1 file is missing: rod.part.txt. Rod is not drawn and cannot be tested, nor can crank pin and wrist pin."), said);
  assert.deepEqual(
    withoutMissing(["joint.crank_pin.d", "part.rod.material", "joint.ram_slide.type", "duty.life"], design),
    ["joint.ram_slide.type", "duty.life"],
  );
});
