// Your own keys and your own quick toolbar: a page of every command with its key, to change and to
// put in the title bar, and a sheet of the keys to print. What was changed is kept with the program.

import { button } from "./buttons.js";
import { command, COMMANDS } from "./commands.js";
import { matches, OTHERS } from "./keys.js";
import { lasting } from "./lasting.js";
import { WHERE } from "./search.js";
import { esc } from "./text.js";

const KEYS = "beachmark-keys";
const QUICK = "beachmark-quick";
export const USUAL_QUICK = ["save", "undo", "redo"];
export const MOST_QUICK = 8;

const ORIGINAL = new Map(COMMANDS.map((c) => [c.id, { key: c.key, also: c.also }]));

/** The key that was pressed, as it is printed, or "" for a modifier alone. */
export function keyName(e) {
  if (["Control", "Shift", "Alt", "Meta", "AltGraph", "CapsLock", "Dead", "Process", "Unidentified"].includes(e.key)) return "";
  const key = e.key === " " ? "Space" : e.key.length === 1 ? e.key.toUpperCase() : e.key;
  // Shift is part of a letter or a named key; a sign already says whether it was held.
  const shift = e.shiftKey && (key.length > 1 || /^[A-Z0-9]$/.test(key));
  return [e.ctrlKey || e.metaKey ? "Ctrl" : "", e.altKey ? "Alt" : "", shift ? "Shift" : "", key].filter(Boolean).join("+");
}

/** Why a key cannot be given to a command, or "" if it can. */
export function kept(keys) {
  if (/^(Tab|Enter|Escape|Backspace|Delete|Arrow(Up|Down|Left|Right)|Home|End|Page(Up|Down)|Shift\+Tab|Shift\+F10|\+|-)$/.test(keys)) {
    return `${keys} moves about in the model, lists and fields`;
  }
  if (/^Ctrl\+(C|X|V|A)$/.test(keys)) return `${keys} is for copying, pasting and selecting text`;
  if (/^(Alt\+F4|Ctrl\+W|F5|F11|F12|Ctrl\+R)$/.test(keys)) return `${keys} belongs to the window`;
  return "";
}

const press = (keys) => {
  const names = keys.split("+").map((n) => n || "+");
  const key = names.pop();
  return { key: key === "Space" ? " " : key, ctrlKey: names.includes("Ctrl"), altKey: names.includes("Alt"), shiftKey: names.includes("Shift") };
};

/** The other commands that answer to a key already. */
export const holders = (id, keys) =>
  COMMANDS.filter((c) => c.id !== id && [c.key, c.also].some((k) => k && matches(k, press(keys))));

/** Sets the keys of the table to what was chosen; the rest are as they came. */
export function applyKeys(chosen) {
  for (const c of COMMANDS) {
    const own = Object.hasOwn(chosen, c.id) ? chosen[c.id] : null;
    Object.assign(c, typeof own?.key === "string" ? { key: own.key, also: own.also ?? "" } : ORIGINAL.get(c.id));
  }
}

/** Gives `keys` to a command and takes it from every other. Returns what to keep. */
export function give(chosen, id, keys) {
  const next = { ...chosen };
  if (keys) {
    for (const other of holders(id, keys)) {
      const left = [other.key, other.also].filter((k) => k && !matches(k, press(keys)));
      next[other.id] = { key: left[0] ?? "", also: left[1] ?? "" };
    }
  }
  next[id] = { key: keys, also: "" };
  applyKeys(next);
  return next;
}

/** A command as it came, taking its key back from whoever was given it. */
export function original(chosen, id) {
  let next = { ...chosen };
  delete next[id];
  applyKeys(next);
  for (const keys of Object.values(ORIGINAL.get(id)).filter(Boolean)) {
    for (const other of holders(id, keys)) next[other.id] = { key: "", also: "" };
  }
  applyKeys(next);
  return next;
}

export const changed = (id) => {
  const c = command(id);
  const was = ORIGINAL.get(id);
  return c.key !== was.key || c.also !== was.also;
};

function read(name, fallback) {
  try {
    const value = JSON.parse(localStorage.getItem(name));
    return value && typeof value === "object" ? value : fallback;
  } catch {
    return fallback;
  }
}
function keep(name, short, value) {
  try {
    localStorage.setItem(name, JSON.stringify(value));
    lasting(short, name, 100);
  } catch {
    // No storage: it lasts for this page.
  }
}

export function mountCustomise(app) {
  let chosen = read(KEYS, {});
  let quick = [read(QUICK, USUAL_QUICK)].flat().filter((id) => command(id));
  applyKeys(chosen);
  const bar = document.querySelector(".top .quick");

  let drawn = "";
  function drawQuick() {
    const html = quick.filter((id) => app.has(id)).map((id) => button(app, id, "bare")).join("");
    if (html === drawn) return;
    drawn = html;
    bar.innerHTML = html;
    app.emit("commands"); // the dot on an unsaved setup is drawn again
  }
  app.on("commands", drawQuick);

  /** Where keys are printed outside their tips. */
  function relabel() {
    const find = document.querySelector(".find kbd");
    if (find) find.textContent = command("search").key;
    const help = document.querySelector('.top [data-menu="help"]');
    if (help) help.dataset.keys = command("help").key;
  }
  relabel();
  drawQuick();

  // ---------------------------------------------------------------- the sheet to print

  function sheet() {
    const groups = new Map();
    for (const c of COMMANDS) {
      if (!c.key || !app.has(c.id)) continue;
      const where = WHERE.get(c.id) ?? "Model and keyboard";
      if (!groups.has(where)) groups.set(where, []);
      groups.get(where).push([[c.key, c.also].filter(Boolean).join(", "), c.name]);
    }
    for (const [where, lines] of Object.entries(OTHERS)) groups.set(where, [...(groups.get(where) ?? []), ...lines]);
    const page = document.createElement("section");
    page.className = "key-sheet";
    page.innerHTML = `<h1>BeachMark3D keys</h1><div class="ks-columns">${[...groups].map(([name, lines]) =>
      `<div><h2>${esc(name)}</h2><dl>${lines.map(([keys, words]) => `<div><dt>${esc(words)}</dt><dd>${esc(keys)}</dd></div>`).join("")}</dl></div>`).join("")}</div>`;
    return page;
  }

  function print() {
    const page = sheet();
    document.body.append(page);
    document.body.classList.add("printing-keys");
    addEventListener("afterprint", () => {
      document.body.classList.remove("printing-keys");
      page.remove();
    }, { once: true });
    window.print();
  }

  // ---------------------------------------------------------------- the page of shortcuts

  function open() {
    if (document.querySelector("dialog.shortcuts")) return;
    const box = document.createElement("dialog");
    box.className = "save-dialog shortcuts";
    box.setAttribute("aria-label", "Keyboard shortcuts");
    box.innerHTML = `<form method="dialog"><h2>Keyboard shortcuts</h2>
      <input class="input" type="search" data-find aria-label="Find a command" placeholder="Find a command or a key" autocomplete="off">
      <p class="small ks-said" role="status"></p>
      <div class="ks-list"></div>
      <p class="quiet small">Tick Toolbar to keep a command at the top of the window, ${MOST_QUICK} at most.</p>
      <div class="actions"><button type="button" class="btn plain" data-all>All as they came</button>
        <button type="button" class="btn plain" data-print>Print the keys</button><span class="grow"></span><button class="btn primary">Close</button></div></form>`;
    const list = box.querySelector(".ks-list");
    const said = box.querySelector(".ks-said");
    const find = box.querySelector("[data-find]");
    let catching = ""; // the command that waits for its key

    const say = (words, html = "") => {
      said.textContent = words;
      said.insertAdjacentHTML("beforeend", html);
    };
    function draw() {
      const typed = find.value.trim().toLowerCase();
      const rows = COMMANDS.filter((c) => app.has(c.id) && `${c.name} ${c.key} ${WHERE.get(c.id) ?? ""}`.toLowerCase().includes(typed));
      list.innerHTML = `<table><thead><tr><th>Command</th><th>Key</th><th></th><th>Toolbar</th></tr></thead><tbody>${rows.map((c) => `<tr>
        <th scope="row">${esc(c.name)} <span class="quiet small">${esc(WHERE.get(c.id) ?? "")}</span></th>
        <td><button type="button" class="btn ks-key" data-key-of="${c.id}" aria-label="Change the key of ${esc(c.name)}">${
          catching === c.id ? "Press a key" : esc([c.key, c.also].filter(Boolean).join(", ")) || '<span class="quiet">None</span>'}</button></td>
        <td>${changed(c.id) ? `<button type="button" class="link small" data-original="${c.id}">As it came</button>` : ""}</td>
        <td><input type="checkbox" data-quick="${c.id}" aria-label="${esc(c.name)} in the toolbar"${quick.includes(c.id) ? " checked" : ""}></td></tr>`).join("")}</tbody></table>`;
    }
    const focus = (id) => list.querySelector(`[data-key-of="${id}"]`)?.focus();
    function store(next) {
      chosen = next;
      keep(KEYS, "keys", chosen);
      relabel();
      drawn = "";
      drawQuick();
      draw();
    }
    let wanted = null; // a key that another command has
    function set(id, keys) {
      catching = "";
      const others = holders(id, keys);
      const why = kept(keys);
      if (why) say(`${why}, and stays as it is.`);
      else if (others.length) {
        wanted = { id, keys };
        say(`${keys} is used by ${others.map((c) => c.name).join(" and ")}. `, '<button type="button" class="link" data-take>Give it to this one instead</button>');
      } else {
        say(`${command(id).name}: ${keys}`);
        return store(give(chosen, id, keys)), focus(id);
      }
      draw();
      focus(id);
    }

    box.addEventListener("keydown", (e) => {
      if (!catching) return;
      e.preventDefault();
      e.stopPropagation();
      const keys = keyName(e);
      if (!keys) return;
      const id = catching;
      if (keys === "Escape") {
        catching = "";
        say("Not changed.");
      } else if (keys === "Delete" || keys === "Backspace") {
        catching = "";
        say(`${command(id).name} has no key now.`);
        store(give(chosen, id, ""));
      } else return set(id, keys);
      draw();
      focus(id);
    });
    box.addEventListener("cancel", (e) => catching && e.preventDefault());
    box.addEventListener("click", (e) => {
      const t = e.target.closest("button");
      if (!t) return;
      if (t.dataset.keyOf) {
        catching = t.dataset.keyOf;
        say("Press the new key. Delete leaves it without one, Escape keeps the old one.");
        draw();
        focus(catching);
      } else if (t.dataset.original) {
        store(original(chosen, t.dataset.original));
        say("Back as it came.");
        focus(t.dataset.original);
      } else if (t.hasAttribute("data-take")) {
        say(`${command(wanted.id).name}: ${wanted.keys}`);
        store(give(chosen, wanted.id, wanted.keys));
        focus(wanted.id);
      } else if (t.hasAttribute("data-all")) {
        catching = "";
        quick = [...USUAL_QUICK];
        keep(QUICK, "quick", quick);
        applyKeys({});
        store({});
        say("Keys and toolbar are as they came.");
      } else if (t.hasAttribute("data-print")) {
        box.close();
        print();
      }
    });
    box.addEventListener("change", (e) => {
      const id = e.target.dataset.quick;
      if (!id) return;
      if (e.target.checked && quick.length >= MOST_QUICK) {
        e.target.checked = false;
        return say(`The toolbar is full. Untick one of its ${MOST_QUICK} first.`);
      }
      quick = e.target.checked ? [...quick, id] : quick.filter((other) => other !== id);
      keep(QUICK, "quick", quick);
      drawn = "";
      drawQuick();
    });
    find.addEventListener("input", draw);
    find.addEventListener("keydown", (e) => e.key === "Enter" && e.preventDefault());
    box.addEventListener("close", () => box.remove());
    draw();
    document.body.append(box);
    box.showModal();
  }

  app.provide("keys", open);
  return { open };
}
