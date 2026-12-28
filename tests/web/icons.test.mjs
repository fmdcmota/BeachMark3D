import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { failureIcon, icon, MARK, names } from "../../src/beachmark3d/web/static/icons.js";

const WANTED = `wire open save undo redo run stop report picture settings theme sidebar results search close
  plus minus more chevron check warning question info pick target eye eye-off lock play pause step loop
  part joint turn slide turn-slide fixed gear motor load moment clock temperature material ruler
  solid heat glass forces joints paths explode section grid fit home
  wear overheat crack break bend buckle crush stall pitting loosen slip strip phone-none
  import export film print data text copy history list table keyboard dock-bottom dock-right dock-top library mass caliper
  measure clash compare output gravity noload callout axis changes life plot sweep map optimise balloon drawing`.split(/\s+/);

test("every name draws its own icon", () => {
  assert.deepEqual([...names].sort(), [...WANTED].sort());
  const drawings = names.map((name) => {
    const drawn = icon(name);
    assert.match(drawn, /^<svg class="icon" viewBox="0 0 16 16" [^>]*aria-hidden="true">.*<\/svg>$/, name);
    assert.doesNotMatch(drawn, /undefined|NaN/, name);
    return drawn;
  });
  assert.equal(new Set(drawings).size, names.length);
  assert.match(MARK, /^<svg/);
});

test("a size other than 16 is set on the icon", () => {
  assert.match(icon("play", 24), /width="24" height="24" style="width:24px;height:24px"/);
});

test("an unknown name is an error here", () => {
  assert.throws(() => icon("nothing"), /no icon/);
  assert.throws(() => icon("toString"), /no icon/);
});

// Every id of a failure that the checks can make, read from their source.
function failureIds() {
  const folder = new URL("../../src/beachmark3d/checks/", import.meta.url);
  const ids = [];
  for (const file of readdirSync(folder).filter((f) => f.endsWith(".py"))) {
    const code = readFileSync(new URL(file, folder), "utf8");
    // the two shared makers in contact.py and gear.py take only the end of the id
    const made = [...code.matchAll(/(?<![\w.])Mode\(\s*(?:id=)?f?"([^"]+)"/g)].map((m) => m[1]);
    const contact = [...code.matchAll(/_mode\(\s*c,\s*"([^"]+)"/g)].map((m) => `contact.${m[1]}`);
    const gear = [...code.matchAll(/_mode\(\s*g,\s*"([^"]+)"/g)].map((m) => `mesh.a_tooth_${m[1]}`);
    const clutch = [...code.matchAll(/_mode\(\s*clutch,\s*"([^"]+)"/g)].map((m) => `clutch.${m[1]}`);
    // any other way of making one has to be added here
    const calls = code.match(/(?<![\w.])Mode\(/g) ?? [];
    assert.equal(made.length, calls.length, `${file} makes a failure this test cannot read`);
    for (const id of [...made, ...contact, ...gear, ...clutch]) {
      if (id.includes("{worn_name}")) ids.push(id.replace("{worn_name}", "pin"), id.replace("{worn_name}", "bush"));
      else if (!/\{(ident|name)\}/.test(id)) ids.push(id.replace("{side}", "b").replace(/\{[^}]*\}/g, "x"));
    }
  }
  return ids;
}

test("every failure the checks make has its own icon", () => {
  const ids = failureIds();
  assert.ok(ids.length > 35, `only ${ids.length} ids found`);
  for (const id of ids) {
    const name = failureIcon(id);
    assert.notEqual(name, "warning", id);
    assert.ok(names.includes(name), id);
  }
});

test("failures are drawn as what happens", () => {
  assert.equal(failureIcon("crank_pin.overheating"), "overheat");
  assert.equal(failureIcon("rod.fatigue"), "crack");
  assert.equal(failureIcon("drive.stall"), "stall");
  assert.equal(failureIcon("mesh.b_tooth_wear"), "wear");
  assert.equal(failureIcon("something.new"), "warning");
});
