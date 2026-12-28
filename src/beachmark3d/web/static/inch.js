// Inch units. The program works in SI and the files keep what was written; this turns what is
// shown into inches and pounds, and reads a bare number that is typed as the unit beside it.
// Temperatures stay in °C, and power, time, speed of turning and angles are the same in both.

import { lasting } from "./lasting.js";

const KEY = "beachmark-units";

let mode = false;
try {
  mode = globalThis.localStorage?.getItem(KEY) === "inch";
} catch {
  // No storage: metric.
}
export const isInch = () => mode;
export function setInch(on) {
  mode = Boolean(on);
  try {
    localStorage.setItem(KEY, mode ? "inch" : "metric");
  } catch {
    // The choice lasts while the window is open.
  }
}

const IN = 25.4; // mm, exact
const LBF = 4.4482216152605; // N, exact
const LB = 453.59237; // g, exact
const PSI = 6894.757293168; // Pa
const LBFIN = LBF * 0.0254; // N·m

// Metric unit as printed: [what one of it is in the other, the other as printed].
const SHOWN = {
  mm: [1 / IN, "in"], cm: [10 / IN, "in"], m: [1000 / (12 * IN), "ft"], "µm": [1000 / IN, "µin"],
  "mm²": [1 / IN ** 2, "in²"], "mm³": [1 / IN ** 3, "in³"], "cm²": [100 / IN ** 2, "in²"], "cm³": [1000 / IN ** 3, "in³"],
  "mm/s": [1 / IN, "in/s"], "m/s": [1000 / (12 * IN), "ft/s"], "m/s²": [1000 / (12 * IN), "ft/s²"],
  N: [1 / LBF, "lbf"], kN: [1000 / LBF, "lbf"], "N/mm": [IN / LBF, "lbf/in"],
  "N·m": [1 / LBFIN, "lbf·in"], "mN·m": [0.001 / LBFIN, "lbf·in"], "N·mm": [0.001 / LBFIN, "lbf·in"],
  g: [1000 / LB / 1000 * 16, "oz"], kg: [1000 / LB, "lb"],
  Pa: [1 / PSI, "psi"], kPa: [1e3 / PSI, "psi"], MPa: [1e6 / PSI, "psi"], GPa: [1e6 / PSI, "ksi"],
  "kg/m³": [1 / (LB / 1000) * 0.0254 ** 3, "lb/in³"], "g/cm³": [1000 / (LB / 1000) * 0.0254 ** 3, "lb/in³"],
  "MPa·m/s": [(1e6 / PSI) * (60000 / (12 * IN)), "psi·ft/min"],
  "mm³/(N·m)": [(1 / IN ** 3) / (1 / LBFIN), "in³/(lbf·in)"],
};
// Other ways the same units are written.
const AS = { "N m": "N·m", "N*m": "N·m", "N*mm": "N·mm", um: "µm", mm2: "mm²", mm3: "mm³", cm3: "cm³", "m/s2": "m/s²",
  "kg/m3": "kg/m³", "g/cm3": "g/cm³", "mm3/N/m": "mm³/(N·m)", "MPa m/s": "MPa·m/s" };

const RAISED = "⁻⁰¹²³⁴⁵⁶⁷⁸⁹";
function write(x) {
  if (x === 0) return "0";
  if (Math.abs(x) >= 1e7 || Math.abs(x) < 1e-3) {
    const [digits, power] = x.toExponential(2).split("e");
    return `${Number(digits)}×10${[...String(Number(power))].map((c) => (c === "-" ? "⁻" : RAISED[Number(c) + 1])).join("")}`;
  }
  return Number(x.toPrecision(3)).toLocaleString("en-GB", { maximumFractionDigits: 6 });
}
function read(text) {
  const [digits, power] = text.replace(/,/g, "").replace("−", "-").split("×10");
  const up = power ? Number([...power].map((c) => (c === "⁻" ? "-" : RAISED.indexOf(c) - 1)).join("")) : 0;
  return Number(digits) * 10 ** up;
}

const NUM = String.raw`[-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+|×10[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)?`;
const BETWEEN = String.raw`(?:\s+(?:to|and|or|×|x|→|±|\+/-)\s+|\s*–\s*)`;
// Three or more with commas, as in a point: "1, 2, 3 mm" and "1, 2 and 3 mm".
const LIST = String.raw`${NUM}(?:, ${NUM})+(?:, | and )${NUM}|${NUM}, ${NUM} and ${NUM}`;
const words = [...Object.keys(SHOWN), ...Object.keys(AS)].sort((a, b) => b.length - a.length)
  .map((u) => u.replace(/[*/()^]/g, "\\$&")).join("|");
// Numbers joined by "to", "×" and the like share the unit behind the last.
const QUANTITY = new RegExp(
  String.raw`(?<![\w.,\-])(${LIST}|${NUM}(?:${BETWEEN}${NUM})*)([  ]?)(${words})(?![\w²³]|[·*/]\w)`, "g");

// The report writes "7 N (range 5 to 9)": the two ends have the same unit.
const RANGED = new RegExp(String.raw`(?<![\w.,\-])(${NUM})([  ]?)(${words}) \(range (${NUM}) to (${NUM})\)`, "g");
const turned = (n, factor) => write(read(n) * factor);

/** `text` with every number that has a metric unit turned into inches and pounds. */
export function say(text) {
  if (!mode || !text) return text;
  const ranged = String(text).replace(RANGED, (all, x, space, unit, low, high) => {
    const [factor, other] = SHOWN[AS[unit] ?? unit];
    return `${turned(x, factor)}${space}${other} (range ${turned(low, factor)} to ${turned(high, factor)})`;
  });
  return ranged.replace(QUANTITY, (all, numbers, space, unit) => {
    // "2 g" is a mass and "2g" may be a name.
    if (!space && (unit === "g" || unit === "m")) return all;
    const [factor, other] = SHOWN[AS[unit] ?? unit];
    return `${numbers.replace(new RegExp(NUM, "g"), (n) => write(read(n) * factor))}${space}${other}`;
  });
}

// The units of fields and of charts, as they are typed: [factor, the other].
const TYPED = {
  mm: [1 / IN, "in"], "mm/s": [1 / IN, "in/s"], "m/s2": [1000 / (12 * IN), "ft/s2"], N: [1 / LBF, "lbf"],
  "N*m": [1 / LBFIN, "lbf*in"], "N*mm": [0.001 / LBFIN, "lbf*in"], "kg*cm": [1 / (0.028349523125 * 2.54 / 1000) / 1000, "oz*in"],
  g: [1000 / LB * 16 / 1000, "oz"], kg: [1000 / LB, "lb"], MPa: [1e6 / PSI, "psi"],
  um: [1 / (IN * 1000), "in"], "mm2": [1 / IN ** 2, "in2"], "mm3": [1 / IN ** 3, "in3"],
};

/** The unit shown in place of `unit`, or `unit` itself where both are the same. */
export const typedUnit = (unit) => (mode && Object.hasOwn(TYPED, unit) ? TYPED[unit][1] : unit);

/** A number of `unit` as it is shown: in the unit of `typedUnit(unit)`. */
export const shown = (x, unit) => (mode && Object.hasOwn(TYPED, unit) && Number.isFinite(x) ? x * TYPED[unit][0] : x);

/** A label that ends in a unit, such as "Mass of all, g" or "Torque (N·m)": [the new label, factor]. */
const LABEL = new RegExp(String.raw`(, |\s\()(${words})(\)?)(?=$|\s\()`);
export function label(text) {
  const found = mode && LABEL.exec(text);
  if (!found) return null;
  const [factor, other] = SHOWN[AS[found[2]] ?? found[2]];
  return [text.slice(0, found.index) + found[1] + other + found[3] + text.slice(found.index + found[0].length), factor];
}

const NUMBERS = new RegExp(String.raw`^\s*${NUM}(?:(?:\s*[–×]\s*|\s+to\s+)${NUM})*\s*$`);

// ---------------------------------------------------------------- the page

// What was there before it was turned, to turn it again or back.
const before = new WeakMap(); // text node or element -> {was, is} for each thing turned
const ATTRS = ["title", "data-tip", "aria-label"];
// Fields hold their own text, and what is marked stays metric.
const LEFT = "input, textarea, script, style, [data-metric], [contenteditable]";

function turn(holder, key, now, put, to) {
  const all = before.get(holder) ?? {};
  const was = all[key] && all[key].is === now ? all[key].was : now;
  const is = to(was);
  if (is === was) delete all[key];
  else all[key] = { was, is };
  before.set(holder, all);
  if (is !== now) put(is);
}

function textNode(node, to = say) {
  turn(node, "text", node.data, (v) => (node.data = v), to);
}

/** The column of a table under a head that names a unit: its bare numbers are turned too. */
function columns(table) {
  const heads = table.tHead?.rows[table.tHead.rows.length - 1]?.cells ?? table.rows[0]?.cells ?? [];
  let at = 0;
  for (const head of heads) {
    const column = at;
    at += head.colSpan;
    const node = [...head.childNodes].find((n) => n.nodeType === 3);
    if (!node) continue;
    const original = before.get(node)?.text?.was ?? node.data;
    const found = mode ? label(original) : null;
    const cells = [...table.rows].filter((row) => row.parentElement !== table.tHead && row !== head.parentElement)
      .map((row) => {
        let i = 0;
        return [...row.cells].find((c) => (i += c.colSpan) > column);
      });
    // A head is renamed only when every number under it can be turned with it.
    const stuck = found && cells.some((cell) => [...(cell?.childNodes ?? [])].some((child) => {
      const bare = child.nodeType === 3 ? before.get(child)?.number?.was ?? child.data : "";
      return /\d/.test(bare) && !NUMBERS.test(bare) && say(bare) === bare;
    }));
    if (stuck) continue;
    textNode(node, (was) => label(was)?.[0] ?? say(was));
    for (const cell of cells) {
      for (const child of cell?.childNodes ?? []) {
        if (child.nodeType !== 3) continue;
        const factor = found?.[1];
        const bare = before.get(child)?.number?.was ?? child.data;
        if (NUMBERS.test(bare) || before.get(child)?.number) {
          turn(child, "number", child.data, (v) => (child.data = v),
            (was) => (factor ? was.replace(new RegExp(NUM, "g"), (n) => write(read(n) * factor)) : was));
        }
      }
    }
  }
}

/** Turn what is under `root`, or back. */
export function page(root) {
  const element = root.nodeType === 1 ? root : root.parentElement;
  if (element?.closest(LEFT)) return;
  if (root.nodeType === 3) return root.parentElement?.closest("thead th") ? undefined : textNode(root, sayNode);
  if (root.nodeType !== 1) return;
  const walker = root.ownerDocument.createTreeWalker(root, 5 /* elements and text */);
  for (let node = root; node; node = walker.nextNode()) {
    if (node.nodeType === 3) {
      if (!node.parentElement.closest(`${LEFT}, thead th`)) textNode(node, sayNode);
    } else for (const name of ATTRS) {
      const value = node.getAttribute(name);
      if (value !== null && !node.closest("[data-metric]")) turn(node, name, value, (v) => node.setAttribute(name, v), say);
    }
  }
  const tables = new Set(root.querySelectorAll("table"));
  const own = element.closest("table");
  if (own) tables.add(own);
  for (const table of tables) if (!table.closest(LEFT)) columns(table);
}

/** A text node: a quantity, or a label of a field that names its unit. */
const sayNode = (was) => (mode ? label(was)?.[0] ?? say(was) : was);

/** Keep the page in the chosen units, whatever is drawn into it. */
export function watch(root) {
  const watching = new MutationObserver((changes) => {
    if (!mode) return;
    const seen = new Set();
    for (const change of changes) {
      if (change.type === "attributes") seen.add(change.target);
      else if (change.type === "characterData") seen.add(change.target);
      else for (const node of change.addedNodes) seen.add(node);
    }
    for (const node of seen) {
      if (!node.isConnected) continue;
      if (node.nodeType === 3 && node.parentElement?.closest("table")) page(node.parentElement.closest("table"));
      else page(node);
    }
    watching.takeRecords(); // what was just written is not turned again
  });
  watching.observe(root, { subtree: true, childList: true, characterData: true, attributeFilter: ATTRS });
  if (mode) page(root);
}

/** The report as a page in the chosen units. */
export function htmlPage(html) {
  if (!mode) return html;
  const doc = new DOMParser().parseFromString(html, "text/html");
  page(doc.body);
  return `<!doctype html>\n${doc.documentElement.outerHTML}`;
}

/** A number typed in a field that shows `unit` in the other system, back as the program keeps it. */
export function siText(text, unit) {
  const x = Number(text);
  if (typedUnit(unit) === unit || !String(text).trim() || !Number.isFinite(x)) return text;
  return String(Number((x / shown(1, unit)).toPrecision(6)));
}
/** The other way: what such a field shows. */
export function shownNumber(text, unit) {
  const x = Number(text);
  if (typedUnit(unit) === unit || !String(text).trim() || !Number.isFinite(x)) return text;
  return String(Number(shown(x, unit).toPrecision(5)));
}

/** The Units command: metric or inch, over the whole page. */
export function mountUnits(app) {
  watch(document.body);
  const choose = (on, text) => ({
    text, checked: mode === on,
    run() {
      if (mode === on) return;
      setInch(on);
      lasting("units", KEY);
      page(document.body);
      const unit = document.querySelector(".st-units");
      if (unit) unit.textContent = "";
      for (const event of ["names", "view", "loadcase", "result", "theme", "changes"]) app.emit(event);
      app.say(on ? "Shown in inches and pounds; temperatures stay in °C. Files keep what was written" : "Shown in metric units");
    },
  });
  app.provide("units", { items: () => [choose(false, "Metric: mm, N, g, MPa"), choose(true, "Inch: in, lbf, oz, psi")] });
}
