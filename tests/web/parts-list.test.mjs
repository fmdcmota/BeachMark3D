// node --test tests/web/parts-list.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { asCsv, asText, partLines, partsTable, price } from "../../src/beachmark3d/web/static/parts-list.js";
import { build, ready } from "../../src/beachmark3d/web/static/solid.js";

await ready();

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
// 40 by 20 by 10 mm: 8000 mm³, 10 g at 1250 kg/m³.
const block = build({
  op: "extrude", height: 10, frame: I,
  region: { op: "polygon", points: [[0, 0], [40, 0], [40, 20], [0, 20]] },
});

const body = (name, more = {}) => ({
  name, part: `${name.replace(/\[\d+\]$/, "")}.part.txt`, material: "PLA", density: 1250, mass_g: null,
  shape_complete: true, ...more,
});

function app(bodies, loadcase = {}) {
  const solids = new Map(bodies.map((b) => [b.name, block]));
  return {
    state: { design: { name: "Thing", bodies }, loadcase, meshes: {}, schema: { materials: [
      { name: "PLA", family: "polymer", density: 1250 }, { name: "hardened steel", family: "metal", density: 7850 }] } },
    solids,
    measure: (name) => ({ volume_mm3: solids.get(name).volume }),
  };
}

test("a block is weighed, and copies are counted once", () => {
  const [line, ...rest] = partLines(app([body("rod[0]"), body("rod[1]")]));
  assert.equal(rest.length, 0);
  assert.deepEqual([line.name, line.count, line.longest], ["rod", 2, 40]);
  assert.ok(Math.abs(line.volume - 8000) < 1e-6 && Math.abs(line.mass - 10) < 1e-9);
  const { total } = partsTable([line]);
  assert.ok(Math.abs(total.mass - 20) < 1e-9);
  assert.equal(total.count, 2);
});

test("a part without a material is named under the total and not counted as nothing", () => {
  const table = partsTable(partLines(app([body("rod"), body("lid", { material: null, density: null })])),
    { prices: { PLA: "20" } });
  assert.equal(table.rows[1].mass, null);
  assert.ok(Math.abs(table.total.mass - 10) < 1e-9 && Math.abs(table.total.cost - 0.2) < 1e-9);
  assert.deepEqual(table.without, ["Without lid: no material", "Cost without lid"]);
  assert.match(asText(table), /\nTotal|\tTotal\t/);
});

test("a typed mass wins and is marked; a metal part is not printed", () => {
  const [line, pin] = partLines(app([body("rod"), body("pin", { material: "hardened steel", density: 7850 })],
    { part: { rod: { mass: "12 g" } } }));
  assert.deepEqual([line.mass, line.from, pin.from], [12, "typed", "shape"]);
  const [stated] = partLines(app([body("rod", { mass_g: 7 })]));
  assert.deepEqual([stated.mass, stated.from], [7, "design"]);
  const { rows } = partsTable([line, pin], { bought: ["Thing|rod"], design: "Thing" });
  assert.deepEqual(rows.map((r) => r.made), ["bought", "not printed"]);
});

test("no price, no cost; and the CSV keeps a comma and a quote in a name", () => {
  const table = partsTable(partLines(app([body('arm, 3" long')])));
  assert.equal(table.priced, false);
  assert.doesNotMatch(asCsv(table), /Cost/);
  assert.match(asCsv(table), /"arm, 3"" long"/);
  assert.match(asCsv(table), /"Mass of one, g \(solid, without infill\)"/);
  assert.deepEqual(["", "abc", "-1", "19,5"].map(price), [null, null, null, 19.5]);
});
