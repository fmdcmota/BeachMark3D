// Menus: how one looks and works, those made of commands, and those of a right click on a part,
// joint, failure or the model.

import { command, MENUS } from "./commands.js";
import { icon } from "./icons.js";
import { nice, percent, duration, times } from "./text.js";

/** Open a menu under a button, or at a point {x, y}. Items are {text, icon, note, run, checked,
 *  disabled}, {label}, or null for a line. `disabled` may say why, in words. */
export function openMenu(at, items) {
  const button = at instanceof Element ? at : null;
  const back = document.activeElement;
  const box = document.createElement("div");
  box.className = "menu";
  box.popover = "auto";
  box.setAttribute("role", "menu");
  for (const item of items) {
    if (!item) {
      box.append(document.createElement("hr"));
      continue;
    }
    if (item.label) {
      box.append(Object.assign(document.createElement("div"), { className: "label", textContent: item.label }));
      continue;
    }
    const row = document.createElement("button");
    row.type = "button";
    row.innerHTML = `<span class="sign">${item.icon ? icon(item.icon) : ""}</span><span class="grow clip"></span><kbd></kbd>`;
    row.querySelector(".grow").textContent = item.text;
    row.lastChild.textContent = item.note ?? "";
    row.disabled = Boolean(item.disabled);
    if (typeof item.disabled === "string") {
      row.append(Object.assign(document.createElement("small"), { textContent: item.disabled }));
    }
    row.setAttribute("role", "checked" in item ? "menuitemcheckbox" : "menuitem");
    if ("checked" in item) row.setAttribute("aria-checked", String(item.checked));
    row.addEventListener("click", () => {
      box.hidePopover();
      item.run();
    });
    box.append(row);
  }
  document.body.append(box);
  button?.setAttribute("aria-expanded", "true");
  box.addEventListener("toggle", ({ newState }) => {
    if (newState !== "closed") return;
    button?.setAttribute("aria-expanded", "false");
    const lost = document.activeElement === document.body || box.contains(document.activeElement);
    box.remove();
    if (lost) back?.focus({ preventScroll: true });
  });
  box.addEventListener("keydown", (e) => {
    const rows = [...box.querySelectorAll("button:not(:disabled)")].filter((r) => r.offsetParent);
    const here = rows.indexOf(document.activeElement);
    const letter = e.key.length === 1 && !e.ctrlKey && !e.altKey && e.key.toLowerCase();
    const next = [...rows.slice(here + 1), ...rows].find((r) => letter && r.textContent.trim().toLowerCase().startsWith(letter));
    const to = { ArrowDown: rows[(here + 1) % rows.length], ArrowUp: rows.at(here < 1 ? -1 : here - 1),
      Home: rows[0], End: rows.at(-1) }[e.key] ?? next;
    if (!to) return;
    e.preventDefault();
    to.focus();
  });
  box.showPopover();
  const from = button?.getBoundingClientRect();
  const [x, y] = from ? [from.left, from.bottom + 2] : [at.x, at.y];
  box.style.left = `${Math.max(8, Math.min(x, innerWidth - box.offsetWidth - 8))}px`;
  box.style.top = `${Math.max(8, Math.min(y, innerHeight - box.offsetHeight - 8))}px`;
  box.querySelector("button:not(:disabled)")?.focus({ focusVisible: false });
}

/** Where a ref is, as the model knows it: a failure is at its joint or its part. */
function placeOf(app, ref) {
  if (ref?.kind !== "mode") return ref;
  const place = app.state.result?.places?.[ref.name];
  if (!place) return null;
  return place.body ? { kind: "body", name: place.body } : { kind: place.kind, name: place.name };
}

export function lookAt(app, ref) {
  const place = placeOf(app, ref);
  if (place) app.viewer?.focus(place);
}

/** Show or hide the parts, as the keys H, Shift+H and Alt+H and the menus do. */
export function hide(app, how, name = app.state.selected?.kind === "body" && app.state.selected.name) {
  const all = app.state.design?.bodies.map((b) => b.name) ?? [];
  if (how === "all") return app.show(all, true);
  if (!all.includes(name)) return;
  const also = name === app.state.selected?.name ? app.state.also ?? [] : []; // chosen with Shift
  const names = [name, ...also.filter((other) => other !== name)];
  if (how === "others") {
    app.show(names, true);
    return app.show(all.filter((other) => !names.includes(other)), false);
  }
  app.show(names, app.state.hidden.has(name));
}

/** A failure in one line, to paste into a message. */
export function failureText(report, mode) {
  const row = report.ranking.find((r) => r.mode === mode);
  if (!row) return "";
  const { low, median, high, unlimited } = row.reserve;
  const reserve = unlimited?.median ? "no limit from load" : `${times(median)} (${times(low).replace("×", "")} to ${times(high).replace("×", "")})`;
  return `${row.name}: reserve ${reserve}, fails in ${percent(row.fail_share)} of samples within ${
    duration(report.life_wanted.value)}`;
}

/** The items of a menu that is written as commands, as in MENUS: what is not in the program is left
 *  out, and lines stand only between two things. */
export function menuOf(app, spec) {
  const items = [];
  for (const word of spec.split(" ")) {
    if (word === "-") {
      items.push(null);
      continue;
    }
    const id = word.replace(":", "");
    if (!app.has(id)) continue;
    const { word: short, name, icon: drawing, key } = command(id);
    if (word.endsWith(":")) {
      const inside = app.items(id);
      if (inside.length) items.push({ label: short }, ...inside);
      continue;
    }
    const why = app.why(id);
    items.push({
      text: name, icon: drawing, note: key, disabled: why || false, run: () => app.do(id),
      ...(app.switches(id) ? { checked: app.isOn(id) } : {}),
    });
  }
  return items.filter((item, i) => item || (i && items[i - 1] && items.slice(i).some(Boolean)));
}

const KIND = { body: "body", joint: "joint", gear: "joint", mesh: "joint", mode: "mode" };

export function mountMenus(app) {
  app.on("menu", ({ ref, x, y }) => {
    if (!app.state.design) return;
    openMenu({ x, y }, menuOf(app, MENUS[ref ? KIND[ref.kind] : "model"]));
  });

  /** What a row, a card or the model under the pointer stands for; undefined where there is no menu. */
  function refAt(target) {
    if (target.closest(".view")) return target.closest(".viewcube, .substrip, .bars") ? undefined : app.state.hovered;
    const row = target.closest(".tree-row");
    if (row) return { kind: row.dataset.kind, name: row.dataset.name };
    const mode = target.closest(".mode");
    if (mode) return { kind: "mode", name: mode.dataset.mode };
    const card = target.closest("[data-hover]");
    return card ? { kind: card.dataset.hover, name: card.dataset.name } : undefined;
  }

  // The right button also moves the view; a menu opens only if the pointer stayed where it was.
  let pressed = null;
  addEventListener("pointerdown", (e) => (pressed = e.button === 2 ? [e.clientX, e.clientY] : null), true);
  addEventListener("contextmenu", (e) => {
    if (e.target.closest("input, textarea")) return; // copy and paste
    const byKeys = !pressed;
    const moved = pressed && Math.hypot(e.clientX - pressed[0], e.clientY - pressed[1]) >= 5;
    pressed = null;
    const ref = byKeys && e.target.closest(".view") ? app.state.selected : refAt(e.target);
    if (e.defaultPrevented || ref === undefined) return;
    e.preventDefault();
    if (moved) return;
    const box = e.target.getBoundingClientRect();
    const [x, y] = byKeys ? [box.left + 24, Math.min(box.bottom, innerHeight - 8)] : [e.clientX, e.clientY];
    if (ref) app.select(ref);
    app.menu(ref, x, y);
  });
}
