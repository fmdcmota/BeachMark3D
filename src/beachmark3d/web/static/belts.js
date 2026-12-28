// Belts and chains in Set up: the form of one, and the list of them.

import { joinPath } from "./setup-fields.js";
import { cap, esc, nice } from "./text.js";

const TYPES = [["flat", "Flat belt"], ["v", "V belt"], ["toothed", "Toothed belt"], ["chain", "Chain"]];
const SHORT = { diameter_a: "First pulley", tension: "Tension at rest", groove_angle: "Groove angle", tooth_force: "Teeth take", friction: "Friction" };

/** Two turning joints of which one already follows the other, as the start of a new drive. */
export function tiedPair(joints) {
  const turning = joints.filter((j) => j.kind === "revolute" || j.kind === "cylindrical");
  for (const j of turning) {
    if (turning.some((other) => other.name === j.follows)) return { joint_a: j.follows, joint_b: j.name };
  }
  return {};
}

export function typeName(type) {
  return TYPES.find(([value]) => value === type)?.[1] ?? "Kind not said";
}

/** The fields of the drive `name`. `form` is the setup form, `joints` those of the design. */
export function beltFields(form, loadcase, schema, joints, name) {
  const held = loadcase.belt[name];
  const base = joinPath(["belt", name]);
  const turning = joints.filter((j) => j.kind === "revolute" || j.kind === "cylindrical")
    .map((j) => [j.name, `${cap(nice(j.name))}, ${nice(j.child)}`]);
  const ends = ["a", "b"].map((side) => {
    const which = side === "a" ? "first" : "second";
    return form.select(`${base}.joint_${side}`, `${cap(which)} turns at`, turning, { full: `The joint that the ${which} pulley turns with` });
  }).join("");
  const kind = form.select(`${base}.type`, "Kind", TYPES, { blank: "Not said" });
  const wanted = { flat: ["diameter_a", "tension", "strength", "friction"], v: ["diameter_a", "tension", "strength", "friction", "groove_angle"],
    toothed: ["diameter_a", "tension", "strength", "tooth_force"], chain: ["diameter_a", "strength", "tension"] };
  const dims = schema.belts?.dims ?? {};
  const fields = (wanted[held.type] ?? ["diameter_a", "strength"]).filter((key) => dims[key]).map((key) =>
    form.quantity(`${base}.${key}`, SHORT[key] ?? dims[key].label, dims[key].unit, { full: dims[key].label, range: true,
      fallback: key === "friction" ? (held.type === "v" ? "0.51 assumed" : "0.3 assumed") : key === "groove_angle" ? "38 assumed" : "not given" })).join("");
  return `${form.fault(base)}${kind}${ends}${fields}
    ${form.small("The second pulley's size follows from how the second joint follows the first", "quiet pf-lone")}`;
}

/** The names of the drives in the setup, with what each is. */
export const drives = (loadcase) => Object.entries(loadcase?.belt ?? {}).map(([name, table]) => ({
  name, path: joinPath(["belt", name]), type: typeName(table.type), table,
}));
