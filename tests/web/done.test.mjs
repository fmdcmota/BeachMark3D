// node --test tests/web/done.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { mountDone } from "../../src/beachmark3d/web/static/done.js";

test("the window is told when a test has run, and not when a result is only shown", () => {
  const said = [];
  globalThis.chrome = { webview: { postMessage: (text) => said.push(JSON.parse(text)) } };
  let hear;
  mountDone({ on: (_, fn) => (hear = fn) });
  hear(undefined);
  hear({ ran: true });
  assert.deepEqual(said, [{ done: true }]);
  delete globalThis.chrome;
  hear({ ran: true }); // in a browser there is nobody to tell
});
