// Find a command: one field for every command, for the parts, joints and failures of the design, and
// for its sizes and settings, which take a new value here: "face width 12".

import { lasting } from "./lasting.js";
import { BAR, command, COMMANDS, MENUS, WORKSPACES } from "./commands.js";
import { icon } from "./icons.js";
import { fieldName, joinPath, parseQuantity, splitPath, storedText } from "./setup.js";
import { sizeName, useName } from "./tree.js";
import { cap, esc, fmt, nice, times, unit as printed } from "./text.js";

const USED = "beachmark-used";
const ALWAYS = ["nextopen", "run", "stop", "section", "fit", "save"]; // offered before anything is typed
const KINDS = { body: "Part", joint: "Joint", gear: "Gear pair", mode: "Failure" };
const JOINTS = { revolute: "revolute", prismatic: "slider", slider: "slider", cylindrical: "slider", fixed: "fixed" };

/** Where a command is found without the search: the first tab that has it, or its menu. */
export const WHERE = new Map([
  ...Object.entries(MENUS).filter(([menu]) => ["file", "view", "help"].includes(menu)).flatMap(([menu, ids]) =>
    ids.split(" ").map((id) => [id.replace(":", ""), cap(menu)])),
  ...[...WORKSPACES].reverse().flatMap(([space, name]) => BAR[space].flatMap(([, , ids]) => ids.split(" ").map((id) => [id.replace(/[+~]/, ""), name]))),
]);

/** What was typed: its words, and the value at its end if there is one. "planet 1" is both a name
 *  and a name with a value, so both are looked for. */
export function asked(text) {
  const words = (s) => s.toLowerCase().split(/[\s,]+/).filter(Boolean);
  const [, name, value] = /^(.*[^\s\d.+=-].*?)[\s=]+([-+]?(?:\d+\.?\d*|\.\d+)(?:\s*[a-zµ°%][\w µ°%*·/^]*)?)$/i.exec(text.trim()) ?? [];
  return { all: words(text), name: name ? words(name) : [], value: value ?? "" };
}

/** How well the words fit a text: 0 where one is missing, more for the start of a word. */
export function fits(words, text, more = "") {
  const at = ` ${text.toLowerCase().replace(/[-,.()]/g, " ")}`;
  let sum = 0;
  for (const typed of words) {
    const word = typed.replace(/(?<=\w)-(?=\w)/g, " "); // "run-up" is two words in the text above
    if (at.includes(` ${word}`)) sum += 4;
    else if (at.includes(word)) sum += 2;
    else if (more.toLowerCase().includes(typed)) sum += 1;
    else return 0;
  }
  // Of two that fit, the shorter says less that was not asked for.
  return sum / words.length + 1 / (1 + text.length);
}

const best = (list, words, most, of = (item) => [item.name]) => list
  .map((item) => [fits(words, ...of(item)), item]).filter(([score]) => score > 0)
  .sort(([a], [b]) => b - a).slice(0, most).map(([, item]) => item);

/** The parts, joints, gear pairs and failures of the design. */
export function placesOf({ design, loadcase, result }) {
  if (!design) return [];
  return [
    ...design.bodies.map((b) => ({ ref: { kind: "body", name: b.name }, name: cap(nice(b.name)), icon: "part" })),
    ...design.joints.map((j) => ({ ref: { kind: "joint", name: j.name }, name: cap(nice(j.name)), icon: JOINTS[j.kind] ?? "joint" })),
    ...Object.keys(loadcase?.gear ?? {}).map((name) => ({ ref: { kind: "gear", name }, name: cap(nice(name)), icon: "gear" })),
    ...(result?.report.ranking ?? []).map((r) => ({ ref: { kind: "mode", name: r.mode }, name: r.name, icon: "warning",
      note: r.reserve.unlimited?.median ? "No limit" : times(r.reserve.median) })),
  ];
}

// Looked up like this because a part or a size may be called "constructor".
const own = (object, key) => (Object.hasOwn(object ?? {}, key) ? object[key] : undefined);

const LEAD = /^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*([^+±(]*?)(\s*(?:\+\/-|±).*)?$/i;

/** Everything that holds a number: the sizes of the parts, once for all copies of one, and the
 *  settings. `edit(text)` gives the change that a new value makes, or {bad: why}. */
export function valuesOf(app) {
  const { design, loadcase, schema, params } = app.state;
  if (!design) return [];
  const seen = new Set();
  const sizes = design.bodies.flatMap((body) => (body.editable === false ? [] : body.params ?? []).flatMap((p) => {
    const use = useName(body.name);
    if (seen.has(`${use} ${p.name}`)) return [];
    seen.add(`${use} ${p.name}`);
    const typed = own(own(params, use), p.name) ?? own(own(params, body.name), p.name);
    const shown = typed ?? p.value;
    return [{
      name: `${cap(nice(use))}, ${sizeName(app, body.name, p.name).slice(`the ${nice(body.name)}'s `.length)}`, icon: "ruler",
      now: typeof shown === "number" ? fmt(shown) : String(shown), unit: p.unit ?? "", ref: { kind: "body", name: body.name },
      edit(text) {
        const read = parseQuantity(text, p.unit ?? "");
        // In the size's own unit, as the design has it, whatever unit was typed.
        return read.kind === "number" ? { part: use, param: p.name, value: `${read.number} ${p.unit ?? ""}`.trim() } : { bad: read.message ?? "Needs a number" };
      },
    }];
  }));

  const settings = [];
  const walk = (value, keys) => {
    if (value && typeof value === "object" && !("value" in value)) {
      for (const [key, inside] of Object.entries(value)) walk(inside, [...keys, key]);
      return;
    }
    const ranged = value && typeof value === "object";
    const [, number, unit, spread = ""] = LEAD.exec(String(ranged ? value.value : value)) ?? [];
    // A direction is three numbers, and none of them means anything by itself.
    if (number === undefined || typeof value === "boolean" || ["direction", "at"].includes(keys.at(-2)) || !unit) return;
    const path = joinPath(keys);
    settings.push({
      name: fieldName(path, design, schema, loadcase), icon: "settings", now: number, unit: unit.trim(), path,
      edit(text) {
        if (ranged) return { bad: "It has a range. Enter opens it in Properties" };
        const read = parseQuantity(text, unit.trim());
        if (read.kind !== "number") return { bad: read.message ?? "Needs a number" };
        return { path: splitPath(path), value: `${storedText(text, unit.trim())}${spread}` };
      },
    });
  };
  walk(loadcase ?? {}, []);
  return [...sizes, ...settings];
}

/** The rows for what was typed, in groups: [heading, rows]. */
export function found(app, text) {
  const { all, name, value } = asked(text);
  const there = COMMANDS.filter((c) => c.id !== "search" && app.has(c.id));
  if (!all.length) {
    const used = lately().filter((id) => there.some((c) => c.id === id)).slice(0, 4).map(command);
    const bar = BAR[app.state.workspace].flatMap(([, , ids]) => ids.split(" ")).map((id) => command(id.replace(/[+~]/, "")));
    const able = (c) => app.has(c.id) && app.can(c.id) && !used.includes(c);
    const here = bar.filter(able).slice(0, 6);
    const [, open] = WORKSPACES.find(([id]) => id === app.state.workspace);
    const always = ALWAYS.map(command).filter((c) => able(c) && !here.includes(c)).slice(0, 4);
    return [["Used lately", used], [open, here], ["On every tab", always]].map(([words, list]) => [words, list.map((c) => ({ command: c }))]);
  }
  const values = valuesOf(app);
  const named = best(values, all, 4);
  const sized = value ? best(values, name, 5).map((item) => ({ value: item, to: value, change: item.edit(value) })) : [];
  const places = best(placesOf(app.state), all, 5);
  const commands = best(there, all, 8, (c) => [`${c.name} ${c.word}`, `${c.tip} ${WHERE.get(c.id) ?? ""}`]);
  commands.sort((a, b) => app.can(b.id) - app.can(a.id)); // stays in order of fit within each half
  // With a value typed, a command or a place only counts where its name has the number too.
  return [
    ["Sizes and settings", [...sized, ...named.map((item) => ({ value: item }))]],
    ["In this design", places.map((place) => ({ place }))],
    ["Commands", commands.map((c) => ({ command: c }))],
  ].sort(([a], [b]) => (value ? 0 : (b === "Commands" && strong(commands[0], all)) - (a === "Commands" && strong(commands[0], all))));
}

/** Whether a command is named by exactly the words typed, so that it goes first. */
const strong = (c, words) => Boolean(c) && fits(words, `${c.name} ${c.word}`) >= 4;

function lately() {
  try {
    return JSON.parse(localStorage.getItem(USED)) ?? [];
  } catch {
    return [];
  }
}
function remember(id) {
  try {
    localStorage.setItem(USED, JSON.stringify([id, ...lately().filter((other) => other !== id)].slice(0, 12)));
    lasting("used", USED);
  } catch {
    // No storage: nothing is remembered.
  }
}

export function mountSearch(app) {
  lasting("used", USED);
  let box = null;

  function open(text = "") {
    if (box) return box.querySelector("input").select();
    const field = document.querySelector(".find");
    const back = document.activeElement;
    box = Object.assign(document.createElement("div"), { className: "search", popover: "auto" });
    box.innerHTML = `<label class="search-field">${icon("search")}<input type="text" role="combobox" aria-expanded="true" aria-controls="search-list"
        aria-autocomplete="list" aria-label="Find a command, a part or a size" autocomplete="off" spellcheck="false"><kbd>Esc</kbd></label>
      <div class="search-list" id="search-list" role="listbox" aria-label="Found"></div>
      <div class="search-foot"><span>↑ ↓ choose</span><span>Enter use</span><span class="grow"></span>${app.state.design ? `<span>Set a size: <b>${esc(sample())}</b></span>` : ""}</div>`;
    document.body.append(box);
    const input = box.querySelector("input");
    const list = box.querySelector(".search-list");
    let rows = [];
    let at = 0;

    const mark = (name, words) => {
      const [first = ""] = words;
      const i = first ? name.toLowerCase().indexOf(first) : -1;
      return i < 0 ? esc(name) : `${esc(name.slice(0, i))}<mark>${esc(name.slice(i, i + first.length))}</mark>${esc(name.slice(i + first.length))}`;
    };
    function row(item, i, words) {
      const { command: c, place, value } = item;
      const off = c ? app.why(c.id) : item.change?.bad ?? "";
      const u = (text) => (text && text !== "°" ? ` ${printed(text)}` : printed(text));
      const [drawing, name, end] = c ? [c.icon, c.name, `<span class="quiet">${WHERE.get(c.id) ?? ""}</span><kbd>${c.key}</kbd>`]
        : place ? [place.icon, place.name, `<span class="quiet">${place.note ? `${place.note} ` : ""}${KINDS[place.ref.kind]}</span>`]
          : [value.icon, value.name, item.to
            ? `<span class="num"><span class="quiet">${esc(value.now)} →</span> <b>${esc(item.to)}</b>${/[a-zµ°%]/i.test(item.to) ? "" : esc(u(value.unit))}</span>`
            : `<span class="num">${esc(value.now)}${esc(u(value.unit))}</span>`];
      return `<div role="option" id="search-${i}" data-row="${i}" aria-selected="${i === at}" ${off ? 'aria-disabled="true"' : ""}>
        ${icon(drawing)}<span class="grow clip">${mark(name, words)}${off ? `<small>${esc(off)}</small>` : ""}</span>${end}</div>`;
    }
    function draw() {
      const { all } = asked(input.value);
      const groups = found(app, input.value).filter(([, items]) => items.length);
      rows = groups.flatMap(([, items]) => items);
      at = Math.min(at, Math.max(0, rows.length - 1));
      let i = 0;
      list.innerHTML = groups.map(([words, items]) => `<div class="label" role="presentation">${words}</div>${
        items.map((item) => row(item, i++, all)).join("")}`).join("") || '<div class="label">Nothing by that name</div>';
      if (rows.length) input.setAttribute("aria-activedescendant", `search-${at}`);
      else input.removeAttribute("aria-activedescendant");
    }
    const point = (to) => {
      if (!rows.length) return;
      at = (to + rows.length) % rows.length;
      for (const el of list.querySelectorAll("[role=option]")) el.setAttribute("aria-selected", String(Number(el.dataset.row) === at));
      input.setAttribute("aria-activedescendant", `search-${at}`);
      list.querySelector("[aria-selected=true]").scrollIntoView({ block: "nearest" });
    };
    function use(item) {
      if (!item) return;
      const { command: c, place, value, change } = item;
      if (c ? app.why(c.id) : change?.bad && !value.path) return; // it says why, and stays
      close();
      if (c) {
        remember(c.id);
        app.do(c.id);
      } else if (place) app.select(place.ref);
      else if (change && !change.bad) {
        app.change([change], `${value.name}, ${value.now} to ${item.to}`);
        if (value.ref) app.select(value.ref);
      } else if (value.path) app.emit("ask", { path: value.path });
      else {
        app.select(value.ref);
        app.do("sizes");
      }
    }
    const close = () => box?.hidePopover();

    input.addEventListener("input", () => {
      at = 0;
      draw();
      list.scrollTop = 0;
    });
    input.addEventListener("keydown", (e) => {
      const to = { ArrowDown: at + 1, ArrowUp: at - 1, PageDown: Math.min(at + 8, rows.length - 1), PageUp: Math.max(at - 8, 0) }[e.key];
      if (to !== undefined) point(to);
      else if (e.key === "Enter" && !e.ctrlKey) use(rows[at]);
      else if (e.key === "Escape") close();
      else return;
      e.preventDefault();
      e.stopPropagation();
    });
    list.addEventListener("pointermove", (e) => {
      const i = Number(e.target.closest("[data-row]")?.dataset.row ?? at);
      if (i !== at) point(i);
    });
    list.addEventListener("pointerdown", (e) => e.preventDefault()); // the field keeps the keyboard
    list.addEventListener("click", (e) => use(rows[e.target.closest("[data-row]")?.dataset.row]));
    box.addEventListener("toggle", ({ newState }) => {
      if (newState !== "closed") return;
      const lost = document.activeElement === document.body || box.contains(document.activeElement);
      box.remove();
      box = null;
      if (lost) back?.focus({ preventScroll: true });
    });

    input.value = text;
    draw();
    box.showPopover();
    // It opens over its own field, so that the eye does not have to move.
    const shown = field?.getBoundingClientRect();
    // The start page has no such field.
    const from = shown?.width ? shown : { width: 0, right: innerWidth / 2 + 220, top: 60 };
    const wide = Math.min(Math.max(440, from.width + 120), innerWidth - 16);
    box.style.width = `${wide}px`;
    box.style.left = `${Math.max(8, Math.min(from.right - wide + 3, innerWidth - wide - 8))}px`;
    box.style.top = `${Math.max(2, from.top - 3)}px`;
    input.focus();
  }

  /** An example that works here: a size of this design. */
  const sample = () => {
    const [value] = valuesOf(app).filter((v) => v.ref && !v.edit("1").bad);
    return value ? `${value.name.replace(/^.*, /, "")} ${value.now}` : "load 20";
  };

  app.provide("search", () => open());
}
