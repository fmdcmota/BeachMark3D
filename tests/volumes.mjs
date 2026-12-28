// The volume of each drawn shape read from stdin, {name: tree}, in mm3, as the app draws it.
// Used by test_example_masses.py.
import { readFileSync } from "node:fs";

import { build, ready } from "../src/beachmark3d/web/static/solid.js";

await ready();
const trees = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify(Object.fromEntries(Object.entries(trees).map(([name, tree]) => [name, build(tree).volume]))));
