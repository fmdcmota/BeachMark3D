// What fields are called, and what a part is made of. None of it needs a page.

import { gearsOn, getPath, impossible, isSweep, joinPath, linkProblem, problemText, quotePath, splitPath } from "./setup-fields.js";
import { cap, nice } from "./text.js";

// ---- What a field is called ----

const FIXED = {
  drive: { joint: "Driven joint", speed: "Speed", sweep: "Ends of the sweep", stroke_time: "Time for one stroke",
    motor_torque: "Stall torque", motor_force: "Stall force" },
  duty: { life: "Running time", ambient: "Room temperature", runs_for: "Runs for", rests_for: "Then rests for" },
  gravity: { direction: "Which way is down", strength: "Strength of gravity" },
};
const LOAD = { body: "part it acts on", at: "where", force: "force", moment: "moment", direction: "direction",
  name: "name", schedule: "course" };
const END = { type: "kind", from: "joint at one end", to: "joint at the other", material: "material",
  joint_a: "first gear turns with", joint_b: "second gear turns with", a: "material of the first gear",
  b: "material of the second gear" };
const TABLES = ["joint", "gear", "belt", "part", "contact"];

const lower = (label) => label.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase());

/** A field by name, with what it belongs to: "Crank pin, diameter". A size of a part is
 *  written "rod.thick". */
export function fieldName(path, design = null, schema = {}, loadcase = {}) {
  const [head, name, key] = splitPath(path);
  if (head === "proposal") {
    const [a, b] = (design?.proposals?.find((p) => p.id === name)?.parts ?? []).map(nice);
    return b ? `${cap(a)} and ${b}: is this a joint?` : "A joint nobody has settled";
  }
  if (head === "no_external_load") return "Nothing pushes on it";
  if (head === "pair") return "What you found by experiment";
  if (Object.hasOwn(FIXED, head)) {
    return FIXED[head][name] ?? schema?.[head]?.[name]?.label ?? cap(head);
  }
  if (head === "load") {
    if (name === undefined) return "Loads";
    const load = cap(loadcase?.load?.[name]?.name ?? `load ${Number(name) + 1}`);
    return key ? `${load}, ${LOAD[key] ?? nice(key)}` : load;
  }
  if (!TABLES.includes(head)) {
    const size = design?.bodies?.find((b) => b.name === head)?.params?.find((p) => p.name === name);
    const label = size?.label && size.label !== name ? size.label : nice(name ?? "").replace(/\./g, " ");
    return `${cap(nice(head))}, ${lower(label)}`;
  }
  const specs = head === "belt" ? schema?.belts : head === "gear" ? schema?.gears : head === "part" ? schema?.members?.[loadcase?.part?.[name]?.type]
    : schema?.interfaces?.[loadcase?.joint?.[name]?.type];
  const owner = head === "belt" ? "Belt or chain" : head === "gear" ? "Gear pair" : cap(nice(name ?? head));
  if (!key) return owner;
  const label = specs?.dims?.[key]?.label ?? specs?.options?.[key]?.label;
  const word = label ? lower(label) : specs?.roles?.includes(key) ? `material of the ${key}` : END[key] ?? nice(key);
  return `${owner}, ${word}`;
}

/** The joints read from a STEP file that nobody has accepted or refused, as paths: they are asked
 *  like a missing value, but a test runs without them. */
export const openJoints = (design) => (design?.proposals ?? []).filter((p) => (p.state ?? "open") === "open")
  .map((p) => joinPath(["proposal", p.id]));
export const isJointQuestion = (path) => splitPath(path)[0] === "proposal";

/** Every problem of the last answer as {path, label, text}; path is null if no field holds it. */
export function problemList(app) {
  const { problems = [], loadcase, schema, design } = app.state;
  const said = problems.map((text) => {
    // A file that was not used says nothing about the fields as they are now.
    const path = text.includes("was not used:") ? null : linkProblem(text);
    if (!path) return { path, label: "", text };
    const quoted = quotePath(path);
    return { path: quoted, label: fieldName(quoted, design, schema, loadcase),
      text: problemText(text, isSweep(loadcase?.drive)) };
  });
  // A value that can never be right is known before the test refuses it.
  const more = impossible(loadcase, schema).filter(({ path }) => !said.some((p) => p.path === path));
  return [...said, ...more.map(({ path, text }) => ({ path, label: fieldName(path, design, schema, loadcase), text }))];
}

// ---- What a part is made of ----

export const materialOf = (loadcase, body) => getPath(loadcase, joinPath(["part", body.name, "material"])) ?? body.material;

/** The materials in joints and gear pairs that stand for this part: [{path, name}]. */
export function sidesOf(design, loadcase, part) {
  const out = [];
  const add = (table, name, key, owner, words) => {
    if (owner === part) out.push({ path: [table, name, key], name: words });
  };
  for (const [name, table] of Object.entries(loadcase?.joint ?? {})) {
    const joint = design?.joints?.find((j) => j.name === name);
    if (!joint) continue;
    const { parent, child } = joint;
    // The first role is the child's, the second the parent's, but the pin goes where it is fixed.
    let ends = [child, parent];
    if (table.type === "plain_pin" && ["parent", parent].includes(table.pin_fixed_to)) ends = [parent, child];
    const roles = { plain_pin: ["pin", "bush"], slider: ["runner", "rail"], ball_joint: ["ball", "socket"], power_screw: ["screw", "nut"],
      screw: ["screw", "nut"], press_fit: ["shaft", "hub"] }[table.type] ?? [];
    roles.forEach((role, i) => add("joint", name, role, ends[i], `${nice(name)} ${role}`));
  }
  for (const [name, table] of Object.entries(loadcase?.gear ?? {})) {
    for (const side of ["a", "b"]) {
      const gears = gearsOn(design, table[`joint_${side}`]);
      const owner = table[`part_${side}`] ?? gears[0]?.name ??
        design?.joints?.find((j) => j.name === table[`joint_${side}`])?.child;
      add("gear", name, side, owner, `${nice(name)} teeth`);
    }
  }
  return out;
}

/**
 * Make `part` of `material`: {edits, also, label}. Joints and gears that had the part's material
 * go with it; a steel pin in a printed part stays steel. `also` names them.
 */
export function materialEdits(design, loadcase, part, material) {
  const body = design.bodies.find((b) => b.name === part);
  const present = materialOf(loadcase, body);
  const same = sidesOf(design, loadcase, part).filter((s) => getPath(loadcase, joinPath(s.path)) === present);
  const edits = present === material ? [] : [
    { path: ["part", part, "material"], value: material === body.material ? undefined : material },
    ...same.map((s) => ({ path: s.path, value: material })),
  ];
  const label = `${cap(nice(part))}, material ${present ?? "none"} \u2192 ${material}`;
  return { edits, also: same.map((s) => s.name), label };
}

/** Grams: as the design states, or what the drawn shape weighs in the material chosen. */
export function massOf(app, body) {
  if (body.mass_g != null && app.state.loadcase?.part?.[body.name]?.mass !== "shape") return body.mass_g;
  const chosen = materialOf(app.state.loadcase, body);
  const density = chosen === body.material ? body.density
    : app.state.schema?.materials?.find((m) => m.name === chosen)?.density;
  const solid = body.shape_complete !== false && density ? app.measure(body.name) : null;
  return solid ? solid.volume_mm3 * density * 1e-6 : null;
}
