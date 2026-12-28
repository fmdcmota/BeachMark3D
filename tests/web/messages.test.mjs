// node --test tests/web/messages.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { messagesOf } from "../../src/beachmark3d/web/static/messages.js";

const body = (name, shape_gaps = []) => ({ name, material: "PLA", params: [], shape_gaps });
const design = (more = {}) => ({
  bodies: [body("base"), body("rod"), body("pin[0]"), body("pin[1]")], meshes: [], gaps: [], missing: [],
  joints: [{ name: "wrist_pin", kind: "revolute", parent: "base", child: "rod" }], ...more,
});
const list = (state) => messagesOf({ state: { loadcase: { gravity: { direction: [0, 0, -1] } }, schema: {}, problems: [], ...state } });
const texts = (messages, kind) => messages.filter((m) => m.kind === kind).map((m) => m.text);

test("a missing file is said once, with all that hangs on it, and leads to its part", () => {
  const [first, ...rest] = list({ design: design({
    missing: [{ file: "my_rod.part.txt", parts: ["rod"], joints: ["wrist_pin"] }],
    gaps: [{ where: "rod", reason: "the file 'my_rod.part.txt' is not beside the design", effect: "the body has no frames or material" },
      { where: "wrist_pin", reason: "the file 'my_rod.part' is not beside the design", effect: "the joint position and axis are unknown" }],
  }) });
  assert.equal(first.kind, "problem");
  assert.equal(first.text, "The file my_rod.part.txt is missing, so rod is not drawn and cannot be tested, nor can wrist pin");
  assert.deepEqual(first.place.ref, { kind: "body", name: "rod" });
  assert.equal(rest.length, 0);
});

test("what could not be read or was drawn otherwise leads to its part", () => {
  const found = list({ design: design({
    bodies: [body("base", [{ what: "the round at line 12", effect: "left sharp" }]), body("rod")],
    gaps: [{ where: "wrist_pin", reason: "the option 'play' is not read", effect: "it was not used" }, { where: "motion", reason: "it locks", effect: "there is no preview" }],
  }) });
  assert.deepEqual(texts(found, "unread"), ["Wrist pin: the option 'play' is not read; it was not used", "It locks; there is no preview", "Base: the round at line 12; left sharp"]);
  assert.deepEqual(found.map((m) => m.place.ref?.name ?? m.place.path), ["wrist_pin", "drive.joint", "base"]);
});

test("parts that run into each other are found, and a problem of the setup leads to its field", () => {
  const found = list({ design: design(), overlaps: [{ a: "rod", b: "pin[1]", volume: 3 }], problems: ["[duty]: life is missing"] });
  assert.deepEqual(found.map((m) => [m.kind, m.text]), [["problem", "Running time: enter how long it should run"], ["found", "Rod and pin 2 run into each other"]]);
  assert.equal(found[0].place.path, "duty.life");
});

const input = (key, more) => ({ key, value: 10, low: 5, high: 25, unit: "W/m2K", assumed: true, has_effect: true, shift: 0.1, from: "assumed by this tool", ...more });
const report = {
  ranking: [], inputs: [input("pin[0].h"), input("pin[1].h", { shift: 0.3 }), input("PLA.E", { has_effect: false }), input("rod.k", { assumed: false })],
  names: { "pin[0].h": "Pin 1, cooling to the air", "pin[1].h": "Pin 2, cooling to the air" }, gravity: { changes_answer: false },
  not_assessed: [{ where: "bodies", title: "strength of the parts themselves", reason: "no sizes to check are given for base, rod", needs: [], names: ["base", "rod"] }],
  works: { not_assessed: [] },
  loads: { joints: [{ joint: "wrist_pin", note: "This load is not unique." }], notes: ["base: assumed: the root part is held still"], drive: { jams: false, jam_share: 0.2 } },
};

test("assumed values that move the answer are said each, the others in one line", () => {
  const found = list({ design: design(), result: { report } });
  assert.deepEqual(texts(found, "assumed"), [
    "Base: the root part is held still",
    "Pin 1 and 2, cooling to the air: 10 W/(m²·K), between 5 and 25",
    "1 other value was assumed, and it does not move the ranking measurably",
  ]);
  assert.deepEqual(texts(found, "found"), ["Friction locks the mechanism in 20% of samples", "Wrist pin: this load is not unique"]);
  assert.deepEqual(texts(found, "unassessed"), ["Strength of the parts themselves: no sizes to check are given for base, rod"]);
  assert.ok(found.every((m) => m.test));
});

test("down and the air are assumed until they are given, and the newest test replaces the last", () => {
  const schema = { duty: { ambient: { default: "25 degC" } } };
  const before = list({ design: design(), loadcase: {}, schema });
  assert.deepEqual(before.map((m) => [m.text, m.place.path]), [
    ["Down is −Z, as the setup does not say", "gravity.direction"], ["The room is at 25 °C, as the setup does not say", "duty.ambient"]]);
  const after = list({ design: design(), result: { report: { ...report, loads: {}, not_assessed: [], inputs: [] } } });
  assert.deepEqual(after, []);
  assert.deepEqual(messagesOf({ state: { design: null } }), []);
});

test("a load that several joints share is said once, and what was not tested is no find", () => {
  const note = (share) => `This load is not unique. It is shared with others. How stiff each joint is moves it by up to ${share}%.`;
  const joints = ["main_pin", "wrist_pin"].map((name) => ({ name, kind: "revolute", parent: "base", child: "rod" }));
  const loads = { joints: [{ joint: "main_pin", note: note(5) }, { joint: "wrist_pin", note: note(22) }], notes: ["Parts were tested over one cycle. Not tested: bending"] };
  const found = list({ design: design({ joints }), result: { report: { ...report, loads, not_assessed: [], inputs: [] } } });
  assert.equal(texts(found, "found").length, 1);
  assert.match(found[0].text, /^The loads at main pin and wrist pin are not unique/);
  assert.equal(found[0].place.words, "Main pin and 1 more"); // a click goes to the first
  assert.equal(found[0].more, "Main pin by up to 5%. Wrist pin by up to 22%");
  assert.deepEqual(texts(found, "assumed"), ["Parts were tested over one cycle. Not tested: bending"]);
  assert.deepEqual(texts(found, "unassessed"), []); // the results do not count it, so neither does this
  const five = ["a_pin", "b_pin", "c_pin", "d_pin", "e_pin"];
  const many = list({ design: design({ joints: five.map((name) => ({ name, kind: "revolute", parent: "base", child: "rod" })) }),
    result: { report: { ...report, loads: { joints: five.map((joint) => ({ joint, note: note(5) })) }, not_assessed: [], inputs: [] } } });
  assert.match(texts(many, "found")[0], /^The loads at a pin, b pin, c pin and 2 more are not unique/);
  assert.equal(found[1].place, null);
});

test("a sentence leads to the first thing it names, also at its start", () => {
  const joints = ["main_bearing", "crank_pin"].map((name) => ({ name, kind: "revolute", parent: "base", child: "rod" }));
  const loads = { joints: [], notes: ["Main bearing, crank pin: held in more ways than needed"] };
  const found = list({ design: design({ joints }), result: { report: { ...report, loads, not_assessed: [], inputs: [] } } });
  assert.deepEqual(found[0].place.ref, { kind: "joint", name: "main_bearing" });
});

test("what lacks the same is one line that says how many it stands for", () => {
  const lacks = (title) => ({ where: "wrist_pin", title, reason: "no bush length is given. Give it to have this looked at", needs: [], names: ["wrist_pin"] });
  const found = list({ design: design(), result: { report: { ...report, loads: {}, inputs: [], not_assessed: [...report.not_assessed, lacks("wear"), lacks("heat")] } } })
    .filter((m) => m.kind === "unassessed");
  assert.equal(found.length, 2);
  assert.equal(found.reduce((n, m) => n + m.many, 0), 3);
  assert.match(found[1].text, /\(2 checks\)$/);
});
