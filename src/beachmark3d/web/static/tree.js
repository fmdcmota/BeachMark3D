// The model tree: parts, joints, the sizes of the selected part and what was not read.
import { morph, reveal, svg } from "./dom.js";
import { esc } from "./text.js";
import { riskLevel } from "./theme.js";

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
const WARN = '<path d="M10 3l8 14H2zM10 8v4M10 14.500v.500"/>';
const RESET = '<path d="M4 10a6 6 0 1 0 2-4.500M6 2v4h4"/>';

const label = (s) => String(s).replace(/_/g, " ");

/**
 * The lowest reserve of each joint and part. A reserve without limit is Infinity.
 * Returns {joint: Map, body: Map, pair: Map by "where part" for gear meshes,
 * gaps: Set of names with a check that could not be made}.
 */
export function worstReserves(result) {
  const out = { joint: new Map(), body: new Map(), pair: new Map(), gaps: new Set() };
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
  for (const n of report?.not_assessed ?? []) for (const name of n.names ?? [n.where]) out.gaps.add(name);
  return out;
}

export function reserveText(r) {
  if (r >= 10) return "10+";
  return r >= 1 ? r.toFixed(1) : r.toFixed(2);
}

/** A slider step near a two hundredth of the range: 1, 2 or 5 times a power of ten. */
export function niceStep(low, high) {
  const raw = (high - low) / 200;
  if (!(raw > 0)) return 1;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const lead = [1, 2, 5, 10].find((n) => n * unit >= raw * 0.999);
  return Number((lead * unit).toPrecision(1));
}

function chip(name, map, gaps) {
  const r = map.get(name);
  if (r === undefined) {
    return '<span class="chip unknown" title="Nothing here could be checked">not assessed</span>';
  }
  const partly = gaps.has(name)
    ? '<span class="tr-partly" title="Some checks could not be made">?</span>' : "";
  return `${partly}<span class="chip ${riskLevel(r)}"
    title="Reserve: times the load at which it fails within the wanted life">${reserveText(r)}&times;</span>`;
}

/** The lower of the two gears of a mesh, keyed by the mesh's name. */
export function meshReserve(mesh, worst) {
  const found = [mesh.part_a, mesh.part_b]
    .map((part) => worst.pair.get(`${mesh.name} ${part}`))
    .filter((r) => r !== undefined);
  return new Map(found.length ? [[mesh.name, Math.min(...found)]] : []);
}

export function mount(root, app) {
  const hidden = new Set();
  const open = { sizes: true, gaps: false };
  let own = false;
  root.classList.add("tr");

  const design = () => app.state.design;
  const current = (kind, name) =>
    app.state.selected?.kind === kind && app.state.selected.name === name;

  function sizes(body) {
    if (!body.params?.length) return "";
    const changed = app.state.params?.[body.name] ?? {};
    const rows = body.params.map((p) => {
      const value = changed[p.name] === undefined ? p.value : parseFloat(changed[p.name]);
      const ranged = p.low != null && p.high != null;
      const id = `tr-${body.name}.${p.name}`;
      const data = `data-param="${esc(p.name)}" data-body="${esc(body.name)}" data-unit="${esc(p.unit)}"`;
      const slider = ranged
        ? `<input type="range" ${data} aria-label="${esc(p.label)}" min="${p.low}" max="${p.high}"
            step="${niceStep(p.low, p.high)}" value="${esc(value)}">`
        : "";
      return `<div class="tr-size" data-key="${esc(id)}">
        <label for="${esc(id)}" class="clip" title="${esc(p.name)}">${esc(p.label || label(p.name))}</label>
        <button type="button" class="tr-mini" data-reset="${esc(p.name)}" data-body="${esc(body.name)}"
          aria-label="Reset ${esc(p.label)}" title="Back to the design's value"
          ${changed[p.name] === undefined ? 'style="visibility:hidden"' : ""}>${svg(RESET)}</button>
        <input class="input num" type="number" step="any" id="${esc(id)}" ${data} value="${esc(value)}">
        <span class="tr-unit">${esc(p.unit)}</span>${slider}</div>`;
    });
    return `<details class="tr-sizes" data-key="sizes-${esc(body.name)}" data-open="sizes"
      ${open.sizes ? "open" : ""}><summary>Sizes</summary>${rows.join("")}</details>`;
  }

  function row(kind, name, inner, extra = "") {
    const selected = current(kind, name);
    return `<div class="tr-row ${selected ? "selected" : ""}" data-key="${esc(`${kind} ${name}`)}"
      data-kind="${kind}" data-name="${esc(name)}">
      <button type="button" class="tr-main" aria-current="${selected}">${inner}</button>${extra}</div>`;
  }

  function partRow(body, worst) {
    const off = hidden.has(body.name);
    const short = (body.shape_gaps ?? []).map((g) => g.what).join(", ");
    const warn = body.shape_gaps?.length
      ? `<span class="tr-warn" title="Shape incomplete: ${esc(short)}" role="img"
          aria-label="Shape incomplete">${svg(WARN)}</span>` : "";
    const inner = `<i class="tr-dot" style="background:${esc(body.color ?? "var(--faint)")}"></i>
      <span class="tr-text"><span class="clip">${esc(label(body.name))}</span>
        <span class="tr-sub clip">${esc(body.material ?? "no material")}</span></span>
      ${warn}${worst ? chip(body.name, worst.body, worst.gaps) : ""}`;
    const eye = `<button type="button" class="tr-mini tr-eye ${off ? "off" : ""}" data-eye="${esc(body.name)}"
      aria-pressed="${off}" aria-label="${off ? "Show" : "Hide"} ${esc(body.name)}">${svg(off ? EYE_OFF : EYE)}</button>`;
    const under = current("body", body.name) ? sizes(body) : "";
    return `<div data-key="part ${esc(body.name)}" class="${off ? "tr-hidden" : ""}">
      ${row("body", body.name, inner, eye)}${under}</div>`;
  }

  function jointRow(kind, item, between, worst, ref = "joint") {
    const [icon, words] = ICONS[kind] ?? [ICONS.fixed[0], "Cannot be tested yet"];
    const inner = `<span class="tr-icon" title="${words}">${svg(icon)}</span>
      <span class="tr-text"><span class="clip">${esc(label(item.name))}</span>
        <span class="tr-sub clip">${esc(between)}</span></span>
      ${worst ? chip(item.name, ref === "mesh" ? meshReserve(item, worst) : worst.joint, worst.gaps) : ""}`;
    return row(ref, item.name, inner);
  }

  function gaps() {
    const list = [
      ...(design().gaps ?? []).map((g) => [g.where, g.reason, g.effect]),
      ...(design().bodies ?? []).flatMap((b) =>
        (b.shape_gaps ?? []).map((g) => [b.name, g.what, g.effect])),
    ];
    if (!list.length) return "";
    return `<details class="tr-gaps" data-key="gaps" data-open="gaps" ${open.gaps ? "open" : ""}>
      <summary>Not read from the design <span class="chip">${list.length}</span></summary>
      <ul>${list.map(([where, reason, effect]) =>
        `<li><b>${esc(label(where))}</b>: ${esc(reason)}${effect ? `<span class="tr-sub">So ${esc(effect)}</span>` : ""}</li>`).join("")}</ul>
      </details>`;
  }

  function render() {
    if (!design()) {
      morph(root, '<p class="su-empty muted" data-key="empty">No mechanism open.</p>');
      return;
    }
    const { bodies = [], joints = [], meshes = [] } = design();
    const worst = app.state.result?.report ? worstReserves(app.state.result) : null;
    morph(root, `<div class="scroll tr-scroll ${app.state.stale ? "stale" : ""}" data-key="scroll">
      <h4 data-key="h-parts">Parts <span>${bodies.length}</span></h4>
      <div data-key="parts">${bodies.map((b) => partRow(b, worst)).join("")}</div>
      <h4 data-key="h-joints">Joints <span>${joints.length + meshes.length}</span></h4>
      <div data-key="joints">
        ${joints.map((j) => jointRow(j.kind, j, `${label(j.parent)} and ${label(j.child)}`, worst)).join("")}
        ${meshes.map((m) => jointRow("gear", m,
          [m.part_a, m.part_b].filter(Boolean).map(label).join(" and ") || "gear mesh", worst, "mesh")).join("")}
      </div>
      ${gaps()}</div>`);
  }

  function mark(ref, cls) {
    for (const el of root.querySelectorAll(".tr-row")) {
      el.classList.toggle(cls, ref?.kind === el.dataset.kind && ref.name === el.dataset.name);
    }
  }

  const refOf = (el) => {
    const found = el?.closest?.(".tr-row");
    return found ? { kind: found.dataset.kind, name: found.dataset.name } : null;
  };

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
      app.setParam(el.dataset.body, el.dataset.reset, undefined);
      render();
    } else if (el.classList.contains("tr-main")) {
      own = true;
      app.select(refOf(el));
      own = false;
    }
  });
  root.addEventListener("input", (event) => {
    const el = event.target;
    if (!el.dataset.param || el.value === "") return;
    const { body, param, unit } = el.dataset;
    for (const other of el.closest(".tr-size").querySelectorAll("input")) {
      if (other !== el) other.value = el.value;
    }
    el.closest(".tr-size").querySelector("[data-reset]").style.visibility = "";
    app.setParam(body, param, `${el.value} ${unit}`.trim());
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
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step || !event.target.classList.contains("tr-main")) return;
    const rows = [...root.querySelectorAll(".tr-main")];
    rows[rows.indexOf(event.target) + step]?.focus();
    event.preventDefault();
  });
  root.addEventListener("toggle", (event) => {
    const key = event.target.dataset.open;
    if (key) open[key] = event.target.open;
  }, true);

  app.on("select", () => {
    render();
    const found = root.querySelector(".tr-row.selected");
    if (!own && found) reveal(found);
  });
  app.on("hover", (ref) => mark(ref, "lit"));
  app.on("visibility", ({ body, visible }) => {
    if (visible === !hidden.has(body)) return;
    if (visible) hidden.delete(body);
    else hidden.add(body);
    render();
  });
  for (const event of ["design", "result", "loadcase"]) app.on(event, render);
  render();
}
