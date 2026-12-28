// node --test tests/web/clipboard.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { copyText } from "../../src/beachmark3d/web/static/clipboard.js";

test("a clipboard that refuses is said, and is no crash", async () => {
  const said = [];
  const app = { say: (text) => said.push(text) };
  let held = null;
  let refuses = false;
  const writeText = async (text) => {
    if (refuses) throw new DOMException("Write permission denied.", "NotAllowedError");
    held = text;
  };
  Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText } }, configurable: true });
  assert.equal(await copyText(app, "Crank pin overheats"), true);
  assert.equal(held, "Crank pin overheats");
  refuses = true;
  assert.equal(await copyText(app, "Something else"), false);
  assert.equal(held, "Crank pin overheats");
  assert.deepEqual(said, ["Copied", "Not copied: the clipboard could not be used. Try again"]);
});
