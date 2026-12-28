// node --test tests/web/vendor.test.mjs
// Only the parts of three.js that the app uses are packed (vendor/three.entry.js). A name that is
// missing there would be undefined when it is first needed, so each is looked up here.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

import * as three from "../../src/beachmark3d/web/static/vendor/three.js";

test("every part of three.js that is used is packed", () => {
  const folders = ["../../src/beachmark3d/web/static/", "./"].map((at) => new URL(at, import.meta.url));
  for (const folder of folders) {
    for (const file of readdirSync(folder).filter((name) => /\.m?js$/.test(name))) {
      const text = readFileSync(new URL(file, folder), "utf8");
      if (!text.includes("vendor/three.js")) continue;
      for (const [, name] of text.matchAll(/\bT\.([A-Za-z]\w*)/g)) assert.ok(name in three, `${file} uses ${name}`);
    }
  }
});
