// Every key of the app: one table, from which the handler, the tips and the list are made. Also
// how the keyboard moves between the areas and inside a group.

import { hide, lookAt } from "./menus.js";

export const VERSION = "0.1.0";

const $ = (selector) => document.querySelector(selector);
const click = (selector) => () => $(selector)?.click();
const tool = (key) => click(`.strip [data-keys="${key}"]`);

/** Each key: `keys` as printed, `words`, and `run(app, layout, event)` where it is handled here.
 *  `inFields`: also while typing. `takes`: another part of the page would answer it too. */
export const KEYS = {
  Program: [
    { id: "open", keys: "Ctrl+O", words: "Open files", inFields: true, run: () => $("#picker").click() },
    { id: "save", keys: "Ctrl+S", words: "Save the setup", inFields: true, leave: true,
      run: (app) => app.state.design && app.exportToml() },
    { id: "saveAs", keys: "Ctrl+Shift+S", words: "Save the setup as", inFields: true, leave: true,
      run: (app) => app.state.design && app.exportToml({ ask: true }) },
    { id: "run", keys: "Ctrl+Enter", words: "Run the test", inFields: true, leave: true, run: (app) => app.run() },
    { id: "undo", keys: "Ctrl+Z", words: "Undo", inFields: true, leave: true, history: true, run: (app) => app.undo() },
    { id: "redo", keys: "Ctrl+Y", words: "Redo", inFields: true, leave: true, history: true, run: (app) => app.redo() },
    { id: "redo2", keys: "Ctrl+Shift+Z", words: "Redo", inFields: true, leave: true, history: true, run: (app) => app.redo() },
    { id: "left", keys: "Ctrl+1", words: "Parts and setup, on or off", inFields: true,
      run: (app, layout) => layout.toggle("left") },
    { id: "right", keys: "Ctrl+3", words: "Results, on or off", inFields: true,
      run: (app, layout) => layout.toggle("right") },
    { keys: "F6", words: "Next area", inFields: true, run: () => area(1) },
    { keys: "Shift+F6", words: "Area before", inFields: true, run: () => area(-1) },
    { id: "help", keys: "F1", words: "This list", inFields: true, run: () => showKeys() },
    { keys: "?", words: "This list", run: () => showKeys() },
  ],
  Model: [
    { keys: "F", words: "Fit the model in the view", run: (app) => app.emit("fit") },
    { keys: "Home", words: "First view, with the model chosen", only: ".view canvas", run: click(".viewcube-home") },
    { keys: "← → ↑ ↓", words: "Turn, with the model chosen" },
    { keys: "+ −", words: "Nearer and farther" },
    { keys: "1", words: "Parts as designed", takes: true, run: tool("1") },
    { keys: "2", words: "Painted by reserve", takes: true, run: tool("2") },
    { keys: "3", words: "Transparent", takes: true, run: tool("3") },
    { keys: "G", words: "Forces", takes: true, run: tool("G") },
    { keys: "J", words: "Joints", takes: true, run: tool("J") },
    { keys: "P", words: "Paths", takes: true, run: tool("P") },
    { keys: "E", words: "Exploded view", takes: true, run: tool("E") },
    { keys: "S", words: "Section", takes: true, run: tool("S") },
    { keys: "Z", words: "Look at what is chosen", run: (app) => lookAt(app, app.state.selected) },
    { keys: "H", words: "Hide or show the chosen part", run: (app) => hide(app, "one") },
    { keys: "Shift+H", words: "Hide the other parts", run: (app) => hide(app, "others") },
    { keys: "Alt+H", words: "Show all parts", run: (app) => hide(app, "all") },
    // The pick of a joint in the model listens for Escape too.
    { keys: "Escape", words: "Choose nothing", run: (app) => app.select(null) },
  ],
  Playing: [
    { keys: "Space", words: "Play or pause", takes: true, run: click(".tm-play") },
    { keys: "← →", words: "One step, on the running time" },
    { keys: "PageUp PageDown", words: "Ten steps" },
    { keys: "Home End", words: "Start and end" },
  ],
  "Lists and fields": [
    { keys: "/", words: "Filter the model list", run: filter },
    { keys: "↑ ↓", words: "Move in a list or a group" },
    { keys: "← →", words: "Close and open a group of parts" },
    { keys: "Shift+F10", words: "Menu of a part, joint or failure" },
    { keys: "Tab", words: "Next group or field" },
    { keys: "Enter", words: "Use the value or press the button" },
  ],
};

const all = Object.values(KEYS).flat();
export const keyOf = (id) => all.find((k) => k.id === id).keys;

const NAMES = { Space: " " };

/** Whether a key event is the one printed as `keys`. */
export function matches(keys, e) {
  const names = keys.split("+").map((n) => n || "+");
  const key = names.pop();
  if (names.includes("Ctrl") !== Boolean(e.ctrlKey || e.metaKey) || names.includes("Alt") !== Boolean(e.altKey)) return false;
  // "?" is typed with Shift on most keyboards and without on some.
  if (key !== "?" && names.includes("Shift") !== Boolean(e.shiftKey)) return false;
  return (NAMES[key] ?? key).toLowerCase() === String(e.key).toLowerCase();
}

const FIELD = "input:not([type=range], [type=checkbox], [type=radio]), textarea, select, [contenteditable]";
// Space presses these; the switch between the two views of the chart is none of them.
const PRESSED = "input:not([name=tm-view]), textarea, select, button, summary, a, [contenteditable]";

function filter() {
  $("#app").classList.remove("no-left");
  $(".tree-pane [data-filter]")?.focus();
}

export function mountKeys(app, layout) {
  let uncommitted = null; // the field that holds typing not yet taken from it
  addEventListener("input", (e) => (uncommitted = e.target), true);
  addEventListener("change", () => (uncommitted = null), true);
  /** Do `act` with the keyboard out of its field, because a panel drawn again leaves the field
   *  that has it alone, and a field stores its value when it is left. */
  const beside = (act) => {
    const field = document.activeElement;
    if (!field?.matches("input, textarea, select")) return act();
    field.blur();
    act();
    setTimeout(() => field.focus()); // after its panel is drawn again, with the new value
  };

  let byKeys = false; // the test was started with the keyboard
  app.on("result", (what) => what?.ran && byKeys && app.say("Test finished. F6 to the results"));
  $(".head").addEventListener("click", (e) => {
    if (e.target.closest("[data-do=run]")) byKeys = !e.detail;
  });

  addEventListener("keydown", (e) => {
    if (document.querySelector("dialog[open]")) return; // it has the keyboard
    const found = all.find((k) => k.run && matches(k.keys, e));
    if (!found || e.defaultPrevented) return;
    const target = e.target;
    if (!found.inFields && target.closest?.(`${FIELD}, .menu`)) return;
    if (found.only && !target.matches?.(found.only)) return;
    if (found.keys === "Space" && (e.repeat || target.closest?.(PRESSED) || $(".tm-play")?.disabled)) return;
    // In a field, Ctrl+Z first takes back what is typed there and not yet in use.
    if (found.history && target === uncommitted && target.value !== target.defaultValue) return;
    if (found.keys !== "Escape") e.preventDefault();
    if (found.takes) e.stopImmediatePropagation();
    if (found.id === "run") byKeys = true;
    const act = () => found.run(app, layout, e);
    if (found.leave) beside(act);
    else act();
  }, true);

  mountAreas();
  mountGroups();
}

// ---------------------------------------------------------------- areas and groups

const AREAS = [".head", ".tree-pane", ".setup-pane", ".view", ".bottom", ".right"];
const FOCUSABLE = 'button, input, select, summary, a[href], [tabindex]';
const shown = (el) => el.checkVisibility({ visibilityProperty: true });
const usable = (el) => !el.disabled && el.tabIndex >= 0 && shown(el);
const last = new Map(); // area -> where the keyboard was last in it

const areaOf = (el) => AREAS.find((a) => el?.closest?.(a));

/** F6: on to the next area, to where the keyboard was last. */
function area(way) {
  const at = AREAS.indexOf(areaOf(document.activeElement));
  for (let i = 1; i <= AREAS.length; i++) {
    const name = AREAS[(at + way * i + AREAS.length * 2) % AREAS.length];
    const root = $(name);
    if (!root || !shown(root)) continue;
    const before = last.get(name);
    const to = name === ".view" ? root.querySelector("canvas")
      : before?.isConnected && usable(before) ? before
        : [...root.querySelectorAll(FOCUSABLE)].find(usable);
    if (!to || !shown(to)) continue;
    to.focus();
    return;
  }
}

function mountAreas() {
  addEventListener("focusin", (e) => {
    const name = areaOf(e.target);
    if (name) last.set(name, e.target);
  });
}

/** One Tab stop for a group; the arrow keys move inside it. */
function group(root, items, arrows) {
  let current = null;
  const list = () => [...root.querySelectorAll(items)].filter(shown);
  const settle = () => {
    const found = list();
    const stop = found.includes(current) ? current : found[0]; // the first, until the keyboard has been in
    for (const el of root.querySelectorAll(items)) el.tabIndex = el === stop ? 0 : -1;
  };
  root.addEventListener("focusin", (e) => {
    if (!e.target.matches(items)) return;
    current = e.target;
    settle();
  });
  root.addEventListener("keydown", (e) => {
    const way = arrows[e.key];
    if (way === undefined || e.ctrlKey || e.metaKey || e.altKey || !e.target.matches(items)) return;
    e.preventDefault();
    const found = list();
    const at = found.indexOf(e.target);
    const to = way === "first" ? 0 : way === "last" ? found.length - 1 : (at + way + found.length) % found.length;
    found[to].focus();
  });
  new MutationObserver(settle).observe(root, { subtree: true, childList: true, attributeFilter: ["hidden"] });
  settle();
}

const ALONG = { ArrowLeft: -1, ArrowRight: 1, Home: "first", End: "last" };

function mountGroups() {
  group($(".head"), "button, select", ALONG);
  group($(".strip"), "button", ALONG);
  const cube = $(".viewcube");
  if (cube) group(cube, "button", { ...ALONG, ArrowUp: -1, ArrowDown: 1 });

  // After a click of the mouse on the header or the tools, the keyboard goes back to the model.
  for (const root of [$(".head"), $(".strip")]) {
    root.addEventListener("click", (e) => {
      if (!e.detail || !e.target.closest("button")) return;
      setTimeout(() => {
        if (root.contains(document.activeElement) || document.activeElement === document.body) {
          $(".view canvas:not([hidden])")?.focus({ preventScroll: true, focusVisible: false });
        }
      });
    });
  }
}

// ---------------------------------------------------------------- the list, and about

function dialog(label, html, className = "") {
  const box = document.createElement("dialog");
  box.className = `save-dialog ${className}`;
  box.setAttribute("aria-label", label);
  box.innerHTML = `<form method="dialog"><h2>${label}</h2>${html}
    <div class="actions"><button class="btn primary">Close</button></div></form>`;
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
}

export function showKeys() {
  const columns = [["Program", "Playing"], ["Model", "Lists and fields"]];
  const list = (name) => `<h3>${name}</h3><dl>${KEYS[name].map((k) =>
    `<div><dt>${k.words}</dt><dd>${k.keys}</dd></div>`).join("")}</dl>`;
  dialog("Keyboard shortcuts",
    `<div class="key-columns">${columns.map((names) => `<div>${names.map(list).join("")}</div>`).join("")}</div>`,
    "keys");
}

export const showAbout = () =>
  dialog("About BeachMark3D",
    `<p>Version ${VERSION}, Apache-2.0 licence.</p><p>Your designs stay on this computer: nothing leaves it.</p>`);
