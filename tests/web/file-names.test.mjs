// node --test tests/web/file-names.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { nameWithTest } from "../../src/beachmark3d/web/static/file-names.js";

test("a saved file is called after the design and the test on screen", () => {
  const result = {};
  const state = { design: { name: "press linkage" }, tests: [{ n: 2, result: {} }, { n: 3, result }], result, stale: false };
  assert.equal(nameWithTest(state), "press linkage, test 3");
  assert.equal(nameWithTest(state, "For Ana: v2?"), "For Ana  v2, test 3");
  assert.equal(nameWithTest({ ...state, stale: true }), "press linkage");
  assert.equal(nameWithTest({ ...state, result: null }), "press linkage");
});
