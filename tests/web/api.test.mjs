// node --test tests/web/api.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { post } from "../../src/beachmark3d/web/static/api.js";

test("a page without its key says which address to open, and nothing else goes on", async () => {
  let shown = null;
  globalThis.document = { body: { replaceChildren: (line) => (shown = line) }, createElement: () => ({ style: {} }) };
  globalThis.fetch = async () => ({ json: async () => ({ ok: false, error: "open the app from the address that 'beachmark ui' prints" }) });
  let went = false;
  post("schema", {}).then(() => (went = true));
  await new Promise((yes) => setTimeout(yes, 20));
  assert.match(shown.textContent, /open the whole address that 'beachmark ui' prints/);
  assert.equal(went, false);
});
