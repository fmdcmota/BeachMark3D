// The frame: which tab of commands is open, which panes stand where, how large they are, and what
// gives way in a small window. As the user left it, kept in this browser.

import { WORKSPACES } from "./commands.js";
import { lasting } from "./lasting.js";
import { esc } from "./text.js";

const KEY = "beachmark-layout";
const STEP = 16;
// [least, most] in pixels; the usual sizes stand in style.css, because they follow the window.
const LIMITS = { left: [240, 620], right: [280, 700], dock: [100, 640] };

/** The panes of each place, in the order of their tabs: [name, words on the tab, the only workspace it is for]. */
const LEFT = [["design", "Design"], ["properties", "Properties"], ["right", "Results"]];
const DOCK = [["motion", "Motion"], ["sweep", "Sweep", "study"], ["messages", "Messages"], ["tests", "Tests"],
  ["dynamics", "Run-up", "results"], ["shift", "Clutches", "setup"], ["everygear", "Every gear", "results"],
  ["notes", "Views"]];

const $ = (selector) => document.querySelector(selector);
const pane = (name) => $(`[data-pane="${name}"]`);
const filled = (name) => pane(name).childElementCount > 0;

function stored() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) ?? {};
  } catch {
    return {}; // no storage, or nothing sensible in it
  }
}

/** Gives the app `app.layout`, `app.go(workspace)` and `app.state.workspace`:
 *  layout.open(name)      bring a pane forward and into sight: design, properties, import, before,
 *                         results, study, contents, motion, sweep, messages, tests
 *  layout.isOpen(name)    whether it can be seen now
 *  layout.toggle(side)    left, right or bottom; layout.shown(side) says whether it is there
 *  layout.usual()         every pane as it was at first
 *  layout.low, .narrow, .tall   what the window has room for
 *  The events "workspace" {from, to} and "layout" follow a change. */
export function mountLayout(app) {
  const page = $("#app");
  const was = stored();
  const sizes = was.sizes ?? {}; // left, right, dock, tree: only what the user set
  const spaces = was.spaces ?? {}; // for each workspace what is hidden, and the tab of the lower pane
  let slim = Boolean(was.slim);
  let leftTab = "design";
  let asked = null; // the page at the right that was asked for, until another workspace is opened

  const layout = { low: false, narrow: false, tall: false };
  app.layout = layout;
  app.state.workspace = "design";
  const space = () => (spaces[app.state.workspace] ??= {});
  const hidden = (side) => Boolean(space().hidden?.includes(side));

  function keep() {
    const { grid, samples } = app.state.view;
    try {
      localStorage.setItem(KEY, JSON.stringify({ sizes, spaces, slim, grid: grid !== false, samples }));
      lasting("layout", KEY);
    } catch {
      // Private windows may refuse storage. The layout then lasts for this page.
    }
  }

  // ---------------------------------------------------------------- what stands where

  /** What the right pane is about: the answer, unless the workspace has something of its own. */
  function rightPage() {
    const { workspace, result, design } = app.state;
    const wanted = [asked, { design: "import", study: "study", report: "contents" }[workspace], design && !result && "before"];
    return wanted.find((name) => name && filled(name)) ?? "results";
  }

  const dockTabs = () => DOCK.filter(([name, , only]) =>
    filled(name) && (!only || only === app.state.workspace) && !(name === "tests" && layout.tall));
  function dockTab() {
    const names = dockTabs().map(([name]) => name);
    const wanted = space().dock ?? (app.state.workspace === "study" ? "sweep" : "motion");
    return names.includes(wanted) ? wanted : names[0];
  }

  const leftTabs = () => LEFT.filter(([name]) =>
    name === "design" || (name === "properties" ? layout.low : layout.narrow));

  const drawn = new Map(); // the HTML of each row of tabs, as it stands
  /** Tabs lie over the head of the pane they open, which leaves them room (see style.css). */
  function drawTabs(bar, tabs, open, place) {
    const html = tabs.length < 2 ? "" : tabs.map(([name, words]) => {
      const { count = "", mark = "" } = (name === "right" ? pane(rightPage()) : pane(name)).dataset;
      const said = (name === "right" && { study: "Study", import: "Import", contents: "Contents", before: "To test" }[rightPage()]) || words;
      return `<button type="button" role="tab" data-tab="${name}" aria-selected="${name === open}"` +
        ` tabindex="${name === open ? 0 : -1}"${mark ? ` class="${esc(mark)}"` : ""}>${said}${
          count ? ` <span class="num">${esc(count)}</span>` : ""}</button>`;
    }).join("");
    bar.hidden = !html;
    if (drawn.get(bar) !== html) {
      const had = bar.contains(document.activeElement);
      bar.innerHTML = html;
      drawn.set(bar, html);
      if (had) bar.querySelector("[aria-selected=true]")?.focus();
    }
    page.style.setProperty(place, html ? `${bar.offsetWidth}px` : "0px");
  }

  function arrange() {
    const { innerWidth: width, innerHeight: height } = window;
    layout.low = height < 820;
    layout.narrow = width > 860 && width < 1100;
    layout.tall = height >= 1200 && width > 1100;
    page.dataset.workspace = app.state.workspace;
    for (const name of ["low", "narrow", "tall"]) page.classList.toggle(name, layout[name]);
    page.classList.toggle("slim", slim || layout.low);
    for (const side of ["left", "right", "bottom"]) page.classList.toggle(`no-${side}`, hidden(side));

    const tests = pane("tests");
    const place = layout.tall ? $(".foot") : $(".dock");
    if (tests.parentElement !== place) place.prepend(tests);

    const tabs = leftTabs();
    if (!tabs.some(([name]) => name === leftTab)) leftTab = "design";
    page.dataset.left = leftTab;
    for (const name of ["design", "properties"]) pane(name).classList.toggle("closed", tabs.length > 1 && (layout.low
      ? name !== leftTab : leftTab === "right"));
    const right = rightPage();
    for (const name of ["import", "before", "results", "study", "contents", "jobs"]) pane(name).classList.toggle("closed", name !== right);
    $(".right").setAttribute("aria-label", pane(right).getAttribute("aria-label"));
    const dock = dockTab();
    for (const [name] of DOCK) pane(name).classList.toggle("closed", name !== dock && pane(name).parentElement !== $(".foot"));
    drawTabs($(".left-tabs"), tabs, leftTab, "--left-tabs");
    drawTabs($(".dock-tabs"), dockTabs(), dock, "--dock-tabs");
    stack();
    for (const el of document.querySelectorAll(".tm-fold")) {
      const words = hidden("bottom") ? "Show the lower pane" : "Fold the lower pane";
      el.setAttribute("aria-expanded", String(!hidden("bottom")));
      el.setAttribute("aria-label", words);
      el.dataset.tip = words;
    }
    for (const side of ["left", "right", "dock"]) {
      if (sizes[side]) page.style.setProperty(`--${side}-size`, `${sizes[side]}px`);
      else page.style.removeProperty(`--${side}-size`);
    }
    if (sizes.tree) page.style.setProperty("--tree", `${(100 * sizes.tree).toFixed(1)}%`);
    else page.style.removeProperty("--tree");
  }

  /** The tabs of the lower pane lie over the head of the pane, until its controls need the room. */
  function stack() {
    const box = $(".dock");
    box.classList.remove("stacked");
    const head = box.querySelector(":scope > .pane:not(.closed) :is(.tm-bar, .pane-head)");
    if (head && !$(".dock-tabs").hidden && head.scrollWidth > head.clientWidth + 1) box.classList.add("stacked");
  }
  new ResizeObserver(stack).observe($(".dock"));

  let waiting = false;
  /** Draw the frame again, once for all that happened together. */
  function later() {
    if (waiting) return;
    waiting = true;
    queueMicrotask(() => {
      waiting = false;
      arrange();
      app.emit("layout");
    });
  }
  const now = () => {
    arrange();
    app.emit("layout");
  };

  // ---------------------------------------------------------------- what can be asked of it

  function set(side, on) {
    const list = new Set(space().hidden);
    list[on ? "delete" : "add"](side);
    space().hidden = [...list];
    keep();
    now();
  }

  Object.assign(layout, {
    shown: (side) => !hidden(side),
    toggle: (side) => set(side, hidden(side)),
    isOpen(name) {
      const el = pane(name);
      return !el.classList.contains("closed") && el.checkVisibility({ visibilityProperty: true });
    },
    open(name) {
      if (["design", "properties"].includes(name)) {
        leftTab = name;
        if (hidden("left")) return set("left", true);
      } else if (DOCK.some(([dock]) => dock === name)) {
        space().dock = name;
        if (hidden("bottom")) return set("bottom", true);
        keep();
      } else {
        asked = name;
        if (layout.narrow) leftTab = "right";
        const side = layout.narrow ? "left" : "right";
        if (hidden(side)) return set(side, true);
      }
      now();
    },
    isSlim: () => slim || layout.low,
    slim(on = !slim) {
      slim = on;
      keep();
      now();
    },
    usual() {
      for (const name of Object.keys(sizes)) delete sizes[name];
      for (const name of Object.keys(spaces)) delete spaces[name];
      slim = false;
      leftTab = "design";
      asked = null;
      app.state.view.grid = true;
      app.emit("view", app.state.view);
      keep();
      now();
    },
  });

  app.go = (to) => {
    const from = app.state.workspace;
    if (from === to || !WORKSPACES.some(([id]) => id === to)) return;
    app.state.workspace = to;
    asked = null;
    arrange();
    app.emit("workspace", { from, to });
    app.emit("layout");
  };

  // ---------------------------------------------------------------- the seams

  const size = { left: () => $(".left").offsetWidth, right: () => $(".right").offsetWidth, dock: () => $(".dock").offsetHeight,
    tree: () => pane("design").offsetHeight / $(".left").offsetHeight };

  function resize(name, to) {
    const [least, most] = LIMITS[name] ?? [0.12, 0.8];
    const near = Math.min(most, Math.max(least, to));
    sizes[name] = name === "tree" ? near : Math.round(near);
    arrange();
  }

  /** A line that is dragged, or moved with the arrow keys. `at` takes the pointer's event. */
  function movable(line, name, keys, at, way) {
    line.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      line.setPointerCapture(e.pointerId);
      const move = (m) => resize(name, at(m));
      line.addEventListener("pointermove", move);
      line.addEventListener("lostpointercapture", () => {
        line.removeEventListener("pointermove", move);
        keep();
      }, { once: true });
    });
    line.addEventListener("keydown", (e) => {
      const by = { [keys[0]]: -1, [keys[1]]: 1 }[e.key];
      if (!by) return;
      e.preventDefault();
      resize(name, size[name]() + by * way * (name === "tree" ? 0.05 : STEP));
      keep();
    });
    line.addEventListener("dblclick", () => {
      delete sizes[name];
      keep();
      now();
    });
  }
  const box = (selector) => $(selector).getBoundingClientRect();
  const across = ["ArrowLeft", "ArrowRight"];
  const upright = ["ArrowUp", "ArrowDown"];
  movable($(".left-edge"), "left", across, (e) => e.clientX, 1);
  // The right and the lower line move against their panes: to the left makes the right pane wider.
  movable($(".right-edge"), "right", across, (e) => page.clientWidth - e.clientX, -1);
  movable($(".dock-edge"), "dock", upright, (e) => box(".dock").bottom - e.clientY, -1);
  movable($(".split"), "tree", upright, (e) => (e.clientY - box(".left").top) / box(".left").height, 1);

  // ---------------------------------------------------------------- tabs

  for (const bar of document.querySelectorAll(".tabs")) {
    const open = (tab) => (tab === "right" ? layout.open(rightPage()) : layout.open(tab));
    bar.addEventListener("click", (e) => {
      const tab = e.target.closest("[role=tab]")?.dataset.tab;
      if (tab) open(tab);
    });
    bar.addEventListener("keydown", (e) => {
      const tabs = [...bar.querySelectorAll("[role=tab]")];
      const to = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      const at = tabs.indexOf(document.activeElement);
      const next = e.key === "Home" ? tabs[0] : e.key === "End" ? tabs.at(-1) : to && tabs[(at + to + tabs.length) % tabs.length];
      if (!next) return;
      e.preventDefault();
      open(next.dataset.tab);
    });
  }
  // The arrow at the right of the player folds the whole lower pane, and so does a second click on an open tab.
  $(".dock").addEventListener("click", (e) => {
    if (!e.target.closest(".tm-fold")) return;
    e.stopPropagation();
    layout.toggle("bottom");
  }, true);
  $(".dock-tabs").addEventListener("dblclick", () => layout.toggle("bottom"));

  // A pane gets its tab when something is drawn in it, and the number on it from data-count.
  const watch = new MutationObserver((changes) => {
    if (changes.some((c) => c.type === "attributes" || c.target.childElementCount <= c.addedNodes.length)) later();
  });
  for (const el of document.querySelectorAll("[data-pane]")) {
    watch.observe(el, { childList: true, attributeFilter: ["data-count", "data-mark"] });
  }

  app.state.view.grid = was.grid !== false;
  app.state.view.samples = was.samples ?? app.state.view.samples;
  app.emit("view", app.state.view);
  app.on("view", keep);
  lasting("layout", KEY); // carries over what only this browser holds
  app.on("ask", () => layout.open("properties"));
  app.on("design", (what) => {
    if (what?.fresh) asked = null;
    later();
  });
  app.on("result", later);
  addEventListener("resize", now);
  arrange();
  return layout;
}
