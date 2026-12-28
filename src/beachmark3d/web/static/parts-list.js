// The parts list: what to print and what to buy, how much it weighs and, from a price per kg that
// the user types, what it costs. Nothing is guessed: what is not known shows a dash and is named.

import { csvBlob, csvOf } from "./csv.js";
import { fileName } from "./file-names.js";
import { lasting } from "./lasting.js";
import { parseQuantity } from "./setup-fields.js";
import { isInch, label, say } from "./inch.js";
import { esc, fmt, nice } from "./text.js";
import { massOf, materialOf } from "./words.js";

const KEY = "beachmark-parts"; // {prices: {material: text}, bought: ["design|line"]}

const stem = (name) => String(name).split(/[\\/]/).pop().replace(/\.(part|asm|stl|txt)\b/gi, "").toLowerCase();

/** The longest side of the box round a drawn part, in mm. */
function longestSide({ positions }) {
  if (!positions?.length) return null;
  let longest = 0;
  for (let axis = 0; axis < 3; axis++) {
    let low = Infinity;
    let high = -Infinity;
    for (let i = axis; i < positions.length; i += 3) {
      low = Math.min(low, positions[i]);
      high = Math.max(high, positions[i]);
    }
    longest = Math.max(longest, high - low);
  }
  return longest;
}

/** What one part is: {name, use, file, material, metal, volume, mass, from, longest, why}. */
function one(app, body) {
  const { loadcase, schema, meshes = {} } = app.state;
  const material = materialOf(loadcase, body) || null;
  const solid = app.solids?.get(body.name);
  const file = body.part ? stem(body.part) : "";
  const meshed = Object.keys(meshes).some((key) => key === file || key === body.name.toLowerCase());
  const closed = meshed ? Boolean(solid?.watertight) : body.shape_complete !== false;
  const measured = closed ? app.measure(body.name) : null;
  const written = loadcase?.part?.[body.name]?.mass;
  const read = written && written !== "shape" ? parseQuantity(String(written), "g") : null;
  const typed = read?.kind === "number";
  const mass = typed ? read.number : massOf(app, body);
  let why = "";
  if (mass == null) why = !material ? "no material" : !measured ? "no closed volume" : "no density for its material";
  // Where the mass is from. One that the design states may stand for infill, or anything else.
  const from = mass == null ? "" : typed ? "typed" : body.mass_g != null && written !== "shape" ? "design" : "shape";
  return {
    body: body.name, from, use: body.name.replace(/\[\d+\]$/, ""), file, material,
    metal: schema?.materials?.find((m) => m.name === material)?.family === "metal",
    volume: measured?.volume_mm3 ?? null, mass, typed, why,
    longest: solid ? longestSide(solid) : null,
  };
}

/** One line for each kind of part: copies, and parts of one file that are alike, are counted. */
export function partLines(app) {
  const lines = new Map();
  for (const body of app.state.design.bodies) {
    const part = one(app, body);
    const key = JSON.stringify([part.file || part.use, part.material, part.volume?.toFixed(1),
      part.mass?.toFixed(2), part.from, part.why]);
    const line = lines.get(key);
    if (line) {
      line.count += 1;
      line.bodies.push(part.body);
      if (line.use !== part.use) line.use = "";
    } else lines.set(key, { ...part, key, count: 1, bodies: [part.body] });
  }
  const found = [...lines.values()].map((line) => ({ ...line, name: nice(line.use || line.file) }));
  // Lines of one name, such as two sizes of one file, are told apart by a part of each.
  for (const line of found) {
    if (found.some((other) => other !== line && other.name === line.name)) line.name = nice(line.body);
  }
  return found;
}

/** A price as typed, a comma or a point before the decimals, or null. */
export function price(text) {
  const n = Number(String(text ?? "").trim().replace(",", "."));
  return String(text ?? "").trim() && Number.isFinite(n) && n >= 0 ? n : null;
}

/** The lines with what they cost, and the totals. A total is of what is known, and `without`
 *  names what it leaves out. */
export function partsTable(lines, { prices = {}, bought = [], design = "" } = {}) {
  const priced = lines.some((line) => price(prices[line.material]) !== null);
  const rows = lines.map((line, i) => {
    const each = price(prices[line.material]);
    const all = line.mass == null ? null : line.mass * line.count;
    return {
      ...line, number: i + 1, all,
      made: line.metal ? "not printed" : bought.includes(`${design}|${line.name}`) ? "bought" : "printed",
      cost: each === null || all === null ? null : (all / 1000) * each,
    };
  });
  const sum = (of) => rows.reduce((total, row) => total + (of(row) ?? 0), 0);
  const without = [...new Set(rows.filter((r) => r.why).map((r) => r.why))].map((why) =>
    `Without ${rows.filter((r) => r.why === why).map((r) => r.name).join(", ")}: ${why}`);
  const unpriced = priced ? rows.filter((r) => r.cost === null).map((r) => r.name) : [];
  if (unpriced.length) without.push(`Cost without ${unpriced.join(", ")}`);
  return {
    rows, priced, without,
    total: {
      count: sum((r) => r.count), volume: sum((r) => (r.volume == null ? 0 : r.volume * r.count)),
      mass: sum((r) => r.all), cost: sum((r) => r.cost),
    },
  };
}

// Volume in cm³, mass in g, length in mm.
const COLUMNS = [
  ["No.", (r) => r.number],
  ["Part", (r) => r.name],
  ["How many", (r) => r.count, (t) => t.count],
  ["Material", (r) => r.material],
  ["Printed or bought", (r) => r.made],
  ["Volume, cm³", (r) => (r.volume == null ? null : r.volume / 1000), (t) => t.volume / 1000],
  ["Mass of one, g (solid, without infill)", (r) => r.mass],
  ["Mass from", (r) => r.from || null],
  ["Mass of all, g", (r) => r.all, (t) => t.mass],
  ["Longest side, mm", (r) => r.longest],
  ["Cost", (r) => r.cost, (t) => t.cost],
];

const plainNumber = (x) => (typeof x === "number" ? String(Number(x.toFixed(2))) : x ?? "-");

/** The table as rows of text, with its head and its totals, as copied and saved. */
export function cells({ rows, total, priced, without }) {
  const columns = priced ? COLUMNS : COLUMNS.slice(0, -1);
  const out = [columns.map(([head]) => head)];
  for (const row of rows) out.push(columns.map(([, of]) => plainNumber(of(row))));
  out.push(columns.map(([, , of], i) => (i === 1 ? "Total" : of ? plainNumber(of(total)) : "")));
  for (const note of without) out.push([note]);
  return inUnits(out, columns.length);
}

/** The head and the numbers under it in the chosen units. */
function inUnits(rows, width) {
  if (!isInch()) return rows;
  for (let c = 0; c < width; c++) {
    const found = label(rows[0][c]);
    if (!found) continue;
    rows[0][c] = found[0];
    for (const row of rows.slice(1)) {
      if (row.length === width && row[c] !== "-" && row[c] !== "" && Number.isFinite(Number(row[c]))) row[c] = plainNumber(Number((row[c] * found[1]).toPrecision(3)));
    }
  }
  return rows.map((row) => (row.length === 1 ? [say(row[0])] : row));
}

export const asText = (table) => cells(table).map((row) => row.join("\t")).join("\n");

export const asCsv = (table) => csvOf(cells(table));

function kept() {
  try {
    const found = JSON.parse(localStorage.getItem(KEY));
    return { prices: { ...found?.prices }, bought: Array.isArray(found?.bought) ? found.bought : [] };
  } catch {
    return { prices: {}, bought: [] };
  }
}

function keep(choices) {
  try {
    localStorage.setItem(KEY, JSON.stringify(choices));
    lasting("parts", KEY);
  } catch {
    // No storage: the prices last while the window is open.
  }
}

const shown = (x) => (x == null ? "-" : fmt(x));
const money = (x) => (x == null ? "-" : x.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

function html({ rows, total, priced, without }) {
  const num = (x) => `<td class="num">${x}</td>`;
  const made = (r) => (r.made === "not printed" ? r.made
    : `<select class="input" data-line="${esc(r.name)}" aria-label="${esc(r.name)}, printed or bought">${["printed", "bought"].map((v) =>
      `<option${v === r.made ? " selected" : ""}>${v}</option>`).join("")}</select>`);
  return `<table><thead><tr><th scope="col" class="num">No.</th><th scope="col">Part</th><th scope="col" class="num">How many</th>
      <th scope="col">Material</th><th scope="col">Printed or bought</th><th scope="col" class="num">Volume, cm³</th>
      <th scope="col" class="num">Mass of one, g<span>solid, without infill</span></th><th scope="col" class="num">Mass of all, g</th>
      <th scope="col" class="num">Longest side, mm</th>${priced ? '<th scope="col" class="num">Cost</th>' : ""}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${num(r.number)}<th scope="row">${esc(r.name)}</th>${num(r.count)}<td>${esc(r.material ?? "-")}</td>
      <td>${made(r)}</td>${num(shown(r.volume == null ? null : r.volume / 1000))}
      ${num(`${r.from === "typed" || r.from === "design" ? `<span class="quiet">${r.from}</span> ` : ""}${shown(r.mass)}`)}${num(shown(r.all))}${num(shown(r.longest))}
      ${priced ? num(money(r.cost)) : ""}</tr>`).join("")}</tbody>
    <tfoot><tr><td></td><th scope="row">Total</th>${num(total.count)}<td></td><td></td>${num(shown(total.volume / 1000))}<td></td>
      ${num(shown(total.mass))}<td></td>${priced ? num(money(total.cost)) : ""}</tr></tfoot></table>
    ${without.map((line) => `<p class="quiet">${esc(line)}</p>`).join("")}`;
}

/** A price kept per kg, as the field shows it. */
const perShown = (kept) => (isInch() && kept && price(kept) !== null ? String(Number((price(kept) * 0.45359237).toFixed(2))) : kept ?? "");

function show(app) {
  const design = app.state.design.name;
  const lines = partLines(app);
  const choices = kept();
  const table = () => partsTable(lines, { ...choices, design });
  const materials = [...new Set(lines.map((l) => l.material).filter(Boolean))];
  const box = document.createElement("dialog");
  box.className = "save-dialog parts-list";
  box.setAttribute("aria-label", "Parts list");
  box.innerHTML = `<form method="dialog"><h2>Parts list</h2><div class="parts-table" tabindex="0"></div>
    <fieldset class="parts-prices"${materials.length ? "" : " hidden"}><legend>Price</legend>${materials.map((m) =>
      `<label><span>${esc(nice(m))}</span><input class="input num" inputmode="decimal" autocomplete="off" data-material="${esc(m)}" value="${
        esc(perShown(choices.prices[m]))}"><span class="quiet">per ${isInch() ? "lb" : "kg"}</span></label>`).join("")}</fieldset>
    <div class="actions"><button type="button" class="btn plain" data-copy>Copy as text</button>
      <button type="button" class="btn plain" data-csv>Save as CSV</button><button class="btn primary">Close</button></div></form>`;
  const out = box.querySelector(".parts-table");
  const draw = () => (out.innerHTML = html(table()));
  box.addEventListener("input", ({ target }) => {
    const material = target.dataset.material;
    if (!material) return;
    const bad = target.value.trim() !== "" && price(target.value) === null;
    target.setAttribute("aria-invalid", String(bad));
    if (target.value.trim()) choices.prices[material] = isInch() && !bad ? String(Number((price(target.value) / 0.45359237).toPrecision(6))) : target.value.trim();
    else delete choices.prices[material];
    keep(choices);
    draw();
  });
  box.addEventListener("change", ({ target }) => {
    const { line } = target.dataset;
    if (line === undefined) return;
    const id = `${design}|${line}`;
    choices.bought = choices.bought.filter((other) => other !== id);
    if (target.value === "bought") choices.bought.push(id);
    keep(choices);
  });
  // Enter in a price is not "Close".
  box.addEventListener("keydown", (e) => e.key === "Enter" && e.target.matches("input") && e.preventDefault());
  box.querySelector("[data-copy]").addEventListener("click", async ({ target }) => {
    try {
      await navigator.clipboard.writeText(asText(table()));
      target.textContent = "Copied";
    } catch {
      target.textContent = "Not copied";
    }
  });
  box.querySelector("[data-csv]").addEventListener("click", () => {
    const link = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(csvBlob(asCsv(table()))),
      download: `${fileName(design)} parts.csv`,
    });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    app.say(`Saved ${link.download}`);
  });
  box.addEventListener("close", () => box.remove());
  draw();
  document.body.append(box);
  box.showModal();
}

export function mountPartsList(app) {
  app.provide("parts", { run: () => show(app), can: () => Boolean(app.state.design) || "Open a design first" });
}
