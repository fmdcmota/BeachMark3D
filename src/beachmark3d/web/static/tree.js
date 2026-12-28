// The model tree: parts, joints, what is known about the selected one and what was not read.
import { fillRange } from "./controls.js";
import { morph, reveal } from "./dom.js";
import { icon } from "./icons.js";
import { makeMaterial } from "./material.js";
import { numberFields } from "./number-field.js";
import { joinPath, parseQuantity, spoken, storedText } from "./setup-fields.js";
import { cap, esc, fmt, nice, prose, quantity, times, unit as printed } from "./text.js";
import { rampCss, risk, stateClass } from "./theme.js";
import { massOf, materialEdits, materialOf } from "./words.js";

const KINDS = {
  revolute: ["turn", "Turns"],
  prismatic: ["slide", "Slides"],
  cylindrical: ["turn-slide", "Turns and slides"],
  pin_slot: ["turn-slide", "Turns and slides"],
  ball: ["joint", "Turns every way"],
  fixed: ["fixed", "Fixed"],
  gear: ["gear", "Gear pair"],
  rides: ["turn-slide", "Rides on"],
};
const MANY = 12; // rows before there is a filter
const PAIRS = 6; // overlaps written out
const MOTOR = { "drive.stall": "Motor stalls", "drive.jam": "Friction locks the mechanism" };

/**
 * The lowest reserve of each joint and part. A reserve without limit is Infinity.
 * Returns {joint: Map, body: Map, pair: Map by "where part" for gear meshes,
 * motor: Map by driven joint of {r, words}, gaps: Map by name of what could not be checked there}.
 */
export function worstReserves(result) {
  const out = { joint: new Map(), body: new Map(), pair: new Map(), motor: new Map(), gaps: new Map() };
  const report = result?.report;
  const lower = (map, key, r) => {
    if (key && !(map.get(key) <= r)) map.set(key, r);
  };
  for (const row of report?.ranking ?? []) {
    const r = row.reserve?.unlimited?.median ? Infinity : row.reserve?.median;
    if (r == null) continue;
    const place = result.places?.[row.mode];
    // The motor counts on the joint it turns, and on neither of the parts there.
    if (Object.hasOwn(MOTOR, row.mode)) {
      const joint = report.loads?.drive?.joint ?? place?.name;
      if (joint && !(out.motor.get(joint)?.r <= r)) out.motor.set(joint, { r, words: MOTOR[row.mode] });
      continue;
    }
    lower(out.joint, place && place.kind !== "body" ? place.name : row.where, r);
    lower(out.body, place?.body ?? row.part, r);
    lower(out.pair, `${row.where} ${row.part}`, r);
  }
  for (const n of report?.not_assessed ?? []) {
    const why = [n.title, n.reason].filter(Boolean).join(": ");
    const driven = n.where === "drive" ? report.loads?.drive?.joint : null;
    for (const name of [...(n.names ?? [n.where]), ...(driven ? [driven] : [])]) {
      out.gaps.set(name, [...(out.gaps.get(name) ?? []), why].filter(Boolean));
    }
  }
  return out;
}

/** The lowest reserve of each part, counting every joint that it is one side of. */
export function partReserves(joints, worst) {
  const out = new Map(worst.body);
  for (const joint of joints) {
    const r = worst.joint.get(joint.name);
    if (r === undefined) continue;
    for (const part of [joint.parent, joint.child]) {
      if (part !== "world" && !(out.get(part) <= r)) out.set(part, r);
    }
  }
  return out;
}

/**
 * The reserve of a row: the number with its place on the heat scale, then a mark where not
 * everything could be checked. Results that are out of date lose their state colours.
 * `reserves` and `gaps` are maps by name, as from worstReserves.
 */
export function reserveCell(name, reserves, gaps, stale = false, words = "") {
  const r = reserves.get(name);
  const why = (gaps.get(name) ?? []).join(". ");
  if (r === undefined) {
    return `<span class="tree-res" data-tip="${esc(why || "Nothing here could be checked")}">
      <span class="unknown">not assessed</span></span><span></span>`;
  }
  const text = r === Infinity ? "no limit" : times(r);
  const dot = stale ? '<i class="tree-dot old"></i>'
    : `<i class="tree-dot" style="background:${rampCss(risk(r))}"></i>`;
  const tip = esc(`Partly assessed. ${why}`);
  const partly = gaps.has(name)
    ? `<span class="tree-partly" role="img" aria-label="${tip}" data-tip="${tip}">?</span>`
    : "<span></span>";
  return `<span class="tree-res num"${words ? ` data-tip="${esc(words)}"` : ""}><span class="${stale ? "quiet" : stateClass(r)}">${text}</span>${dot}</span>${partly}`;
}

/** A slider step near a two hundredth of the range: 1, 2 or 5 times a power of ten. */
export function niceStep(low, high) {
  const raw = (high - low) / 200;
  if (!(raw > 0)) return 1;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const lead = [1, 2, 5, 10].find((n) => n * unit >= raw * 0.999);
  return Number((lead * unit).toPrecision(1));
}

/** The joints' reserves with the motor's counted in. */
export function jointReserve(name, worst) {
  const own = worst.joint.get(name);
  const motor = worst.motor.get(name);
  if (!motor || own < motor.r) return { reserves: worst.joint, tip: "" };
  return { reserves: new Map([[name, motor.r]]), tip: motor.words };
}

/** What a size is called in the list: its label, or else its name as words. */
const sizeTitle = (name, label) => cap(label && label !== name ? label : nice(name).replace(/\./g, " "));

/** A size as named in a sentence: "the rod's thickness". */
export function sizeName(app, part, param) {
  const body = app.state.design?.bodies.find((b) => b.name === part);
  const title = sizeTitle(param, body?.params?.find((p) => p.name === param)?.label);
  // Letters that stand for something keep their capitals: "M3 hole", "OD".
  const words = title.replace(/\b[A-Z](?=[a-z]|\b(?![A-Z0-9]))/g, (c) => c.toLowerCase());
  return `the ${nice(part)}'s ${words}`;
}

/** The lower of the two gears of a mesh, keyed by the mesh's name. */
export function meshReserve(mesh, worst) {
  const found = [mesh.part_a, mesh.part_b]
    .map((part) => worst.pair.get(`${mesh.name} ${part}`))
    .filter((r) => r !== undefined);
  return new Map(found.length ? [[mesh.name, Math.min(...found)]] : []);
}

/** The row that stands for a ref: a failure is shown on the part or joint where it happens. */
export function rowRef(ref, places) {
  if (ref?.kind !== "mode") return ref ?? null;
  const place = places?.[ref.name];
  if (!place) return null;
  if (place.kind === "body") return { kind: "body", name: place.body };
  return { kind: place.kind === "mesh" ? "mesh" : "joint", name: place.name };
}

/** The name a part is used under: the copies of one use are changed together. */
export const useName = (body) => body.replace(/\[\d+\]$/, "");

/**
 * The value of a size as shown: what was typed, or else what the server drew. After a change is
 * taken back, and until the parts are read again, the drawn value is still the changed one.
 */
export function shownSize(typed, drawn, designed, reverted) {
  if (typed === undefined) return reverted && designed !== undefined ? designed : drawn;
  return Number.isNaN(parseFloat(typed)) ? typed : parseFloat(typed);
}

const isGround = (joint) => joint.parent === "world" && joint.name.endsWith(".ground");
const partName = (name) => (name === "world" ? "Ground" : nice(name));
const dashed = (words) => `<span class="unknown">${words}</span>`;

export function mount(root, app) {
  const hidden = app.state.hidden;
  const designed = new Map(); // "use size" -> its value without any change made here
  const reverted = new Set(); // changes taken back that the parts have not been read for
  const colours = new Map(); // part -> the colour it has in the model
  const flash = new Set(); // "part size" changed from elsewhere, by Apply or undo
  let seen = {}; // the changes of sizes as last drawn
  const open = { parts: true, joints: true, notes: false };
  let filter = "";
  let own = false;
  root.classList.add("tree");

  const design = () => app.state.design;
  // Looked up as a Map, because a part or a size may be called "constructor".
  const held = (object, key) => (Object.hasOwn(object ?? {}, key) ? object[key] : undefined);
  const changes = (body) => new Map(Object.entries({
    ...held(app.state.params, useName(body)), ...held(app.state.params, body) }));
  const current = (kind, name) =>
    app.state.selected?.kind === kind && app.state.selected.name === name;

  function note() {
    colours.clear();
    (design()?.bodies ?? []).forEach((body, i) => {
      colours.set(body.name, `#${makeMaterial(body, i).userData.color.getHexString()}`);
      for (const p of body.params ?? []) {
        if (!changes(body.name).has(p.name)) designed.set(`${useName(body.name)} ${p.name}`, p.value);
      }
    });
  }

  /** What has been changed of a part's sizes, with the values as drawn. */
  const changed = (body) => (body.params ?? []).filter((p) => changes(body.name).has(p.name));

  function size(body, p) {
    const typed = changes(body.name).get(p.name);
    const key = `${useName(body.name)} ${p.name}`;
    const before = designed.get(key);
    const value = shownSize(typed, p.value, before, reverted.has(key));
    const id = `tree-${body.name}.${p.name}`;
    const no = app.state.refused;
    const refused = useName(no?.part ?? "") === useName(body.name) && no.param === p.name ? no : null;
    const title = sizeTitle(p.name, p.label);
    const data = `data-param="${esc(p.name)}" data-body="${esc(body.name)}" data-unit="${esc(p.unit)}"`;
    const back = before === undefined ? "the design's value" : esc(quantity(before, p.unit));
    if (body.editable === false) {
      return `<div class="tree-size" data-key="${esc(id)}"><span class="tree-label" title="${esc(title)}">${esc(title)}</span>
        <span class="tree-fixed num">${esc(typeof value === "number" ? fmt(value) : value)}
          <span class="unit">${esc(printed(p.unit ?? ""))}</span></span><span></span></div>`;
    }
    const step = p.low != null && p.high != null ? niceStep(p.low, p.high) : null;
    const slider = step
      ? `<input type="range" class="range" data-key="slide" ${data} aria-label="${esc(title)}" min="${p.low}" max="${p.high}"
          step="${step}" value="${esc(value)}">`
      : "";
    const undo = typed === undefined ? "" : `<button type="button" class="btn square tree-undo" data-key="reset"
      data-reset="${esc(p.name)}" data-body="${esc(body.name)}" data-tip="Back to ${back}"
      aria-label="Undo the change of ${esc(title)}, back to ${back}">${icon("undo")}</button>`;
    // A size that is a word, such as a thread, is taken as typed.
    const number = typeof value === "number" ? `${numbers.attrs(id, p.unit ?? "", !!refused)} ${step ? `data-step="${step}"` : ""}` : "";
    return `<div class="tree-size" data-key="${esc(id)}">
      <label for="${esc(id)}" data-key="label" data-scrub title="${esc(title)}">${esc(title)}</label>
      <span class="field ${flash.has(key) ? "tree-flash" : ""}" data-key="field"><span class="tree-was quiet small num" data-key="was">${
  typed === undefined || before === undefined ? "" : esc(fmt(before))}</span><input class="num" type="text" autocomplete="off" spellcheck="false"
        data-key="number" id="${esc(id)}" ${data} ${number} ${refused ? 'aria-invalid="true"' : ""} value="${esc(value)}">${
  `<span class="unit">${esc(printed(p.unit ?? ""))}</span>`}</span>
      <span class="tree-after" data-key="after">${undo}</span>${slider}${number ? numbers.line(id) : ""}${
  refused ? `<p class="problem small" data-key="refused">${esc(refused.message)}</p>` : ""}</div>`;
  }

  /** Mass and volume, as far as the file or the drawn solid can say. */
  function measured(body) {
    const volume = app.measure(body.name)?.volume_mm3;
    const mass = massOf(app, body);
    const facts = [
      mass != null && `Mass ${fmt(mass)} g`,
      volume && `Volume ${fmt(volume / 1000)} cm³`,
    ].filter(Boolean);
    return facts.length
      ? `<p class="tree-facts quiet small num" data-key="measured">${facts.join(" · ")}</p>` : "";
  }

  /** What the part is made of, the design's own marked; one choice takes its joints along. */
  function material(body) {
    const table = app.state.schema?.materials;
    if (!table) return "";
    const present = materialOf(app.state.loadcase, body);
    const families = {};
    for (const m of table) (families[m.family] ??= []).push(m.name);
    const option = (value, text) => `<option value="${esc(value)}" ${value === present ? "selected" : ""}>${esc(text)}</option>`;
    const words = (name) => `${nice(name)}${name === body.material ? " (design)" : ""}`;
    const strange = present && !table.some((m) => m.name === present)
      ? option(present, `${words(present)} (not in the table)`) : "";
    const none = present ? "" : option("", "no material");
    const own = present !== body.material;
    const back = `Back to ${nice(body.material ?? "none")}`;
    const undo = own && body.material ? `<button type="button" class="btn square tree-undo" data-key="reset"
      data-material="${esc(body.name)}" data-tip="${esc(back)}" aria-label="${esc(`${back}, the design's material`)}">${icon("undo")}</button>` : "";
    const { also } = materialEdits(design(), app.state.loadcase, body.name, present);
    const id = `tree-${body.name}-material`;
    return `<div class="tree-size tree-made" data-key="material">
      <label for="${esc(id)}">Material</label>
      <select class="select ${flash.has(`${body.name} material`) ? "tree-flash" : ""}" id="${esc(id)}" data-made="${esc(body.name)}">
        ${none}${strange}${Object.entries(families).map(([family, names]) => `<optgroup label="${esc(cap(nice(family)))}">
          ${names.map((n) => option(n, words(n))).join("")}</optgroup>`).join("")}</select>
      <span class="tree-after" data-key="after">${undo}</span></div>
      ${own ? `<p class="tree-facts tree-note quiet small" data-key="was">${esc(`${nice(present)}, was ${nice(body.material ?? "none")}`)}</p>` : ""}
      ${also.length ? `<p class="tree-facts tree-note quiet small" data-key="also">Also changes: ${esc(also.join(", "))}</p>` : ""}`;
  }

  function chooseMaterial(part, name) {
    const { edits, label } = materialEdits(design(), app.state.loadcase, part, name);
    if (edits.length) app.change(edits, label);
    render();
  }

  /** A mass written in the design does not follow a change: say so, and offer the shape's. */
  function weight(body) {
    if (body.mass_g == null) return "";
    const typed = app.state.loadcase?.part?.[body.name]?.mass;
    const stays = body.resized || materialOf(app.state.loadcase, body) !== body.material;
    if (typed !== "shape" && (typed !== undefined || !stays)) return "";
    const given = `${fmt(body.mass_g)} g`;
    const [said, value, words] = typed === "shape"
      ? [`Weighed from the drawn shape, not the design's ${given}.`, "", "Use the design's mass"]
      : [`The design gives this part a mass of ${given}, which stays.`, "shape", "Use the mass of the shape"];
    return `<p class="tree-facts tree-note quiet small" data-key="weight">${esc(said)}
      <button type="button" class="link" data-weigh="${esc(body.name)}" data-mass="${value}">${words}</button></p>`;
  }

  function sizes(body) {
    const made = materialOf(app.state.loadcase, body) !== body.material;
    const all = changed(body).length + made > 1
      ? `<div class="tree-all" data-key="all"><button type="button" class="link small" data-undo-all="${esc(body.name)}">Undo all</button></div>`
      : "";
    return `<div class="tree-detail" role="group" aria-label="Sizes of ${esc(nice(body.name))}" data-key="detail">
      ${material(body)}${body.imported ? '<p class="tree-facts tree-note quiet small" data-key="imported">The sizes of an imported part are changed in SolidWorks. Save the STEP file again and open it.</p>' : ""}${(body.params ?? []).map((p) => size(body, p)).join("")}${all}${body.editable === false && body.params?.length
  ? `<p class="tree-facts quiet small" data-key="fixed">Fixed here: change these in the files of the sub-assembly ${
    esc(nice(body.name.slice(0, body.name.lastIndexOf("."))))}.</p>` : ""}${measured(body)}${weight(body)}</div>`;
  }

  // `first` for a name that starts its cell or line.
  const partLink = (name, first) => {
    const words = esc(first ? cap(partName(name)) : partName(name));
    return name === "world" ? words : `<button type="button" class="link" data-go="${esc(name)}">${words}</button>`;
  };

  function facts(list, path, link) {
    return `<div class="tree-detail" data-key="detail"><dl class="small">${
      list.filter(Boolean).map(([term, what]) => `<dt>${term}</dt><dd>${what}</dd>`).join("")}</dl>
      <p><button type="button" class="link small" data-setup="${esc(path)}">${link}</button></p></div>`;
  }

  function driven(joint) {
    const drive = app.state.loadcase?.drive ?? {};
    if (drive.joint === joint.name) {
      const [speed, span] = joint.kind === "prismatic" ? ["mm/s", "mm"] : ["rpm", "deg"];
      const sweep = drive.sweep && [drive.sweep.map((end) => spoken(end, span, design())).join(" to "),
        spoken(drive.stroke_time, "s", design())].filter(Boolean).join(" in ");
      const pace = sweep || spoken(drive.speed, speed, design());
      return `Motor${pace ? `, ${esc(pace)}` : ", speed not given"}`;
    }
    return joint.follows ? `Follows ${esc(nice(joint.follows))}` : "The rest of the mechanism";
  }

  function jointFacts(joint) {
    const [, words] = KINDS[joint.kind] ?? [null, "Cannot be tested yet"];
    const moves = joint.kind !== "fixed";
    const span = joint.limit
      && `${fmt(joint.limit[0])} to ${quantity(joint.limit[1], joint.kind === "prismatic" ? "mm" : "deg")}`;
    return facts([
      ["Kind", words],
      ["Joins", `${partLink(joint.parent, true)} and ${partLink(joint.child)}`],
      moves && ["Travel", span ? esc(span) : "No limit given"],
      moves && ["Driven by", driven(joint)],
    ], joinPath(["joint", joint.name]), "Show in the setup");
  }

  function meshFacts(mesh) {
    const teeth = [mesh.part_a, mesh.part_b]
      .map((name) => design().bodies.find((b) => b.name === name)?.gear?.teeth);
    const pair = Object.entries(app.state.loadcase?.gear ?? {})
      .find(([, t]) => t.joint_a === mesh.joint_a && t.joint_b === mesh.joint_b);
    return facts([
      ["Kind", mesh.internal ? "Gear pair, one inside the other" : "Gear pair"],
      ["Joins", `${partLink(mesh.part_a, true)} and ${partLink(mesh.part_b)}`],
      teeth.every(Boolean) && ["Teeth", `${fmt(teeth[0])} and ${fmt(teeth[1])}`],
    ], pair ? joinPath(["gear", pair[0]]) : "gear", "Show in the setup");
  }

  /** One row. `second` is the material of a part or what a joint joins. */
  function row({ kind, name, mark, shown, second, cell, eye = "<span></span>", cls = "" }) {
    const ref = rowRef(app.state.selected, app.state.result?.places);
    const marked = ref?.kind === kind && ref.name === name;
    return `<div class="tree-row ${marked ? "selected" : ""} ${cls}" data-key="row"
      data-kind="${kind}" data-name="${esc(name)}">
      <button type="button" class="tree-main" aria-current="${marked}">${mark}
        <span class="clip tree-name" title="${esc(shown)}">${esc(shown)}</span>
        <span class="clip quiet small" title="${esc(second)}">${esc(second)}</span>${cell}</button>${eye}</div>`;
  }

  function partRow(body, worst, reserves) {
    const off = hidden.has(body.name);
    const made = materialOf(app.state.loadcase, body);
    const label = `${off ? "Show" : "Hide"} ${nice(body.name)}`;
    const head = row({
      kind: "body",
      name: body.name,
      mark: `<span class="tree-mark part"><i style="--part:${colours.get(body.name)}"></i></span>`,
      shown: cap(nice(body.name)),
      second: nice(made ?? "no material"),
      cell: worst ? reserveCell(body.name, reserves, worst.gaps, app.state.stale) : "",
      cls: `${off ? "off" : ""} ${!current("body", body.name)
        && (body.params ?? []).some((p) => flash.has(`${useName(body.name)} ${p.name}`)) ? "tree-flash" : ""}`,
      eye: `<button type="button" class="tree-eye" data-eye="${esc(body.name)}" aria-pressed="${off}"
        aria-label="${esc(label)}" data-tip="${off ? "Show" : "Hide"}">${icon(off ? "eye-off" : "eye")}</button>`,
    });
    return `<div data-key="${esc(`body ${body.name}`)}">${head}${current("body", body.name) ? sizes(body) : ""}</div>`;
  }

  function jointRow(ref, item, second, worst) {
    const mesh = ref === "mesh";
    const kind = mesh ? "gear" : item.kind;
    const [picture, words] = KINDS[kind] ?? ["joint", "Cannot be tested yet"];
    const motor = !mesh && app.state.loadcase?.drive?.joint === item.name;
    const say = motor ? `${words}, driven by the motor` : words;
    const { reserves, tip } = !worst ? {}
      : mesh ? { reserves: meshReserve(item, worst) } : jointReserve(item.name, worst);
    const head = row({
      kind: ref,
      name: item.name,
      mark: `<span class="tree-mark" role="img" aria-label="${say}" data-tip="${say}">${icon(motor ? "motor" : picture)}</span>`,
      shown: !mesh && isGround(item) ? "Ground" : cap(nice(item.name)),
      second,
      cell: worst ? reserveCell(item.name, reserves, worst.gaps, app.state.stale, tip) : "",
    });
    const detail = !current(ref, item.name) ? "" : mesh ? meshFacts(item) : jointFacts(item);
    return `<div data-key="${esc(`${ref} ${item.name}`)}">${head}${detail}</div>`;
  }

  function notes() {
    const { bodies = [], gaps = [] } = design();
    const simple = bodies.flatMap((b) => (b.shape_gaps ?? []).map((g) => [b.name, g.what, g.effect]));
    const overlaps = app.state.overlaps ?? [];
    const groups = [
      [overlaps.length, overlaps.length === 1 ? "1 overlap" : `${overlaps.length} overlaps`,
        "Run into each other (the test does not look at this)",
        [...overlaps.slice(0, PAIRS).map(({ a, b }) => `<li>${partLink(a, true)} and ${partLink(b)}</li>`),
          ...(overlaps.length > PAIRS ? [`<li class="quiet">and ${overlaps.length - PAIRS} more</li>`] : [])]],
      [gaps.length, `${gaps.length} not read`, "Not read from the files",
        gaps.map((g) => item(g.where, g.reason, g.effect))],
      [simple.length, `${simple.length} drawn simply`, "Drawn in a simpler way",
        simple.map((g) => item(...g))],
    ].filter(([count]) => count);
    if (!groups.length) return "";
    return `<details class="tree-notes" data-key="notes" ${open.notes ? "open" : ""}>
      <summary>${icon(gaps.length || overlaps.length ? "warning" : "info")}<span class="clip">${
  cap(groups.map((g) => g[1]).join(", "))}</span></summary>
      <div class="small">${groups.map(([, , title, list]) =>
    `<p class="quiet">${title}</p><ul>${list.join("")}</ul>`).join("")}</div></details>`;
  }

  const item = (where, what, effect) =>
    `<li><b>${esc(cap(nice(where)))}</b>: ${esc(what)}${effect ? `<span class="quiet">${esc(cap(effect))}</span>` : ""}</li>`;

  function branch(key, title, count, end, rows) {
    const changedHere = key === "parts" && !open[key] && flash.size;
    return `<button type="button" class="tree-branch ${changedHere ? "tree-flash" : ""}" data-key="${key}-head" data-branch="${key}"
      aria-expanded="${open[key]}">${icon("chevron")}<span>${title}</span><span class="quiet num grow">${count}</span>${end}</button>
      <div class="tree-rows" role="group" aria-label="${title}" data-key="${key}" ${open[key] ? "" : "hidden"}>
        ${rows}</div>`;
  }

  function render() {
    if (!design()) {
      morph(root, '<p class="tree-empty quiet" data-key="empty">No mechanism open</p>');
      return;
    }
    const { bodies = [], joints = [], meshes = [] } = design();
    const worst = app.state.result?.report ? worstReserves(app.state.result) : null;
    const reserves = worst && partReserves(joints, worst);
    const between = (j) => cap([j.parent, j.child]
      .filter((part) => part && !(isGround(j) && part === "world")).map(partName).join(", "));
    const teeth = (m) => cap([m.part_a, m.part_b].filter(Boolean).map(nice).join(", "));
    const many = bodies.length + joints.length + meshes.length > MANY;
    const needle = many ? filter.trim().toLowerCase() : "";
    const found = (...words) => !needle || nice(words.join(" ")).toLowerCase().includes(needle);
    const partRows = bodies.filter((b) => found(b.name, materialOf(app.state.loadcase, b) ?? ""))
      .map((b) => partRow(b, worst, reserves));
    const jointRows = [
      ...joints.filter((j) => found(j.name, between(j))).map((j) => jointRow("joint", j, between(j), worst)),
      ...meshes.filter((m) => found(m.name, teeth(m))).map((m) => jointRow("mesh", m, teeth(m), worst)),
    ];
    const head = worst
      ? `<span class="tree-col tiny quiet" data-tip="How many times larger the load could be before it fails">Reserve${
        app.state.stale ? ", out of date" : ""}</span>` : "";
    const search = many
      ? `<div class="tree-find" data-key="find"><span class="field">${icon("search")}
          <input type="text" data-key="filter" data-filter aria-label="Filter parts and joints" placeholder="Filter"
          value="${esc(filter)}"></span></div>` : "";
    const off = bodies.some((b) => hidden.has(b.name));
    const all = off ? "Show all parts" : "Hide all parts";
    morph(root, `<div class="pane-head" data-key="head"><h2 class="grow">Model</h2>
        <button type="button" class="btn square" data-all aria-label="${all}" data-tip="${all}">${icon(off ? "eye-off" : "eye")}</button></div>
      ${search}
      <div class="scroll" data-key="scroll">
        ${partRows.length ? branch("parts", "Parts", bodies.length, head, partRows.join("")) : ""}
        ${jointRows.length ? branch("joints", "Joints", joints.length + meshes.length, "", jointRows.join("")) : ""}
        ${needle && !partRows.length && !jointRows.length
    ? '<p class="tree-empty quiet" data-key="none">Nothing matches</p>' : ""}
        ${notes()}</div>`);
    // The name column is as wide as the longest name, where there is room.
    const longest = Math.max(5, ...[...bodies, ...meshes, ...joints.filter((j) => !isGround(j))]
      .map((x) => x.name.length));
    root.style.setProperty("--name", Math.min(longest, 14));
    root.classList.toggle("long", longest > 14);
    // One width for the reserves, or the columns before them shift from row to row.
    root.style.setProperty("--res", "0px");
    const widths = [...root.querySelectorAll(".tree-res:not(:has(.unknown))")].map((el) => Math.ceil(el.getBoundingClientRect().width));
    root.style.setProperty("--res", `${Math.max(0, ...widths)}px`);
    for (const input of root.querySelectorAll(".range")) fillRange(input);
  }

  function mark(ref, cls) {
    const to = rowRef(ref, app.state.result?.places);
    for (const el of root.querySelectorAll(".tree-row")) {
      el.classList.toggle(cls, to?.kind === el.dataset.kind && to.name === el.dataset.name);
    }
  }

  const refOf = (el) => {
    const found = el?.closest?.(".tree-row");
    return found ? { kind: found.dataset.kind, name: found.dataset.name } : null;
  };

  /** Scroll the selected row into view, with what is under it if that fits. */
  function bringUp() {
    const found = root.querySelector(".tree-row.selected");
    if (!found) return;
    const whole = found.parentElement;
    reveal(whole.offsetHeight <= found.closest(".scroll").clientHeight ? whole : found);
  }

  function fold(key, shown) {
    open[key] = shown;
    render();
  }

  function choose(ref) {
    own = true;
    app.select(ref);
    own = false;
  }

  /** Sizes and material back to the design's, as one step. */
  function undoEverything(body) {
    const edits = changed(body).flatMap((p) => [...new Set([useName(body.name), body.name])]
      .filter((at) => held(app.state.params, at)?.[p.name] !== undefined)
      .map((part) => ({ part, param: p.name, value: undefined })));
    if (body.material && materialOf(app.state.loadcase, body) !== body.material) {
      edits.push(...materialEdits(design(), app.state.loadcase, body.name, body.material).edits);
    }
    app.change(edits, `${cap(nice(body.name))}, as in the design`);
    render();
  }

  /** Put sizes back as drawn, and leave the keyboard on the first of them. */
  function undo(body, names) {
    const input = root.querySelector(`[id="${CSS.escape(`tree-${body}.${names[0]}`)}"]`);
    for (const name of names) takeBack(body, name);
    seen = app.state.params;
    render();
    input?.focus(); // the button is gone
  }

  /** Take a change back, from the use and from the copy itself. */
  function takeBack(body, name) {
    for (const at of new Set([useName(body), body])) {
      if (held(app.state.params, at)?.[name] !== undefined) app.setParam(at, name, undefined);
    }
    reverted.add(`${useName(body)} ${name}`);
  }

  root.addEventListener("click", (event) => {
    const el = event.target.closest("button");
    if (!el) return;
    const { eye, reset, undoAll, branch: key, go, setup, material: made, weigh, mass } = el.dataset;
    if (eye !== undefined) {
      app.show([eye], hidden.has(eye));
    } else if (el.hasAttribute("data-all")) {
      app.show(design().bodies.map((b) => b.name), hidden.size > 0);
    } else if (reset !== undefined) {
      undo(el.dataset.body, [reset]);
    } else if (weigh !== undefined) {
      const path = ["part", weigh, "mass"];
      app.change([{ path, value: mass || undefined }], `${cap(nice(weigh))}, mass`);
      render();
    } else if (made !== undefined) {
      chooseMaterial(made, design().bodies.find((b) => b.name === made).material);
    } else if (undoAll !== undefined) {
      undoEverything(design().bodies.find((b) => b.name === undoAll));
    } else if (key) {
      fold(key, !open[key]);
    } else if (go !== undefined) {
      app.select({ kind: "body", name: go });
    } else if (setup !== undefined) {
      app.emit("ask", { path: setup });
    } else if (el.classList.contains("tree-main")) {
      choose(refOf(el));
    }
  });
  /** Use what a size field or its slider holds. An empty field goes back to the design. */
  function setSize(el) {
    const { body, param, unit } = el.dataset;
    const use = useName(body);
    // A size is kept in its own unit: 0.5 in becomes 12.7 mm.
    const read = parseQuantity(el.value, unit);
    const stored = read.kind === "number" ? `${read.number} ${unit}`.trim() : storedText(el.value, unit);
    if (stored === undefined) {
      if (held(app.state.params, use)?.[param] !== undefined) undo(body, [param]);
    } else {
      const drawn = el.getAttribute("value");
      if (parseFloat(stored) === Number(drawn) || stored === drawn) return;
      reverted.delete(`${use} ${param}`);
      app.setParam(use, param, stored);
      seen = app.state.params;
    }
    render();
  }

  const numbers = numberFields(root, setSize, () => render());
  root.addEventListener("input", (event) => {
    const el = event.target;
    if (el.hasAttribute("data-filter")) {
      filter = el.value;
      render();
    } else if (el.type === "range") setSize(el);
  });
  root.addEventListener("change", (event) => {
    const el = event.target;
    if (el.dataset.made !== undefined) chooseMaterial(el.dataset.made, el.value);
    else if (el.dataset.param && el.dataset.number === undefined && el.type !== "range") setSize(el);
  });
  let hovered = null;
  const hover = (ref) => {
    if (ref?.kind === hovered?.kind && ref?.name === hovered?.name) return;
    hovered = ref;
    app.hover(ref);
  };
  root.addEventListener("contextmenu", (event) => {
    const ref = refOf(event.target);
    if (!ref) return;
    event.preventDefault();
    choose(ref);
    app.menu(ref, event.clientX, event.clientY);
  });
  root.addEventListener("pointerover", (e) => hover(refOf(e.target)));
  root.addEventListener("pointerleave", () => hover(null));
  root.addEventListener("focusin", (e) => hover(refOf(e.target)));
  const STOPS = ".tree-main, .tree-branch, summary";
  root.addEventListener("keydown", (event) => {
    const el = event.target;
    if (el.hasAttribute("data-filter") && event.key === "Escape") {
      el.value = filter = "";
      render();
    }
    if (!el.matches(STOPS)) return;
    if (el.dataset.branch && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      fold(el.dataset.branch, event.key === "ArrowRight");
      event.preventDefault();
      return;
    }
    const rows = [...root.querySelectorAll(STOPS)].filter((r) => !r.closest("[hidden]"));
    const at = rows.indexOf(el);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: rows.length - 1 }[event.key];
    if (to === undefined) return;
    rows[to]?.focus();
    event.preventDefault();
  });
  root.addEventListener("toggle", (event) => {
    if (event.target.classList.contains("tree-notes")) open.notes = event.target.open;
  }, true);

  app.on("select", (ref) => {
    const to = rowRef(ref, app.state.result?.places);
    if (to) {
      open[to.kind === "body" ? "parts" : "joints"] = true;
      filter = "";
    }
    render();
    const inside = root.querySelector(".scroll");
    // On a phone the page is what scrolls: a click on a row should not move it.
    if (!own || (inside && inside.scrollHeight > inside.clientHeight)) bringUp();
  });
  app.on("hover", (ref) => mark(ref, "lit"));
  app.on("visibility", render);
  app.on("design", ({ fresh } = {}) => {
    if (fresh) {
      seen = app.state.params;
      flash.clear();
      numbers.clear();
      designed.clear(); // the files may have changed
      filter = "";
    }
    reverted.clear();
    note();
    render();
  });
  /** Light up once what Apply or undo changed. */
  function changedElsewhere() {
    const now = app.state.params ?? {};
    for (const body of new Set([...Object.keys(seen ?? {}), ...Object.keys(now)])) {
      const [was, is] = [held(seen, body) ?? {}, held(now, body) ?? {}];
      for (const name of new Set([...Object.keys(was), ...Object.keys(is)])) {
        if (held(was, name) === held(is, name)) continue;
        flash.add(`${useName(body)} ${name}`);
        if (held(is, name) === undefined) reverted.add(`${useName(body)} ${name}`);
        else reverted.delete(`${useName(body)} ${name}`);
      }
    }
    seen = now;
    if (flash.size) setTimeout(() => {
      flash.clear();
      render();
    }, 1600);
  }

  app.on("loadcase", (change) => {
    if (!change) changedElsewhere();
    render();
  });
  for (const event of ["result", "solids", "overlaps", "error"]) app.on(event, render);
  note();
  render();
}
