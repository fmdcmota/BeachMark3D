// Tables for a spreadsheet: node --test tests/web

import test from "node:test";
import assert from "node:assert/strict";
import { csvBlob, csvOf } from "../../src/beachmark3d/web/static/csv.js";

test("a name cannot run as a formula, and a number stays a number", () => {
  assert.equal(csvOf([["=1+2", "-5", "-x", "@me"], ['a "b", c', 3.5, null, "arm"]]), `'=1+2,-5,'-x,'@me\n"a ""b"", c",3.5,,arm\n`);
});

test("the file says that it is UTF-8", async () => {
  const bytes = new Uint8Array(await csvBlob("cm³\n").arrayBuffer());
  assert.deepEqual([...bytes.slice(0, 3)], [0xef, 0xbb, 0xbf]);
});
