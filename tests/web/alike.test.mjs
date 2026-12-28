// Like parts in one line, and the names that say what stands still.
import assert from "node:assert/strict";
import { test } from "node:test";

import { alikeParts, framed } from "../../src/beachmark3d/web/static/import.js";

test("parts of one shape are one line while their materials agree", () => {
  const shape = { "pin[0]": "pin.mesh", "pin[1]": "pin.mesh", lever: "lever.mesh" };
  const same = alikeParts(Object.keys(shape), (n) => shape[n], () => undefined);
  assert.deepEqual(same.map((g) => [g.names.length, g.material]), [[2, ""], [1, ""]]);
  const differ = alikeParts(Object.keys(shape), (n) => shape[n], (n) => (n === "pin[1]" ? "PLA" : "PETG"));
  assert.equal(differ[0].material, null);
});

test("a frame or a base is named as what stands still, a lead screw or a framework is not", () => {
  assert.deepEqual(["frame", "base_plate", "side.Housing[1]", "framework", "database"].map(framed), [1, 1, 1, 0, 0]);
});
