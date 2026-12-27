// The model tree: parts, joints, the sizes of the selected part and what was not read.
import { morph, reveal, svg } from "./dom.js";
import { esc, fmt, nice, times, unit as printed } from "./text.js";
import { stateClass } from "./theme.js";

const ICONS = {
  revolute: ['<path d="M15.5 10a5.5 5.5 0 1 1-2-4.200M13.500 2.500v3.500h3.500"/>', "Turns"],
  prismatic: ['<path d="M3 10h14M6 7l-3 3 3 3M14 7l3 3-3 3"/>', "Slides"],
  cylindrical: ['<path d="M3 13h14M6 11l-3 2 3 2M14 11l3 2-3 2M14 6.500a5 3 0 1 1-2-2"/>',
    "Turns and slides"],
  pin_slot: ['<rect x="2" y="6.500" width="16" height="7" rx="3.500"/><circle cx="7" cy="10" r="1.800"/>',
    "Turns and slides"],
  ball: ['<circle cx="10" cy="8" r="4.500"/><path d="M10 12.500V17M6 17h8"/>', "Ball"],
  fixed: ['<path d="M5 4v12M5 10h11M5 15l-2 2M5 11l-2 2M5 7L3 9"/>', "Fixed"],
  gear: ['<circle cx="10" cy="10" r="4.500"/><circle cx="10" cy="10" r="1.500"/>' +
    '<path d="M10 2.500v3M10 14.500v3M2.500 10h3M14.500 10h3M4.700 4.700l2.100 2.100M13.200 13.200l2.100 2.100M15.300 4.700l-2.100 2.100M6.800 13.200l-2.100 2.100"/>',
    "Gears"],
  rides: ['<circle cx="9" cy="12" r="5"/><circle cx="14" cy="5" r="2.500"/>', "Rides on"],
};
const EYE = '<path d="M2 10s3-5 8-5 8 5 8 5-3 5-8 5-8-5-8-5z"/><circle cx="10" cy="10" r="2.200"/>';
const EYE_OFF = '<path d="M2 10s3-5 8-5 8 5 8 5-3 5-8 5-8-5-8-5z"/><path d="M3 17L17 3"/>';
const FOLD = '<path d="M8 6l4 4-4 4"/>';

/**
 * The lowest reserve of each joint and part. A reserve without limit is Infinity.
 * Returns {joint: Map, body: Map, pair: Map by "where part" for gear meshes,
 * gaps: Map by name of what could not be checked there}.
 */
export function worstReserves(result) {
  const out = { joint: new Map(), body: new Map(), pair: new Map(), gaps: new Map() };
  const report = result?.report;
  const lower = (map, key, r) => {
    if (key && !(map.get(key) <= r)) map.set(key, r);
  };
  for (const row of report?.ranking ?? []) {
    const r = row.reserve?.unlimited?.median ? Infinity : row.reserve?.median;
    if (r == null) continue;
    const place = result.places?.[row.mode];
    if (place?.kind === "drive") continue; // the motor's limit says nothing of the joint it turns
    lower(out.joint, place && place.kind !== "body" ? place.name : row.where, r);
    lower(out.body, place?.body ?? row.part, r);
    lower(out.pair, `${row.where} ${row.part}`, r);
  }
  for (const n of report?.not_assessed ?? []) {
    const why = [n.title, n.reason].filter(Boolean).join(": ");
    for (const name of n.names ?? [n.where]) {
      out.gaps.set(name, [...(out.gaps.get(name) ?? []), why].filter(Boolean));
    }
  }
  return out;
}

/**
 * The "Reserve" cell of a row. Results that are out of date lose their state colours.
 * `reserves` and `gaps` are maps by name, as from worstReserves.
 */
export function reserveCell(name, reserves, gaps, stale = false) {
  const r = reserves.get(name);
  const why = (gaps.get(name) ?? []).join(". ");
  if (r === undefined) {
    return `<span class="tree-res" title="${esc(why || "Nothing here could be checked")}">
      <span class="unknown">not assessed</span></span>`;
  }
  const partly = gaps.has(name)
    ? ' <span class="unknown small">partly</span>' : "";
  const title = partly ? `Some things could not be assessed. ${why}` : "";
  return `<span class="tree-res num" title="${esc(title)}">
    <span class="${stale ? "quiet" : stateClass(r)}">${times(r)}</span>${partly}</span>`;
}

/** A slider step near a two hundredth of the range: 1, 2 or 5 times a power of ten. */
export function niceStep(low, high) {
  const raw = (high - low) / 200;
  if (!(raw > 0)) return 1;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const lead = [1, 2, 5, 10].find((n) => n * unit >= raw * 0.999);
  return Number((lead * unit).toPrecision(1));
}

/** The lower of the two gears of a mesh, keyed by the mesh's name. */
export function meshReserve(mesh, worst) {
  const found = [mesh.part_a, mesh.part_b]
    .map((part) => worst.pair.get(`${mesh.name} ${part}`))
    .filter((r) => r !== undefined);
  return new Map(found.length ? [[mesh.name, Math.min(...found)]] : []);
}

const isGround = (joint) => joint.parent === "world" && joint.name.endsWith(".ground");

export function mount(root, app) {
  const hidden = new Set();
  const designed = new Map(); // "part size" -> its value before any change made here
  const open = { joints: true, gaps: false };
  let own = false;
  root.classList.add("tree");

  const design = () => app.state.design;
  // Looked up as a Map, because a part or a size may be called "constructor".
  const held = (object, key) => (Object.hasOwn(object ?? {}, key) ? object[key] : undefined);
  const changes = (body) => new Map(Object.entries(held(app.state.params, body) ?? {}));
  const current = (kind, name) =>
    app.state.selected?.kind === kind && app.state.selected.name === name;

  function note() {
    for (const body of design()?.bodies ?? []) {
      for (const p of body.params ?? []) {
        const key = `${body.name} ${p.name}`;
        if (!designed.has(key) && !changes(body.name).has(p.name)) designed.set(key, p.value);
      }
    }
  }

  function size(body, p) {
    const typed = changes(body.name).get(p.name);
    const before = designed.get(`${body.name} ${p.name}`) ?? p.value;
    const value = typed === undefined ? before : parseFloat(typed);
    const ranged = p.low != null && p.high != null;
    const id = `tree-${body.name}.${p.name}`;
    const title = p.label || nice(p.name);
    const data = `data-param="${esc(p.name)}" data-body="${esc(body.name)}" data-unit="${esc(p.unit)}"`;
    const slider = ranged
      ? `<input type="range" data-key="slide" ${data} aria-label="${esc(title)}" min="${p.low}" max="${p.high}"
          step="${niceStep(p.low, p.high)}" value="${esc(value)}">`
      : "";
    const reset = typed === undefined ? "" : `<button type="button" class="link small clip" data-key="reset"
      data-reset="${esc(p.name)}" data-body="${esc(body.name)}"
      aria-label="Reset ${esc(title)} to ${esc(fmt(before))} ${esc(printed(p.unit))}">Reset to ${esc(fmt(before))}</button>`;
    return `<div class="tree-size" data-key="${esc(id)}">
      <label for="${esc(id)}" data-key="label" title="${esc(p.name)}">${esc(title)}</label>
      <input class="input num" type="number" step="any" data-key="number" id="${esc(id)}" ${data} value="${esc(value)}">
      <span class="quiet small" data-key="unit">${esc(printed(p.unit))}</span>${slider}${reset}</div>`;
  }

  /** One row. `second` is the material of a part or what a joint joins. */
  function row({ kind, name, mark, shown, title = shown, second, cell, eye = "<span></span>" }) {
    const selected = current(kind, name);
    return `<div class="tree-row ${selected ? "selected" : ""}" data-key="${esc(`${kind} ${name}`)}"
      data-kind="${kind}" data-name="${esc(name)}">
      <button type="button" class="tree-main" aria-current="${selected}">${mark}
        <span class="clip" title="${esc(title)}">${esc(shown)}</span>
        <span class="clip quiet" title="${esc(second)}">${esc(second)}</span>${cell}</button>${eye}</div>`;
  }

  function partRow(body, worst) {
    const off = hidden.has(body.name);
    const short = (body.shape_gaps ?? []).map((g) => g.what).join(", ");
    const colour = body.color ? `style="background:${esc(body.color)}"` : "";
    const eye = `<button type="button" class="tree-eye ${off ? "off" : ""}" data-eye="${esc(body.name)}"
      aria-pressed="${off}" aria-label="Hide ${esc(nice(body.name))}"
      title="${off ? "Show" : "Hide"}">${svg(off ? EYE_OFF : EYE)}</button>`;
    const head = row({
      kind: "body",
      name: body.name,
      mark: `<span class="tree-mark"><i class="tree-swatch" ${colour}></i></span>`,
      shown: nice(body.name),
      title: nice(body.name) + (short ? `. Shape incomplete: ${short}` : ""),
      second: nice(body.material ?? "no material"),
      cell: worst ? reserveCell(body.name, worst.body, worst.gaps, app.state.stale) : "",
      eye,
    });
    const sizes = current("body", body.name) && body.params?.length
      ? `<div role="group" aria-label="Sizes of ${esc(nice(body.name))}" data-key="sizes">
          ${body.params.map((p) => size(body, p)).join("")}</div>`
      : "";
    return `<div data-key="part ${esc(body.name)}">${head}${sizes}</div>`;
  }

  function jointRow(kind, item, between, worst, ref = "joint") {
    const [icon, words] = ICONS[kind] ?? [ICONS.fixed[0], "Cannot be tested yet"];
    const reserves = worst && (ref === "mesh" ? meshReserve(item, worst) : worst.joint);
    return row({
      kind: ref,
      name: item.name,
      mark: `<span class="tree-mark quiet" role="img" aria-label="${words}" title="${words}">${svg(icon)}</span>`,
      shown: ref === "joint" && isGround(item) ? "Ground" : nice(item.name),
      second: between,
      cell: worst ? reserveCell(item.name, reserves, worst.gaps, app.state.stale) : "",
    });
  }

  function unread() {
    const list = [
      ...(design().gaps ?? []).map((g) => [g.where, g.reason, g.effect]),
      ...(design().bodies ?? []).flatMap((b) =>
        (b.shape_gaps ?? []).map((g) => [b.name, g.what, g.effect])),
    ];
    if (!list.length) return "";
    const count = list.length === 1 ? "1 thing in the files was" : `${list.length} things in the files were`;
    return `<details class="tree-unread" data-key="unread" ${open.gaps ? "open" : ""}>
      <summary>${svg(FOLD)}${count} not read</summary>
      <ul>${list.map(([where, reason, effect]) =>
        `<li><b>${esc(nice(where))}</b>: ${esc(reason)}${effect ? `<span class="quiet">So ${esc(effect)}</span>` : ""}</li>`).join("")}</ul>
      </details>`;
  }

  function render() {
    if (!design()) {
      morph(root, '<p class="tree-empty quiet" data-key="empty">No mechanism open</p>');
      return;
    }
    const { bodies = [], joints = [], meshes = [] } = design();
    const worst = app.state.result?.report ? worstReserves(app.state.result) : null;
    const column = worst
      ? `<span class="small quiet" title="How many times larger the load could be before it fails">Reserve${
        app.state.stale ? " (out of date)" : ""}</span>`
      : "";
    // The name column is as wide as the longest name, where there is room.
    const longest = Math.max(5, ...[...bodies, ...meshes, ...joints.filter((j) => !isGround(j))]
      .map((item) => item.name.length));
    const between = (j) => [j.parent, j.child]
      .filter((part) => part && !(isGround(j) && part === "world"))
      .map((part) => (part === "world" ? "ground" : nice(part)))
      .join(", ");
    const jointRows = [
      ...joints.map((j) => jointRow(j.kind, j, between(j), worst)),
      ...meshes.map((m) => jointRow("gear", m,
        [m.part_a, m.part_b].filter(Boolean).map(nice).join(", ") || "gear mesh", worst, "mesh")),
    ];
    morph(root, `<div class="pane-head" data-key="head"><h2 class="grow">Parts</h2>${column}</div>
      <div class="scroll" data-key="scroll" style="--name:${longest}">
        <div role="group" aria-label="Parts" data-key="parts">${bodies.map((b) => partRow(b, worst)).join("")}</div>
        ${jointRows.length ? `<button type="button" class="tree-group" data-key="joints-head"
          aria-expanded="${open.joints}">${svg(FOLD)}Joints</button>
          <div role="group" aria-label="Joints" data-key="joints" ${open.joints ? "" : "hidden"}>
            ${jointRows.join("")}</div>` : ""}
        ${unread()}</div>`);
  }

  function mark(ref, cls) {
    for (const el of root.querySelectorAll(".tree-row")) {
      el.classList.toggle(cls, ref?.kind === el.dataset.kind && ref.name === el.dataset.name);
    }
  }

  const refOf = (el) => {
    const found = el?.closest?.(".tree-row");
    return found ? { kind: found.dataset.kind, name: found.dataset.name } : null;
  };

  /** Scroll the selected row into view, with the sizes under it if they fit. */
  function bringUp() {
    const found = root.querySelector(".tree-row.selected");
    if (!found) return;
    const whole = found.dataset.kind === "body" ? found.parentElement : found;
    reveal(whole.offsetHeight <= found.closest(".scroll").clientHeight ? whole : found);
  }

  function fold(shown) {
    open.joints = shown;
    render();
  }

  root.addEventListener("click", (event) => {
    const el = event.target.closest("button");
    if (!el) return;
    if (el.dataset.eye) {
      const body = el.dataset.eye;
      const visible = hidden.has(body);
      if (visible) hidden.delete(body);
      else hidden.add(body);
      app.emit("visibility", { body, visible });
      render();
    } else if (el.dataset.reset) {
      const input = el.closest(".tree-size").querySelector('input[type="number"]');
      app.setParam(el.dataset.body, el.dataset.reset, undefined);
      render();
      input.focus(); // the button is gone
    } else if (el.classList.contains("tree-group")) {
      fold(!open.joints);
    } else if (el.classList.contains("tree-main")) {
      own = true;
      app.select(refOf(el));
      own = false;
    }
  });
  root.addEventListener("input", (event) => {
    const el = event.target;
    if (!el.dataset.param || el.value === "") return;
    const { body, param, unit } = el.dataset;
    app.setParam(body, param, `${el.value} ${unit}`.trim());
    render();
  });
  let hovered = null;
  const hover = (ref) => {
    if (ref?.kind === hovered?.kind && ref?.name === hovered?.name) return;
    hovered = ref;
    app.hover(ref);
  };
  root.addEventListener("pointerover", (e) => hover(refOf(e.target)));
  root.addEventListener("pointerleave", () => hover(null));
  root.addEventListener("focusin", (e) => hover(refOf(e.target)));
  root.addEventListener("keydown", (event) => {
    if (!event.target.matches(".tree-main, .tree-group, summary")) return;
    if (event.target.matches(".tree-group") && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      fold(event.key === "ArrowRight");
      event.preventDefault();
      return;
    }
    const rows = [...root.querySelectorAll(".tree-main, .tree-group, summary")]
      .filter((el) => !el.closest("[hidden]"));
    const at = rows.indexOf(event.target);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: rows.length - 1 }[event.key];
    if (to === undefined) return;
    rows[to]?.focus();
    event.preventDefault();
  });
  root.addEventListener("toggle", (event) => {
    if (event.target.classList.contains("tree-unread")) open.gaps = event.target.open;
  }, true);

  app.on("select", (ref) => {
    if (ref && ref.kind !== "body") open.joints = true;
    render();
    const inside = root.querySelector(".scroll");
    // On a phone the page is what scrolls: a click on a row should not move it.
    if (!own || (inside && inside.scrollHeight > inside.clientHeight)) bringUp();
  });
  app.on("hover", (ref) => mark(ref, "lit"));
  app.on("visibility", ({ body, visible }) => {
    if (visible === !hidden.has(body)) return;
    if (visible) hidden.delete(body);
    else hidden.add(body);
    render();
  });
  app.on("design", ({ fresh } = {}) => {
    if (fresh) {
      hidden.clear(); // the view shows every part of a design just opened
      if (!Object.keys(app.state.params ?? {}).length) designed.clear();
    }
    note();
    render();
  });
  for (const event of ["result", "loadcase"]) app.on(event, render);
  note();
  render();
}
