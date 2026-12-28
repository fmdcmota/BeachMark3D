// Menus: those of the header, and those of a right click on a part, joint, failure or the model.

import { icon } from "./icons.js";
import { joinPath } from "./setup.js";
import { nice, percent, duration, times } from "./text.js";

const $ = (selector) => document.querySelector(selector);
const MOVABLE = ["revolute", "prismatic", "cylindrical"];

/** Open a menu under a button, or at a point {x, y}. Items are {text, icon, note, run, checked,
 *  disabled}, {label}, or null for a line, and may be for a `wide` or a `narrow` page only. */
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
      const className = item.narrow ? "label narrow" : "label";
      box.append(Object.assign(document.createElement("div"), { className, textContent: item.label }));
      continue;
    }
    const row = document.createElement("button");
    row.type = "button";
    row.innerHTML = `${item.icon ? icon(item.icon) : ""}<span class="grow clip"></span><span class="quiet small"></span>`;
    row.querySelector(".grow").textContent = item.text;
    row.lastChild.textContent = item.note ?? "";
    row.disabled = Boolean(item.disabled);
    row.classList.toggle("wide", Boolean(item.wide));
    row.classList.toggle("narrow", Boolean(item.narrow));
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
  const [x, y] = from ? [from.left, from.bottom + 6] : [at.x, at.y];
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
  if (how === "others") {
    app.show([name], true);
    return app.show(all.filter((other) => other !== name), false);
  }
  app.show([name], app.state.hidden.has(name));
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

export function mountMenus(app, { showPanel }) {
  const setupOf = (ref) => {
    showPanel("left");
    app.emit("ask", { path: joinPath([ref.kind === "gear" ? "gear" : ref.kind === "body" ? "part" : "joint", ref.name]) });
  };
  const failures = () => {
    showPanel("right");
    setTimeout(() => $(".right .mode:is(.selected, .related) .line")?.focus());
  };
  const looking = (ref) => ({ text: "Look at it", note: "Z", run: () => lookAt(app, ref) });
  const itsFailures = () => ({ text: "Its failures", disabled: !app.state.result, run: failures });
  const showAll = () => ({ text: "Show all", note: "Alt+H", disabled: !app.state.hidden.size, run: () => hide(app, "all") });

  function sizes(name) {
    showPanel("left");
    const at = CSS.escape(name);
    setTimeout(() => ($(`.tree-pane [data-param][data-body="${at}"]`) ??
      $(`.tree-pane .tree-row[data-kind="body"][data-name="${at}"] .tree-main`))?.focus());
  }

  function partItems(name) {
    const checked = app.state.loadcase.part?.[name]?.type;
    const kinds = Object.entries(app.state.schema?.members ?? {});
    const check = (kind, word) => ({
      text: `Check it as a ${word}`,
      run() {
        app.change([{ path: ["part", name, "type"], value: kind }], `${nice(name)} checked as a ${word}`);
        setupOf({ kind: "body", name });
      },
    });
    return [
      { text: "Sizes and material", run: () => sizes(name) },
      looking({ kind: "body", name }),
      itsFailures(),
      null,
      { text: app.state.hidden.has(name) ? "Show" : "Hide", note: "H", run: () => hide(app, "one", name) },
      { text: "Hide the others", note: "Shift+H", run: () => hide(app, "others", name) },
      showAll(),
      null,
      ...(checked
        ? [{ text: "Stop checking it", run: () => app.change([{ path: ["part", name], value: undefined }], `${nice(name)} no longer checked`) }]
        : kinds.map(([kind, spec]) => check(kind, kind === "link" ? "link or bar" : (spec.label ?? kind).toLowerCase()))),
    ];
  }

  function jointItems(ref) {
    const joint = ref.kind === "joint" && app.state.design.joints.find((j) => j.name === ref.name);
    const driven = app.state.loadcase.drive?.joint === ref.name;
    return [
      { text: ref.kind === "gear" ? "Setup of this gear pair" : "Setup of this joint", run: () => setupOf(ref) },
      looking(ref),
      ...(joint?.quat ? [{ text: "Look along its axis", run: () => app.viewer?.look(axisOf(joint.quat)) }] : []),
      itsFailures(),
      ...(joint && MOVABLE.includes(joint.kind)
        ? [null, { text: "Drive this joint", note: driven ? "driven already" : "", disabled: driven,
          run: () => app.change([{ path: ["drive", "joint"], value: ref.name }], `${nice(ref.name)} driven`) }]
        : []),
    ];
  }

  function failureItems(ref) {
    const report = app.state.result?.report;
    const place = placeOf(app, ref);
    return [
      looking(ref),
      { text: "Setup of this joint", disabled: !place, run: () => setupOf(place) },
      {
        text: "What to change",
        run() {
          showPanel("right");
          const head = $('.right [data-key="changes"] h3');
          head?.focus({ preventScroll: true });
          head?.scrollIntoView({ block: "nearest" });
        },
      },
      null,
      {
        text: "Play its whole life",
        run() {
          app.clock.set({ mode: "life", life: 0, playing: false });
          $(".tm-play")?.click();
        },
      },
      {
        text: "Copy as text",
        run: () => navigator.clipboard.writeText(failureText(report, ref.name)).then(() => app.say("Copied")),
      },
    ];
  }

  function modelItems() {
    const toggles = [...document.querySelectorAll(".strip [data-toggle], .strip [data-section], .strip [data-apart]")];
    return [
      { text: "Fit", note: "F", run: () => app.emit("fit") },
      { text: "First view", note: "Home", run: () => $(".viewcube-home")?.click() },
      showAll(),
      null,
      ...toggles.map((button) => ({
        text: button.querySelector(".word").textContent,
        checked: button.getAttribute("aria-pressed") === "true",
        run: () => button.click(),
      })),
      {
        text: "Grid",
        checked: app.state.view.grid !== false,
        run() {
          app.state.view.grid = app.state.view.grid === false;
          app.emit("view", app.state.view);
        },
      },
    ];
  }

  app.on("menu", ({ ref, x, y }) => {
    if (!app.state.design) return;
    const items = !ref ? modelItems()
      : ref.kind === "body" ? partItems(ref.name)
      : ref.kind === "mode" ? failureItems(ref)
      : jointItems(ref);
    openMenu({ x, y }, items);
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

/** The direction a joint's axis points, from its frame at rest. */
const axisOf = ([x, y, z, w]) => [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)];
