// The keys: those of the commands (commands.js), and those that move the keyboard between the areas
// and inside a group.

import { about } from "./about.js";
import { COMMANDS } from "./commands.js";

export const VERSION = "0.1.0";

const $ = (selector) => document.querySelector(selector);

/** Keys that are no command, for the list. */
export const OTHERS = {
  Model: [["← → ↑ ↓", "Turn, with the model chosen"], ["+ −", "Nearer and farther"]],
  Measuring: [["Backspace", "Take the last place back"], ["Ctrl+C", "Copy what was measured"], ["Escape", "Stop measuring"]],
  Playing: [["← →", "One step, on the running time"], ["PageUp PageDown", "Ten steps"], ["Home End", "Start and end"]],
  "Lists and fields": [["↑ ↓", "Move in a list or a group"], ["← →", "Close and open a group of parts"],
    ["Shift+F10", "Menu of a part, joint or failure"], ["Tab", "Next group or field"],
    ["Enter", "Use the value or press the button"]],
};

const NAMES = { Space: " " };

/** Whether a key event is the one printed as `keys`. */
export function matches(keys, e) {
  const names = keys.split("+").map((n) => n || "+");
  const key = names.pop();
  if (names.includes("Ctrl") !== Boolean(e.ctrlKey || e.metaKey) || names.includes("Alt") !== Boolean(e.altKey)) return false;
  // A sign such as "?" is typed with Shift on some keyboards and without on others.
  if (!/^[^a-z0-9 ]$/i.test(key) && names.includes("Shift") !== Boolean(e.shiftKey)) return false;
  return (NAMES[key] ?? key).toLowerCase() === String(e.key).toLowerCase();
}

const FIELD = "input:not([type=range], [type=checkbox], [type=radio]), textarea, select, [contenteditable]";
// Space presses these; the switch between the two views of the chart is none of them.
const PRESSED = "input:not([name=tm-view]), textarea, select, button, summary, a, [contenteditable]";

// These store what was being typed first, because they need it.
const LEAVE = ["save", "saveas", "run", "undo", "redo"];

export function mountKeys(app) {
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
  app.on("result", (what) => {
    if (!what?.ran || !byKeys) return;
    promised = true;
    app.say("Test finished. F6 to the results");
  });
  $(".ribbon").addEventListener("click", (e) => {
    if (e.target.closest("[data-do=run]")) byKeys = !e.detail;
  });

  addEventListener("keydown", (e) => {
    if (document.querySelector("dialog[open]")) return; // it has the keyboard
    const found = COMMANDS.find((c) => [c.key, c.also].some((keys) => keys && matches(keys, e)));
    // The key of a command that is not in the program is left to the browser.
    if (!found || e.defaultPrevented || !app.has(found.id)) return;
    const { target } = e;
    const { id, key } = found;
    const typing = target.closest?.(`${FIELD}, .menu`);
    if (typing && !/^(Ctrl|Alt|Shift\+F|F\d)/.test(key)) return;
    if (id === "home" && !target.matches?.(".view canvas")) return;
    if (id === "play" && (e.repeat || target.closest?.(PRESSED))) return;
    // These two are pressed in passing, and then nothing has to be said.
    if (["none", "uncheck", "play"].includes(id) && !app.can(id)) return;
    // In a field, Ctrl+Z first takes back what is typed there and not yet in use.
    if (["undo", "redo"].includes(id) && target === uncommitted && target.value !== target.defaultValue) return;
    // Escape also ends a pick in the model, which listens for it itself.
    if (id !== "none") {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
    if (id === "run") byKeys = true;
    const act = () => app.do(id);
    if (LEAVE.includes(id)) beside(act);
    else act();
  }, true);

  mountAreas();
  mountGroups();
}

// ---------------------------------------------------------------- areas and groups

const AREAS = [".help-pane", ".top", ".ribbon", ".tree-pane", ".setup-pane", ".strip", ".view", ".dock", ".right", ".foot"];
const FOCUSABLE = 'button, input, select, summary, a[href], [tabindex]';
const shown = (el) => el.checkVisibility({ visibilityProperty: true });
const usable = (el) => !el.disabled && el.tabIndex >= 0 && shown(el);
const last = new Map(); // area -> where the keyboard was last in it
let promised = false; // the status line has said that F6 goes to the results

const areaOf = (el) => AREAS.find((a) => el?.closest?.(a));

/** F6: on to the next area, to where the keyboard was last. */
export function area(way) {
  if (promised && way > 0) {
    promised = false;
    const to = [...($(".right")?.querySelectorAll(FOCUSABLE) ?? [])].find(usable);
    if (to) return to.focus();
  }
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
  group($(".top"), "button:not([role=tab])", ALONG);
  group($(".ribbon"), "button", { ...ALONG, ArrowUp: -1, ArrowDown: 1 });
  group($(".strip"), "button", ALONG);
  const cube = $(".viewcube");
  if (cube) group(cube, "button", { ...ALONG, ArrowUp: -1, ArrowDown: 1 });

  // After a click of the mouse on a command, the keyboard goes back to the model.
  for (const root of [$(".top"), $(".ribbon"), $(".strip")]) {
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

/** Every key with what it does, in the groups of the list. */
export function keyList() {
  const of = (...ids) => ids.map((id) => COMMANDS.find((c) => c.id === id)).filter((c) => c.key);
  const view = COMMANDS.slice(COMMANDS.findIndex((c) => c.id === "solid"), COMMANDS.findIndex((c) => c.id === "props"));
  const item = COMMANDS.slice(COMMANDS.findIndex((c) => c.id === "props")).filter((c) => c.id !== "play");
  const first = COMMANDS.findIndex((c) => c.id === "drive");
  const work = COMMANDS.slice(first).filter((c) => ![...view, ...item, ...of("play")].includes(c));
  const rest = COMMANDS.slice(0, first).filter((c) => c.id !== "filter");
  const lines = (list) => list.filter((c) => c.key).map((c) => ({ id: c.id, keys: c.also ? `${c.key}, ${c.also}` : c.key, words: c.name }));
  const others = (name) => OTHERS[name].map(([keys, words]) => ({ keys, words }));
  return {
    Program: lines(rest), "Setup and results": lines(work), Model: [...lines(view), ...others("Model")], "What is chosen": lines(item),
    Measuring: others("Measuring"), Playing: [...lines(of("play")), ...others("Playing")], "Lists and fields": [...lines(of("filter")), ...others("Lists and fields")],
  };
}

export function showKeys(app) {
  const all = keyList();
  const columns = [["Program", "Setup and results"], ["Model", "What is chosen"], ["Measuring", "Playing", "Lists and fields"]];
  const list = (name) => `<h3>${name}</h3><dl>${all[name].filter((k) => !k.id || app.has(k.id)).map((k) =>
    `<div><dt>${k.words}</dt><dd>${k.keys}</dd></div>`).join("")}</dl>`;
  dialog("Keyboard shortcuts",
    `<div class="key-columns">${columns.map((names) => `<div>${names.map(list).join("")}</div>`).join("")}</div>`,
    "keys");
}

export const showAbout = () => about(VERSION);
