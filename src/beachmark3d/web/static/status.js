// The status bar: what is under the pointer or chosen, what the program has to say, the last answer,
// units and grid, and the buttons that fold the panes.

import { button } from "./buttons.js";
import { modeName } from "./results.js";
import { reading } from "./ribbon.js";
import { gearsOf } from "./stage.js";
import { cap, fmt, nice, quantity } from "./text.js";
import { massOf, materialOf } from "./words.js";

const JOINTS = {
  revolute: "turning joint",
  prismatic: "sliding joint",
  cylindrical: "turning and sliding joint",
  pin_slot: "pin in a slot",
  ball: "ball joint",
  fixed: "fixed joint",
};

/** What is selected or under the pointer, in words and figures. */
export function inWords(app, ref) {
  const { design, result, stale } = app.state;
  if (!ref || !design) return "";
  if (ref.kind === "body") {
    const body = design.bodies.find((b) => b.name === ref.name);
    if (!body) return "";
    const mass = massOf(app, body);
    return [cap(nice(body.name)), body.material && nice(materialOf(app.state.loadcase, body)), mass != null && quantity(Number(mass.toPrecision(3)), "g")]
      .filter(Boolean).join(", ");
  }
  if (ref.kind === "joint") {
    const joint = design.joints.find((j) => j.name === ref.name);
    if (!joint) return "";
    const kind = JOINTS[joint.kind] ?? "joint";
    const ends = joint.parent === "world" ? `${nice(joint.child)} to the ground` : `${nice(joint.parent)} and ${nice(joint.child)}`;
    const forces = stale ? null : result?.loads?.joints?.[joint.name]?.force;
    const peak = forces && Math.max(...forces.map((f) => Math.hypot(...f)));
    return `${cap(nice(joint.name))}, ${kind} ${joint.parent === "world" ? "of" : "between"} ${ends}` +
      (peak == null ? "" : `, peak force ${quantity(Number(peak.toPrecision(3)), "N")}`);
  }
  if (ref.kind === "mesh") {
    const mesh = design.meshes.find((m) => m.name === ref.name);
    return mesh ? `${cap(nice(mesh.name))}, gear pair of ${gearsOf(design, mesh).map(([, part]) => nice(part)).join(" and ")}` : "";
  }
  if (ref.kind !== "mode" || !result) return "";
  const row = result.report.ranking.find((r) => r.mode === ref.name);
  if (row) return `${row.rank}. ${modeName(row)}`;
  return result.report.works.checks.find((c) => c.id === ref.name)?.title ?? "";
}

const SAID = 6000; // ms that a message stays

export function mountStatus(root, app) {
  root.innerHTML = `<span class="st-picked clip"></span><span class="st-said" role="status"></span>
    <span class="st-notes clip"></span><span class="grow"></span>
    <button type="button" class="st-answer num" data-see></button>
    <span class="st-units"></span>
    <button type="button" class="st-grid num" data-do="grid"></button>
    <span class="st-panes">${["left", "bottom", "right"].map((id) => button(app, id, "bare")).join("")}</span>`;
  const $ = (selector) => root.querySelector(selector);
  const write = (selector, text) => {
    const el = $(selector);
    if (el.textContent !== text) el.textContent = text;
    return el;
  };

  const update = () => {
    const { hovered, selected, design, result, view } = app.state;
    const words = inWords(app, hovered) || inWords(app, selected);
    write(".st-picked", words).title = words;
    const told = reading(app);
    write(".st-answer", told ? `Test ${told.n ?? ""}${told.stale ? ", before the last change" : ""}: ${told.figure || told.title}` : design ? "Not tested yet" : "")
      .dataset.tip = told ? `${told.title}. From ${fmt(result.report.samples)} samples. Click for the results` : "The last answer";
    const step = app.viewer?.step;
    write(".st-grid", view.grid === false ? "Grid off" : step ? `Grid ${fmt(step)} mm` : "Grid");
    if (app.has("units") && !$(".st-units button")) $(".st-units").innerHTML = button(app, "units", "small", "mm");
    else if (!app.has("units")) write(".st-units", "mm");
  };

  let quiet;
  app.on("said", (text) => {
    write(".st-said", text);
    clearTimeout(quiet);
    quiet = setTimeout(() => write(".st-said", ""), SAID);
  });

  app.on("overlaps", (found) => {
    const notes = $(".st-notes");
    notes.replaceChildren();
    if (!found.length) return;
    const pair = ({ a, b }) => `${nice(a)} and ${nice(b)}`;
    const more = found.length > 1 ? `, and ${found.length - 1} more ${found.length > 2 ? "pairs" : "pair"}` : "";
    const link = Object.assign(document.createElement("button"), {
      type: "button", className: "link", textContent: `${cap(pair(found[0]))} run into each other${more} (a test says where)`,
      title: `Parts run into each other: ${found.map(pair).join("; ")}.`,
    });
    link.addEventListener("click", () => app.select({ kind: "body", name: found[0].a }));
    notes.append(link);
  });
  app.on("design", ({ fresh }) => fresh && $(".st-notes").replaceChildren());
  $(".st-answer").addEventListener("click", () => app.layout.open("results"));
  for (const event of ["design", "solids", "result", "hover", "select", "view", "loadcase", "commands"]) app.on(event, update);
  update();
}
