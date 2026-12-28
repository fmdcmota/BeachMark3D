// Own keys: what was pressed, what may be given away, and the way back.
//   node --test tests/web/customise.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { command, COMMANDS } from "../../src/beachmark3d/web/static/commands.js";
import { applyKeys, changed, give, holders, kept, keyName, original } from "../../src/beachmark3d/web/static/customise.js";
import { matches } from "../../src/beachmark3d/web/static/keys.js";

const press = (key, held = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...held });

test("a pressed key is printed so that pressing it again matches", () => {
  for (const event of [press("s", { ctrlKey: true }), press("S", { ctrlKey: true, shiftKey: true }), press(" "),
    press("F8"), press("!", { shiftKey: true }), press("h", { altKey: true }), press("7")]) {
    assert.ok(matches(keyName(event), event), keyName(event));
  }
  assert.equal(keyName(press("Shift", { shiftKey: true })), "");
});

test("keys that move about or belong to the window are not given away", () => {
  for (const keys of ["Tab", "Enter", "Escape", "ArrowLeft", "Ctrl+C", "F5"]) assert.ok(kept(keys), keys);
  for (const keys of ["T", "Ctrl+Shift+M", "F8", "Ctrl+O"]) assert.equal(kept(keys), "", keys);
});

test("a key that is taken is moved, and either command can have it back", () => {
  assert.deepEqual(holders("tour", "Ctrl+O").map((c) => c.id), ["open"]);
  let chosen = give({}, "tour", "Ctrl+O");
  assert.equal(command("tour").key, "Ctrl+O");
  assert.equal(command("open").key, "");
  assert.ok(changed("open") && changed("tour"));
  chosen = original(chosen, "open");
  assert.equal(command("open").key, "Ctrl+O");
  assert.equal(command("tour").key, "");
  applyKeys({});
  assert.ok(COMMANDS.every((c) => !changed(c.id)));
});

test("a second key stays when only the first is taken", () => {
  give({}, "tour", "Ctrl+Y");
  assert.equal(command("redo").key, "Ctrl+Shift+Z");
  applyKeys({});
});
