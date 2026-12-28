// node --test tests/web/motors.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { reason, shown } from "../../src/beachmark3d/web/static/motors.js";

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
