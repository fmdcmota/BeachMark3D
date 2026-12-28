// The Properties pane: what is chosen, and only that. A part, a joint, a gear pair, the drive, what
// should move, a load, the running time and the room each have a page. With nothing chosen it is the
// design and the few values that hold for all of it. The fields themselves are made in setup.js.

import { shown as converted } from "./inch.js";
import { drives, typeName } from "./belts.js";
import { MENUS } from "./commands.js";
import { fillRange } from "./controls.js";
import { morph, reveal } from "./dom.js";
import { icon } from "./icons.js";
import { agree, alike, andMore, matched, origin, valueText } from "./inputs.js";
import { makeMaterial } from "./material.js";
import { menuOf, openMenu } from "./menus.js";
import { countOn, driveSummary, dutySummary, filled, getPath, isToothed, joinPath, linkProblem, loadSummary, parseQuantity, progress, said, setupForm, splitPath, storedText } from "./setup.js";
import { cap, esc, fmt, nice, quantity, unit as printed } from "./text.js";
import { niceStep, rowRef, shownSize, useName } from "./tree.js";
import { fieldName, massOf, materialEdits, materialOf } from "./words.js";

const KINDS = {
  revolute: ["turn", "Turns"], prismatic: ["slide", "Slides"], cylindrical: ["turn-slide", "Turns and slides"],
  pin_slot: ["turn-slide", "Turns and slides"], ball: ["joint", "Turns every way"], fixed: ["fixed", "Fixed"],
  rides: ["turn-slide", "Rides on"],
};
// The pages that stand for no part or joint: [icon, name].
const PAGES = {
  drive: ["motor", "Drive"], output: ["output", "What should move"], loads: ["load", "Loads"], load: ["load", "Load"],
  duty: ["clock", "Running time"], room: ["temperature", "Room and gravity"], gears: ["gear", "Gear pairs"],
  belts: ["gear", "Belts and chains"],
};

/** The gear pair of the setup that checks this mesh of the design, by name. */
const pairOf = (state, mesh) => Object.entries(state.loadcase?.gear ?? {}).find(([, t]) =>
  [mesh.joint_a, mesh.joint_b].every((j) => [t.joint_a, t.joint_b].includes(j)))?.[0];
const meshOf = (state, name) => {
  const t = state.loadcase?.gear?.[name];
  return t && state.design?.meshes?.find((m) => [t.joint_a, t.joint_b].every((j) => [m.joint_a, m.joint_b].includes(j)));
};

/** The page that holds the field at `path`: {kind, name}. */
export function pageOf(state, path) {
  const [table, name] = splitPath(path ?? "");
  const { design, loadcase } = state;
  if (table === "duty") return { kind: name === "ambient" ? "room" : "duty" };
  if (table === "gravity") return { kind: "room" };
  if (["drive", "output"].includes(table)) return { kind: table };
  if (table === "no_external_load") return { kind: "loads" };
  if (table === "spring") return { kind: "loads" };
  if (table === "load") return loadcase?.load?.[name] ? { kind: "load", name: Number(name) } : { kind: "loads" };
  if (table === "gear") return loadcase?.gear?.[name] ? { kind: "gear", name } : { kind: "gears" };
  if (table === "belt") return loadcase?.belt?.[name] ? { kind: "belt", name } : { kind: "belts" };
  if (table === "joint") return design?.joints.some((j) => j.name === name) ? { kind: "joint", name } : { kind: "design" };
  const part = table === "part" ? name : table;
  // A size is kept under the name that its copies share.
  const body = design?.bodies.find((b) => b.name === part) ?? design?.bodies.find((b) => useName(b.name) === part);
  return body ? { kind: "body", name: body.name } : { kind: "design" };
}

/** The page of what was chosen in the model, the list or the results. */
export function pageFor(state, ref) {
  if (!ref) return { kind: "design" };
  if (ref.kind === "mode" && /^(drive|output)\./.test(ref.name)) return { kind: ref.name.split(".")[0] };
  const at = rowRef(ref, state.result?.places);
  if (at?.kind === "body") return pageOf(state, joinPath(["part", at.name]));
  if (at?.kind === "joint") return pageOf(state, joinPath(["joint", at.name]));
  if (!["mesh", "gear"].includes(at?.kind)) return { kind: "design" };
  const mesh = state.design?.meshes?.find((m) => m.name === at.name);
  const pair = mesh ? pairOf(state, mesh) : state.loadcase?.gear?.[at.name] && at.name;
  return pair ? { kind: "gear", name: pair } : mesh ? { kind: "mesh", name: mesh.name } : { kind: "design" };
}

/** What stands for a page in the model and the list, or null. */
function refOf(state, { kind, name }) {
  if (kind === "body" || kind === "joint" || kind === "mesh") return { kind, name };
  const mesh = kind === "gear" && meshOf(state, name);
  return mesh ? { kind: "mesh", name: mesh.name } : null;
}
const sameRef = (a, b) => a?.kind === b?.kind && a?.name === b?.name;

const own = (object, key) => (Object.hasOwn(object ?? {}, key) ? object[key] : undefined);
const sizeTitle = (p) => cap(p.label && p.label !== p.name ? p.label : nice(p.name).replace(/\./g, " "));

export function mount(root, app) {
  let page = { kind: "design" };
  let choosing = false; // this pane is choosing, so its page stays
  let fresh = true; // another design was opened
  let pending = null;
  let needed = [];
  const together = new Map(); // names of alike ones -> whether they change together, once it was said
  const designed = new Map(); // "use size" -> its value without any change made here
  const reverted = new Set(); // changes taken back that the parts have not been read for
  let seen = {}; // the changes of sizes as last drawn

  const { state } = app;
  const design = () => state.design;
  const lc = () => state.loadcase ?? {};
  const body = (name) => design().bodies.find((b) => b.name === name);
  const joint = (name) => design().joints.find((j) => j.name === name);
  /** What a person called it, or its name in the design. */
  const called = (ref) => {
    const given = app.named?.(ref);
    return given && given !== cap(nice(ref.name)) ? given : nice(ref.name);
  };

  const later = () => (pending ??= setTimeout(render));
  const form = setupForm(root, app, { draw: (now) => (now ? render() : later()), size: useSize, grouped: () => grouped() });
  const { ui, clicks, changes, row, fact, small, group } = form;

  // ---------------------------------------------------------------- alike ones

  const TABLE = { joint: "joint", gear: "gear", body: "part" };
  const twins = () => (TABLE[page.kind] ? alike(state, TABLE[page.kind], page.name) : null);
  function grouped() {
    const found = twins();
    return !!found && (together.get(found.names.join("\n")) ?? agree(state, TABLE[page.kind], found.names));
  }

  /** The values of `name` for the others that are made like it. */
  function spread(table, name) {
    const { names, words } = alike(state, table, name);
    const held = getPath(lc(), joinPath([table, name])) ?? {};
    const places = names.filter((other) => other !== name).map((other) => ({
      path: [table, other],
      value: Object.fromEntries(Object.entries(held).map(([k, v]) => [k, matched(state, table, name, other, v)])),
    }));
    app.change(places, `${cap(words)} the same`);
  }

  function foot() {
    const found = twins();
    if (!found) return "";
    const on = grouped();
    const differ = page.kind === "joint" && !agree(state, "joint", found.names);
    return `<div class="pf-foot" data-key="foot"><label class="check"><input type="checkbox" data-together ${on ? "checked" : ""}>
      <span class="clip">Change ${esc(found.words)} together</span></label>${differ && app.has("alike")
  ? '<button type="button" class="link small" data-do="alike" data-key="same">Make them the same</button>' : ""}</div>`;
  }

  // ---------------------------------------------------------------- links

  const link = (path, words, ref) => `<button type="button" class="link" data-ask="${esc(path)}"${
    ref ? ` data-hover="${ref.kind}" data-name="${esc(ref.name)}"` : ""}>${esc(words)}</button>`;
  const partLink = (name, first) => {
    const words = name === "world" ? "ground" : called({ kind: "body", name });
    return name === "world" ? esc(first ? "Ground" : words) : link(joinPath(["part", name]), first ? cap(words) : words, { kind: "body", name });
  };

  /** A row whose value leads to a page of its own. */
  const go = (path, title, words, { cls = "", tip = "", mark = null } = {}) => `<div class="pf" data-key="${esc(`go-${path}`)}">
    <span class="pf-label clip" ${tip ? `data-tip="${esc(tip)}"` : ""}>${esc(title)}</span>
    <div class="pf-val"><button type="button" class="pf-go" data-ask="${esc(path)}" aria-label="${esc(`${title}: ${words}`)}">
      ${mark ? `<span class="from of-assumed" data-tip="${esc(mark.words)}" aria-hidden="true">\u2248</span>` : ""}<span class="clip ${cls}">${esc(words)}</span>${icon("chevron")}</button></div></div>`;

  // ---------------------------------------------------------------- a part

  const changesOf = (name) => ({ ...own(state.params, useName(name)), ...own(state.params, name) });
  const changedSizes = (b) => (b.params ?? []).filter((p) => own(changesOf(b.name), p.name) !== undefined);

  function note() {
    for (const b of design()?.bodies ?? []) {
      for (const p of b.params ?? []) {
        if (own(changesOf(b.name), p.name) === undefined) designed.set(`${useName(b.name)} ${p.name}`, p.value);
      }
    }
  }

  /** One size of a part, with a slider where the design says how far it may go. */
  function sizeRow(b, p) {
    const typed = own(changesOf(b.name), p.name);
    const key = `${useName(b.name)} ${p.name}`;
    const before = designed.get(key);
    const value = shownSize(typed, p.value, before, reverted.has(key));
    const title = sizeTitle(p);
    const u = printed(p.unit ?? "");
    const words = typeof value === "number" ? String(Number(value.toPrecision(6))) : value;
    if (b.editable === false) return fact(title, `<span class="num">${esc(`${words} ${u}`.trim())}</span>`, `size-${p.name}`);
    const id = `pf-${b.name}.${p.name}`;
    const no = state.refused;
    const refused = useName(no?.part ?? "") === useName(b.name) && no.param === p.name ? no.message : "";
    const data = `data-param="${esc(p.name)}" data-body="${esc(b.name)}" data-unit="${esc(p.unit)}"`;
    const step = p.low != null && p.high != null ? niceStep(p.low, p.high) : null;
    const back = before === undefined ? "Back to the design" : `Back to ${quantity(before, p.unit)}`;
    const mark = typed === undefined ? '<span class="from of-design" data-key="from" data-tip="From the design" aria-hidden="true">=</span>'
      : `<button type="button" class="from back" data-key="from" data-act="size-back" data-value="${esc(p.name)}" tabindex="-1"
          aria-label="${esc(back)}" data-tip="${esc(back)}" data-keys="Alt+Backspace">${icon("undo")}</button>`;
    const said = typed !== undefined && before !== undefined ? `was ${fmt(before)}` : step ? `${fmt(p.low)} to ${fmt(p.high)}` : "";
    const slider = step ? `<input type="range" class="range pf-slide" data-key="slide" ${data} tabindex="-1" aria-hidden="true"
      min="${p.low}" max="${p.high}" step="${step}" value="${esc(value)}">` : "";
    // A size that is a word, such as a thread, is taken as typed.
    const number = typeof value === "number" ? `${form.numbers.attrs(id, p.unit ?? "", !!refused)} ${step ? `data-step="${step}"` : ""}` : "";
    return row(`${useName(b.name)}.${p.name}`, title, `<span class="field ${step ? "slides" : ""} ${ui.flash.has(key) ? "pf-flash" : ""}" data-key="well">
        ${mark}${said ? `<span class="pf-spread clip num" data-key="spread">${esc(said)}</span>` : ""}
        <input type="text" class="num" id="${esc(id)}" data-key="number" ${data} ${number} ${refused ? 'aria-invalid="true"' : ""}
          autocomplete="off" spellcheck="false" value="${esc(words)}"><span class="unit">${esc(u)}</span>${slider}</span>`,
    { id, scrub: !!number, hint: title.length > 15 ? title : "", under: `${number ? form.numbers.line(id) : ""}${refused ? small(refused, "pf-error") : ""}` });
  }

  /** What the part is made of. One choice takes the joints along that had the same. */
  function materialRow(b) {
    const path = joinPath(["part", b.name, "material"]);
    const present = materialOf(lc(), b);
    const changed = present !== b.material;
    const found = !changed ? { from: b.material ? "design" : "", words: "From the design" }
      : { from: "typed", words: "", back: b.material ? { words: `Back to ${nice(b.material)}` } : null };
    const { also } = materialEdits(design(), lc(), b.name, present);
    return row(path, "Material", form.choice(path, [], { inside: form.materials(), value: present ?? "", blank: "Not given", found, attrs: 'data-act="made"' }),
      { under: also.length ? small(`${cap(andMore(also))} ${also.length > 1 ? "go" : "goes"} with it`) : "" });
  }

  function chooseMaterial(name, material) {
    const found = grouped() ? twins().names : [name];
    const all = found.map((n) => materialEdits(design(), lc(), n, material));
    // A joint between two of them is said once.
    const edits = new Map(all.flatMap((x) => x.edits).map((e) => [joinPath(e.path), e]));
    if (edits.size) app.change([...edits.values()], found.length > 1 ? `${cap(twins().words)}, material` : all[0].label);
  }

  /** The mass: as the design gives it, as typed, or as the drawn shape weighs. */
  function massRow(b) {
    const path = joinPath(["part", b.name, "mass"]);
    const typed = getPath(lc(), path);
    const own_ = filled(typed) && typed !== "shape";
    const known = own_ ? null : massOf(app, b);
    const shape = typed === "shape" || b.mass_g == null;
    const found = own_ ? { from: "typed", words: "", back: { words: b.mass_g == null ? "Back to the weight of the shape" : `Back to ${fmt(b.mass_g)} g` } }
      : { from: known == null ? "" : "design", words: shape ? "Worked out from the drawn shape and its material" : "From the design" };
    let under = "";
    if (b.mass_g != null && !own_) {
      const weigh = (value, words) => `<button type="button" class="link small" data-act="weigh" data-value="${value}">${words}</button>`;
      const stays = b.resized || materialOf(lc(), b) !== b.material;
      if (typed === "shape") under = `<span class="pf-line quiet">The design gives ${fmt(b.mass_g)} g. ${weigh("", "Use that")}</span>`;
      else if (stays) under = `<span class="pf-line quiet">This is from the design and stays. ${weigh("shape", "Weigh the new shape")}</span>`;
    }
    return form.quantity(path, "Mass", "g", { found, stored: own_ ? typed : null, used: known == null ? "" : String(Number(converted(known, "g").toPrecision(3))),
      fallback: "not known", under, full: "Mass of the part" });
  }

  function partPage() {
    const b = body(page.name);
    const sizes = (b.params ?? []).map((p) => sizeRow(b, p)).join("");
    const count = changedSizes(b).length + (materialOf(lc(), b) !== b.material);
    const back = count > 1 ? `<div class="pf-add" data-key="all"><button type="button" class="btn plain" data-act="as-designed" data-value="${esc(b.name)}">
      ${icon("undo")}Back to the design, ${count} changes</button></div>` : "";
    const fixed = b.editable === false && b.params?.length
      ? small(`Change these in the files of ${nice(b.name.slice(0, b.name.lastIndexOf(".")))}`, "quiet pf-lone")
      : design().imported ? small("Its sizes are changed in SolidWorks. Save the STEP file again and open it here.", "quiet pf-lone") : "";
    const volume = app.measure(b.name)?.volume_mm3;
    const at = design().joints.filter((j) => [j.parent, j.child].includes(b.name) && !(j.kind === "fixed" && j.parent === "world"));
    const joints = at.length ? group("body:joints", "Joints", at.map((j) => called({ kind: "joint", name: j.name })).join(", "),
      at.map((j) => go(joinPath(["joint", j.name]), cap(called({ kind: "joint", name: j.name })),
        `${KINDS[j.kind]?.[1] ?? "Joint"}, ${j.kind === "fixed" ? "to" : "on"} ${partName(j.parent === b.name ? j.child : j.parent)}`)).join("")) : "";
    return `${materialRow(b)}${sizes}${fixed}${back}${massRow(b)}
      ${volume ? fact("Volume", `<span class="num">${fmt(volume / 1000)} cm\u00b3</span>`) : ""}${form.strength(b.name)}${joints}`;
  }
  const partName = (name) => (name === "world" ? "ground" : called({ kind: "body", name }));

  function useSize(el) {
    const { body: name, param, unit } = el.dataset;
    if (param === undefined) return false;
    const use = useName(name);
    // A size is kept in its own unit: 0.5 in becomes 12.7 mm.
    const read = parseQuantity(el.value, unit);
    const stored = read.kind === "number" ? `${read.number} ${unit}`.trim() : storedText(el.value, unit);
    if (stored === undefined) sizeBack(name, param);
    else {
      const drawn = el.getAttribute("value");
      if (parseFloat(stored) !== Number(drawn) && stored !== drawn) {
        reverted.delete(`${use} ${param}`);
        app.setParam(use, param, stored);
        seen = state.params;
      }
    }
    render();
    return true;
  }

  /** Take the change of a size back, from the use and from the copy itself. */
  function sizeBack(name, param) {
    for (const at of new Set([useName(name), name])) {
      if (own(own(state.params, at), param) !== undefined) app.setParam(at, param, undefined);
    }
    reverted.add(`${useName(name)} ${param}`);
    seen = state.params;
  }

  // ---------------------------------------------------------------- a joint, a gear pair

  function drivenBy(j) {
    const drive = lc().drive ?? {};
    if (drive.joint === j.name) return link("drive.joint", driveSummary(drive, design()).replace(/^[^,]*, /, "Motor, ") || "Motor");
    return j.follows ? link(joinPath(["joint", j.follows]), called({ kind: "joint", name: j.follows }), { kind: "joint", name: j.follows }) : "The rest of the mechanism";
  }

  function jointPage() {
    const j = joint(page.name);
    const span = j.limit && `${fmt(j.limit[0])} to ${quantity(j.limit[1], j.kind === "prismatic" ? "mm" : "deg")}`;
    const [, words] = KINDS[j.kind] ?? [null, "Of a kind that cannot be tested yet"];
    const motion = j.kind === "fixed" ? "" : group("joint:motion", "Motion", `${words.toLowerCase()}, ${span || "no limit"}`,
      `${fact("Moves", esc(words))}${fact("Travel", span ? `<span class="num">${esc(span)}</span>` : "No limit given")}${fact("Driven by", drivenBy(j))}`);
    return `${form.joint(j)}${motion}`;
  }

  const teethOf = (name) => body(name)?.gear?.teeth;
  function gearPage() {
    return `${form.gear(page.name)}${removal("remove-gear", page.name, "Take this gear pair out")}`;
  }
  function meshPage() {
    const m = design().meshes.find((x) => x.name === page.name);
    const teeth = [teethOf(m.part_a), teethOf(m.part_b)];
    return `${teeth.every(Boolean) ? fact("Teeth", `<span class="num">${teeth.map(fmt).join(" and ")}</span>`) : ""}
      ${fact("Kind", m.internal ? "One inside the other" : "Side by side")}${small("The teeth of this pair are not checked", "quiet pf-lone")}
      <div class="pf-add" data-key="check"><button type="button" class="btn plain" data-act="check-mesh" data-value="${esc(m.name)}">${icon("plus")}Check this gear pair</button></div>`;
  }
  function beltPage() {
    return `${form.belt(page.name)}${removal("remove-belt", page.name, "Take this drive out")}`;
  }
  function beltsPage() {
    const found = drives(lc()).map((d) => go(d.path, cap(nice(d.name)), d.type));
    return `${found.join("") || small("None yet", "quiet pf-lone")}
      <div class="pf-add" data-key="add"><button type="button" class="btn plain" data-do="belts">${icon("plus")}Add a belt or chain</button></div>`;
  }
  function gearsPage() {
    const pairs = Object.entries(lc().gear ?? {}).map(([name, t]) => go(joinPath(["gear", name]), cap(nice(name)),
      [t.joint_a, t.joint_b].filter(Boolean).map((n) => called({ kind: "joint", name: n })).join(" and ") || "not said yet"));
    const loose = (design().meshes ?? []).filter((m) => !pairOf(state, m)).map((m) => `<div class="pf" data-key="${esc(`mesh-${m.name}`)}">
      <span class="pf-label clip">${esc(cap(nice(m.name)))}</span><div class="pf-val"><button type="button" class="pf-go" data-act="see-mesh" data-value="${esc(m.name)}">
      <span class="clip quiet">not checked</span>${icon("chevron")}</button></div></div>`);
    return `${[...pairs, ...loose].join("") || small("None yet", "quiet pf-lone")}
      <div class="pf-add" data-key="add"><button type="button" class="btn plain" data-do="gears">${icon("plus")}Add a gear pair</button></div>`;
  }

  const removal = (act, value, words) => `<div class="pf-add last" data-key="remove"><button type="button" class="btn plain" data-act="${act}" data-value="${esc(value)}">${icon("close")}${words}</button></div>`;

  // ---------------------------------------------------------------- the design

  function designPage() {
    const { bodies, joints, main, name, imported } = design();
    const files = new Set(bodies.map((b) => b.part)).size;
    const moving = joints.filter((j) => j.kind !== "fixed").length;
    const pairs = new Set([...(design().meshes ?? []).map((m) => m.name)]).size || Object.keys(lc().gear ?? {}).length;
    const out = lc().output;
    const target = out?.joint ? [called({ kind: "joint", name: out.joint }), said(out.travel, joint(out.joint)?.kind === "prismatic" ? "mm" : "deg", design())].filter(Boolean).join(", ") : "";
    const near = (test) => (needed.some(test) ? { cls: "near" } : {});
    const { duty = {}, gravity } = lc();
    const rests = filled(duty.runs_for) || filled(duty.rests_for);
    const pull = gravity === false ? "" : origin(state, "gravity.strength");
    return `${fact("File", esc(String(main ?? name).split(/[\\/]/).pop()))}
      ${fact("Parts", `${bodies.length}${files < bodies.length ? `, from ${files} file${files === 1 ? "" : "s"}` : ""}`)}
      ${fact("Joints", joints.length ? `${joints.length}, ${moving || "none"} of them move${moving === 1 ? "s" : ""}` : "None yet")}
      ${pairs || bodies.filter(isToothed).length > 1 ? go("gear", "Gear pairs", String(pairs || "None yet"), near((p) => p.startsWith("gear"))) : ""}
      ${imported ? small("Sizes are changed in SolidWorks. Save the STEP file again and open it here: the joints and the setup are kept.", "quiet pf-lone") : ""}
      <h3 class="pf-sec" data-key="test">Test</h3>
      ${go("drive.joint", "Driven", driven(), near((p) => p.startsWith("drive")))}
      ${go("output.joint", "Should move", target ? cap(target) : "Not said", target ? {} : { cls: "quiet" })}
      ${go("load", "Loads", loadsSaid(), near((p) => p.startsWith("load")))}
      ${form.life()}
      ${state.schema.duty?.runs_for ? go("duty.runs_for", "It runs", rests ? cap(runsShort(duty)) : "All the time", near((p) => /^duty\.r/.test(p))) : ""}
      ${form.ambient("Room")}${form.down()}
      ${pull ? go("gravity.strength", "Gravity", valueText(state, "gravity.strength"), { mark: pull.from === "assumed" ? pull : null }) : ""}`;
  }
  const runsShort = (duty) => dutySummary({ runs_for: duty.runs_for, rests_for: duty.rests_for }) || "with rests";
  const driven = () => {
    const { joint: name } = lc().drive ?? {};
    if (!name) return "Choose a joint";
    const pace = needed.some((p) => p.startsWith("drive.s")) ? "no speed" : driveSummary(lc().drive, design()).split(", ")[1];
    return [cap(called({ kind: "joint", name })), pace].filter(Boolean).join(", ");
  };
  const loadsSaid = () => (lc().no_external_load ? "Nothing pushes on it" : lc().load?.length ? cap(loadSummary(lc(), design())) : "Not said");

  // ---------------------------------------------------------------- the pane

  /** Icon, name, and what it is; at the right the menu, or the way back to the design. */
  function who() {
    const { kind, name } = page;
    const between = (a, b, word) => `${partLink(a)} ${word} ${partLink(b)}`;
    const mark = (n) => `<span class="pf-mark">${icon(n)}</span>`;
    let [sign, title, second] = ["", "", ""];
    if (kind === "design") [sign, title, second] = [mark("part"), design().name, "design"];
    else if (kind === "body") {
      const b = body(name);
      const colour = makeMaterial(b, design().bodies.indexOf(b)).userData.color.getHexString();
      [sign, title, second] = [`<span class="pf-mark"><i style="--part:#${colour}"></i></span>`, called({ kind, name }), esc(b.part ?? "")];
    } else if (kind === "joint") {
      const j = joint(name);
      [sign, title, second] = [mark(lc().drive?.joint === name ? "motor" : KINDS[j.kind]?.[0] ?? "joint"), called({ kind, name }), between(j.parent, j.child, "to")];
    } else if (kind === "gear" || kind === "mesh") {
      const m = kind === "mesh" ? design().meshes.find((x) => x.name === name) : meshOf(state, name);
      [sign, title, second] = [mark("gear"), /^mesh(_\d+)?$/.test(name) ? "Gear pair" : nice(name), m ? between(m.part_a, m.part_b, "and") : ""];
    } else if (kind === "belt") {
      [sign, title, second] = [mark("gear"), nice(name), esc(typeName(lc().belt?.[name]?.type).toLowerCase())];
    } else {
      [sign, title] = [mark(PAGES[kind][0]), PAGES[kind][1]];
      if (kind === "load") {
        const all = lc().load;
        [title, second] = [nice(all[name].name ?? `load ${name + 1}`), all.length > 1 ? link("load", `one of ${all.length} loads`) : link("load", "load")];
      }
    }
    const chosen = state.selected;
    const right = chosen ? `<button type="button" class="btn square" data-menu aria-haspopup="menu" aria-label="More for ${esc(title)}" data-tip="More">${icon("more")}</button>`
      : kind === "design" ? "" : `<button type="button" class="btn square" data-close aria-label="Back to the design" data-tip="Back to the design" data-keys="Escape">${icon("close")}</button>`;
    const plain = title.length > 30 ? `data-tip="${esc(cap(title))}"` : "";
    return `<div class="pf-who" data-key="who">${sign}<strong class="clip" ${plain}>${esc(cap(title))}</strong><span class="clip quiet small grow">${second}</span>${right}</div>`;
  }

  const DRAW = { design: designPage, body: partPage, joint: jointPage, gear: gearPage, mesh: meshPage, gears: gearsPage,
    belt: beltPage, belts: beltsPage,
    drive: form.drive, output: form.output, duty: form.duty, room: form.room,
    loads: () => form.loads((path, _, title, words) => go(path, title, words)),
    load: () => `${form.load(page.name)}${removal("remove-load", page.name, "Take this load out")}` };

  /** Whether what the page is about is still there. */
  const there = ({ kind, name }) => ({ body: () => body(name), joint: () => joint(name), gear: () => lc().gear?.[name],
    belt: () => lc().belt?.[name],
    mesh: () => design().meshes?.some((m) => m.name === name), load: () => lc().load?.[name] }[kind] ?? (() => true))();

  function render() {
    clearTimeout(pending);
    pending = null;
    if (!design() || !state.schema) {
      countOn(root, 0);
      morph(root, `<div class="pane-head" data-key="head"><h2 class="grow">Properties</h2></div>
        <p class="pf-lone quiet" data-key="empty">Open a design to see what it is made of.</p>`);
      return;
    }
    if (!there(page)) page = pageFor(state, state.selected?.kind === page.kind && state.selected.name === page.name ? null : state.selected);
    const { missing } = form.begin();
    needed = missing;
    countOn(root, missing.length);
    const sheet = DRAW[page.kind]();
    morph(root, `<div class="pane-head" data-key="head"><h2 class="grow">Properties</h2><span role="status">${missing.length
      ? `<button type="button" class="link near small" data-do="nextopen">${missing.length} needed</button>` : ""}</span></div>${who()}
      <div class="scroll pf-sheet" data-key="${esc(`${page.kind} ${page.name ?? ""}`)}">${sheet}</div>${foot()}`);
    for (const input of root.querySelectorAll(".range")) fillRange(input);
  }

  /** Show a page, and choose what it is about in the model and the list as well. */
  function show(to) {
    page = to;
    const ref = refOf(state, to);
    if (sameRef(ref, state.selected)) return;
    // A failure that is chosen has its place on this page, and stays chosen.
    if (state.selected?.kind === "mode" && sameRef(pageFor(state, state.selected), to)) return;
    choosing = true;
    app.select(ref);
    choosing = false;
  }

  // ---------------------------------------------------------------- coming to a field

  function find(path) {
    const keys = splitPath(path);
    for (let n = keys.length; n > 1 || n === keys.length; n--) {
      if (!n) break;
      const at = CSS.escape(joinPath(keys.slice(0, n)));
      const el = root.querySelector(`.pf-sheet :is(input, select, button)[data-path="${at}"]`) ?? root.querySelector(`.pf-sheet [data-path="${at}"] :is(input, select)`);
      if (el) return el;
    }
    const [part, param] = keys;
    const size = param && root.querySelector(`.pf-sheet input[data-param="${CSS.escape(keys.slice(1).join("."))}"]:not([type="range"])`);
    return size && useName(size.dataset.body) === useName(part) ? size : root.querySelector(".pf-sheet :is(input:not([tabindex='-1']), select, .btn, .pf-go)");
  }

  function goto(path, focus = true) {
    if (!design() || !state.schema) return;
    show(pageOf(state, path));
    render();
    let el = find(path);
    // Open what the field is folded into.
    let folded = false;
    for (let fold = el?.closest("details:not([open])"); fold; fold = fold.parentElement.closest("details:not([open])")) {
      ui.open[fold.dataset.key] = true;
      folded = true;
    }
    if (folded) {
      render();
      el = find(path);
    }
    if (!el) return;
    reveal(el.closest(".pf") ?? el, true);
    if (focus) el.focus({ preventScroll: true });
  }

  // With something still needed there is nothing to ask the server: go there instead.
  const run = app.run;
  app.run = (...args) => {
    const [first] = design() && state.schema ? progress(state.asks, lc(), state.schema, form.sweeping(), design()).open : [];
    if (!first) return run.apply(app, args);
    app.emit("ask", { path: first });
    app.say(`${fieldName(first, design(), state.schema, lc())}: needed before the test`);
  };

  // ---------------------------------------------------------------- what a change from elsewhere changed

  const shownValues = () => new Map([...root.querySelectorAll(".pf-sheet :is(input, select)[data-path]")].map((el) => [el.dataset.path,
    el.type === "checkbox" ? String(el.checked) : el.dataset.full !== undefined ? `${el.dataset.full} ${el.getAttribute("value")}` : el.value]));

  /** Light up once what differs from `before`, or the heading that hides it. */
  function flashChanged(before, drawn) {
    const now = state.params ?? {};
    for (const use of new Set([...Object.keys(seen ?? {}), ...Object.keys(now)])) {
      const [was, is] = [own(seen, use) ?? {}, own(now, use) ?? {}];
      for (const name of new Set([...Object.keys(was), ...Object.keys(is)])) {
        if (own(was, name) === own(is, name)) continue;
        const key = `${useName(use)} ${name}`;
        ui.flash.add(key);
        reverted[own(is, name) === undefined ? "add" : "delete"](key);
      }
    }
    seen = now;
    render();
    // Another page has other fields, and none of them changed.
    if (drawn === `${page.kind} ${page.name ?? ""}`) {
      for (const [path, v] of shownValues()) {
        if ((before.get(path) ?? "") === v) continue;
        const fold = root.querySelector(`.pf-sheet [data-path="${CSS.escape(path)}"]`).closest("details:not([open])");
        ui.flash.add(fold ? fold.dataset.key : path);
      }
    }
    if (!ui.flash.size) return;
    render();
    setTimeout(() => {
      ui.flash.clear();
      later();
    }, 1600);
  }

  // ---------------------------------------------------------------- actions

  const formBack = clicks.back;
  Object.assign(clicks, {
    back: (el) => {
      const [table, name, key] = splitPath(el.dataset.value);
      if (table === "part" && key === "material") chooseMaterial(name, body(name).material);
      else formBack(el);
    },
    "size-back": (el) => sizeBack(page.name, el.dataset.value),
    "as-designed": (el) => {
      const b = body(el.dataset.value);
      const edits = changedSizes(b).flatMap((p) => [...new Set([useName(b.name), b.name])]
        .filter((at) => own(own(state.params, at), p.name) !== undefined).map((part) => ({ part, param: p.name, value: undefined })));
      if (b.material && materialOf(lc(), b) !== b.material) edits.push(...materialEdits(design(), lc(), b.name, b.material).edits);
      app.change(edits, `${cap(nice(b.name))}, as in the design`);
    },
    weigh: (el) => app.change([{ path: ["part", page.name, "mass"], value: el.dataset.value || undefined }], `${cap(nice(page.name))}, mass`),
    "remove-load": (el) => {
      const [gone] = lc().load.slice(Number(el.dataset.value));
      const rest = lc().load.filter((l) => l !== gone);
      page = { kind: "loads" };
      app.change([{ path: ["load"], value: rest.length ? rest : undefined }], `${cap(nice(gone.name ?? "load"))} taken out`);
    },
    "remove-gear": (el) => {
      page = { kind: "gears" };
      app.change([{ path: ["gear", el.dataset.value], value: undefined }], `${cap(nice(el.dataset.value))} no longer checked`);
      show(page);
    },
    "remove-belt": (el) => {
      page = { kind: "belts" };
      app.change([{ path: ["belt", el.dataset.value], value: undefined }], `${cap(nice(el.dataset.value))} taken out`);
      show(page);
    },
    "check-mesh": (el) => {
      const m = design().meshes.find((x) => x.name === el.dataset.value);
      let name = m.name;
      for (let n = 2; lc().gear?.[name]; n++) name = `${m.name}_${n}`;
      app.change([{ path: ["gear", name], value: { joint_a: m.joint_a, joint_b: m.joint_b } }], `${cap(nice(name))} checked`);
      show({ kind: "gear", name });
    },
    "see-mesh": (el) => show({ kind: "mesh", name: el.dataset.value }),
  });
  changes.made = (el) => chooseMaterial(page.name, el.value);

  root.addEventListener("click", (event) => {
    const el = event.target.closest("[data-ask], [data-menu], [data-close]");
    if (!el) return;
    if (el.dataset.ask !== undefined) app.emit("ask", { path: el.dataset.ask, focus: event.detail === 0 || undefined });
    else if (el.dataset.menu !== undefined) openMenu(el, menuOf(app, MENUS[{ body: "body", mode: "mode" }[state.selected.kind] ?? "joint"]));
    else {
      page = { kind: "design" };
      render();
      root.querySelector(".pf-sheet button")?.focus({ preventScroll: true });
    }
  });
  root.addEventListener("change", (event) => {
    const el = event.target;
    if (el.dataset.together !== undefined) {
      together.set(twins().names.join("\n"), el.checked);
      render();
    } else if (el.dataset.param !== undefined && el.dataset.number === undefined && el.type !== "range") useSize(el);
  });
  root.addEventListener("input", (event) => {
    if (event.target.type === "range") useSize(event.target);
  });

  let hovering = null;
  const hover = (event) => {
    const el = event.target.closest?.("[data-hover]") ?? null;
    if (el === hovering) return;
    hovering = el;
    app.hover(el && { kind: el.dataset.hover, name: el.dataset.name });
  };
  root.addEventListener("pointerover", hover);
  root.addEventListener("focusin", hover);
  root.addEventListener("pointerleave", () => {
    if (hovering) app.hover(null);
    hovering = null;
  });

  // ---------------------------------------------------------------- what the rest of the program does

  app.on("select", (ref) => {
    if (choosing) return;
    page = pageFor(state, ref);
    render();
  });
  app.on("ask", ({ path }) => goto(path));
  app.on("design", (change) => {
    if (change?.fresh) {
      form.restart();
      together.clear();
      designed.clear();
      page = { kind: "design" };
      seen = state.params;
      fresh = true;
    }
    reverted.clear();
    note();
    later();
  });
  app.on("loadcase", (change) => {
    ui.moving = [];
    // A change that names no field came from elsewhere: Apply, undo or redo.
    if (!change && !fresh && design()) {
      const before = shownValues();
      form.forget();
      flashChanged(before, root.querySelector(".pf-sheet")?.dataset.key);
    } else later();
    fresh = false;
  });
  app.on("motion", (motion) => {
    if (motion) ui.moving = [];
    later();
  });
  app.on("error", (error) => {
    if (!state.problems?.length) ui.moving = error?.problems ?? [];
    const first = state.errorIn === "test" && (state.problems ?? []).map(linkProblem).find(Boolean);
    if (first) goto(first, false);
    else later();
  });
  for (const event of ["result", "busy", "view", "solids", "names"]) app.on(event, later);

  /** The part that is chosen, at the field that `path` names. */
  const ofPart = (key) => () => app.emit("ask", { path: joinPath(["part", state.selected.name, key]) });
  app.provide("sizes", () => {
    const first = body(state.selected.name).params?.[0];
    app.emit("ask", { path: first ? joinPath([useName(state.selected.name), first.name]) : joinPath(["part", state.selected.name]) });
  });
  app.provide("material", ofPart("material"));
  app.provide("mass", ofPart("mass"));
  app.provide("output", () => app.emit("ask", { path: "output.joint" }));
  app.provide("alike", {
    can: () => {
      const { name } = state.selected;
      const found = alike(state, "joint", name);
      if (!found) return "No other joint is like it";
      if (!lc().joint?.[name]?.type) return "Say what kind of joint it is first";
      return !agree(state, "joint", found.names) || "They have the same values already";
    },
    run: () => spread("joint", state.selected.name),
  });

  note();
  render();
}
