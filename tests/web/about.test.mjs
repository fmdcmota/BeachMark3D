// node --test tests/web/about.test.mjs
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { aboutText, MADE_OF } from "../../src/beachmark3d/web/static/about.js";

const folder = new URL("../../src/beachmark3d/web/static/", import.meta.url);

test("every licence named ships, and the versions are those of the files", () => {
  for (const { file } of MADE_OF.filter((m) => m.file)) assert.ok(existsSync(new URL(file, folder)), file);
  const vendor = readFileSync(new URL("vendor/README.md", folder), "utf8");
  for (const { name, version } of MADE_OF.slice(0, 2)) {
    assert.match(vendor, new RegExp(`${name.replace(".", "\\.")}[^|]*\\) ${version.replaceAll(".", "\\.")}`));
  }
});

test("the copy holds the versions and the licences", () => {
  const text = aboutText("0.1.0", { numpy: "2.1.0", python: "3.11.9" }, { "vendor/three.LICENSE": "The MIT License" });
  assert.match(text, /^BeachMark3D 0\.1\.0, Apache-2\.0\n/);
  assert.match(text, /numpy 2\.1\.0, BSD 3-Clause/);
  assert.match(text, /---- three\.js ----\n\nThe MIT License/);
});
