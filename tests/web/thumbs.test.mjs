// node --test tests/web/thumbs.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { MOST, small } from "../../src/beachmark3d/web/static/thumbs.js";

test("a picture is made coarser until it is under 8 KB", () => {
  const canvas = (size) => ({ toDataURL: (_, quality) => `data:image/jpeg;base64,${"A".repeat(Math.round(size * quality))}` });
  const made = small(canvas(20000));
  assert.ok((made.length * 3) / 4 < MOST + 30);
  assert.equal(made.length, "data:image/jpeg;base64,".length + 10000);
  assert.equal(small(canvas(1e6)), null);
});
