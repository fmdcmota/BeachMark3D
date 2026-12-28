import assert from "node:assert/strict";
import { test } from "node:test";
import { lossFrom, places, withPart } from "../../src/beachmark3d/web/static/library.js";

const OVER = [0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5];

test("the loss lies between the hole that held and the hole that turned", () => {
  assert.deepEqual(lossFrom(OVER, 3, 2), { value: "0.175 mm", low: "0.15 mm", high: "0.2 mm" });
  assert.deepEqual(lossFrom(OVER, 0, -1), { value: "0.025 mm", low: "0.01 mm", high: "0.05 mm" });
  assert.equal(typeof lossFrom(OVER, -1, 6), "string");
  assert.equal(typeof lossFrom(OVER, 2, 2), "string");
});

const bearing = { name: "608", fits: { rolling_bearing: { d: "8 mm", C: "3650 N", C0: "1350 N", element: "ball" } } };

test("a bearing goes to joints that turn, and keeps only what a bearing takes", () => {
  const state = {
    design: { joints: [{ name: "axle", kind: "revolute" }, { name: "guide", kind: "prismatic" }] },
    schema: { interfaces: { rolling_bearing: { joints: ["revolute"] } } },
  };
  assert.deepEqual(places(bearing, state).map((p) => p.path), [["joint", "axle"]]);
  const spec = { dims: { d: {}, C: {}, C0: {}, friction: {} }, options: { element: {} } };
  const held = { type: "plain_pin", d: "6 mm", pin: "PLA", friction: "0.1" };
  assert.deepEqual(withPart(held, bearing, "rolling_bearing", spec),
    { type: "rolling_bearing", friction: "0.1", d: "8 mm", C: "3650 N", C0: "1350 N", element: "ball", standard: "608" });
});
