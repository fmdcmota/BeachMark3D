// node --test tests/web/motors.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { lacking, reason, shown, said } from "../../src/beachmark3d/web/static/motors.js";

const c = (reserve, why = "") => ({ reserve, why });

test("a motor says why it falls short, or what is not known of it", () => {
  assert.equal(reason({ checks: { turns: c(0.5, "too weak"), cool: c(2) } }), "too weak");
  assert.match(reason({ checks: { cool: c(0.5), turns: c(2) } }), /more all the time/);
  assert.equal(reason({ checks: { cool: c(2), gearbox: c(null, "no limit given") } }), "Can't say: no limit given");
  assert.equal(reason({ checks: { turns: c(2), reaches: { reserve: null, free: true } } }), "");
});

test("the filters keep the kind and the volts asked for", () => {
  const rows = [{ kind: "gearmotor", volts: 12 }, { kind: "smart servo", volts: 5 }, { kind: "servo", volts: 6 }];
  assert.equal(shown(rows, "servo", "").length, 2);
  assert.equal(shown(rows, "", "12").length, 1);
});

test("what the setup lacks is said in the words of its fields", () => {
  const app = { state: { design: { joints: [], bodies: [] }, schema: {}, loadcase: {} } };
  const said = lacking(app, { why: "Fill in the setup first.", problems: [
    "[duty]: life is missing (running time wanted, such as '200 h')",
    "[[load]]: no load given. Add one, or write no_external_load = true at the top"] });
  assert.match(said, /^Fill in the setup first\. Running time: Enter how long it should run\. .*Nothing pushes on it\.$/);
  assert.ok(!/[[\]_]|life is/.test(said), said);
});

test("every stall torque in the table is in one unit", () => {
  assert.equal(said("27 kg*cm"), "2.6 N\u00b7m");
  assert.equal(said("1.4 N*m"), "1.4 N\u00b7m");
});
