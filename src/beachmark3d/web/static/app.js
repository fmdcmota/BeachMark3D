// Puts the page together: header, menus, start page, model and panels.

import { MARK } from "./icons.js";
import { mountStage } from "./stage.js";
import { createApp } from "./store.js";
import { chosenTheme, setTheme } from "./theme.js";
import * as results from "./results.js";
import * as setup from "./setup.js";
import * as timeline from "./timeline.js";
import * as tree from "./tree.js";

const $ = (selector, root = document) => root.querySelector(selector);
const app = createApp();
const page = $("#app");
const picker = $("#picker");

const DETAIL = [[200, "200 samples, quick"], [400, "400 samples"], [1500, "1500 samples, slow"]];

function header() {
  const head = $(".head");
  head.innerHTML = `
    <span class="mark" title="BeachMark3D">${MARK}</span>
    <span class="title clip"></span>
    <button class="btn plain" data-do="open">Open</button>
    <button class="btn plain with-design" data-menu="save">Save</button>
    <button class="btn plain" data-menu="view">View</button>
    <span class="grow"></span>
    <select class="select with-design" aria-label="How many samples to test" style="width:auto">${DETAIL.map(
      ([n, text]) => `<option value="${n}">${text}</option>`).join("")}</select>
    <button class="btn primary with-design" data-do="run" title="Ctrl+Enter">Run test</button>`;
  const samples = $("select", head);
  samples.addEventListener("change", () => {
    app.state.view.samples = Number(samples.value);
    app.emit("view", app.state.view);
  });
  head.addEventListener("click", ({ target }) => {
    const button = target.closest("button");
    if (button?.dataset.do === "open") picker.click();
    if (button?.dataset.do === "run") app.run();
    if (button?.dataset.menu) menu(button, MENUS[button.dataset.menu]());
  });
  const update = () => {
    const { design, main, busy } = app.state;
    $(".title", head).textContent = design?.name ?? "BeachMark3D";
    $(".title", head).title = main ?? "";
    for (const el of head.querySelectorAll(".with-design")) el.hidden = !design;
    samples.value = String(app.state.view.samples);
    const run = $("[data-do=run]", head);
    run.disabled = Boolean(busy);
    run.textContent = busy === "Testing" ? "Testing" : "Run test";
    document.title = design ? `${design.name} - BeachMark3D` : "BeachMark3D";
    page.classList.toggle("empty", !design);
  };
  for (const event of ["design", "result", "busy", "view"]) app.on(event, update);
  update();
}

// ---------------------------------------------------------------- menus

const theme = (name) => ({
  checked: chosenTheme() === name,
  run() {
    setTheme(name);
    app.emit("theme");
  },
});

const side = (name) => ({
  wide: true,
  checked: !page.classList.contains(`no-${name}`),
  run: () => page.classList.toggle(`no-${name}`),
});

const MENUS = {
  save: () => [
    { text: "Report (.html)", disabled: !app.state.result, run: () => app.exportHtml() },
    { text: "Setup (.toml)", run: () => app.exportToml() },
    { text: "Picture of the model (.png)", run: () => app.emit("picture") },
  ],
  view: () => [
    ...(app.state.design
      ? [
          { text: "Parts and setup", ...side("left") },
          { text: "Results", ...side("right") },
          {
            text: "Grid",
            checked: app.state.view.grid !== false,
            run() {
              app.state.view.grid = app.state.view.grid === false;
              app.emit("view", app.state.view);
            },
          },
          null,
        ]
      : []),
    { text: "Light", ...theme("light") },
    { text: "Dark", ...theme("dark") },
    { text: "Same as the system", ...theme("system") },
  ],
};

/** Open a menu under `button`. Items are {text, run, checked, disabled, wide}, or null for a line. */
function menu(button, items) {
  const box = document.createElement("div");
  box.className = "menu";
  box.popover = "auto";
  box.setAttribute("role", "menu");
  for (const item of items) {
    if (!item) {
      box.append(document.createElement("hr"));
      continue;
    }
    const row = document.createElement("button");
    row.textContent = item.text;
    row.disabled = Boolean(item.disabled);
    row.classList.toggle("wide", Boolean(item.wide));
    row.setAttribute("role", "checked" in item ? "menuitemcheckbox" : "menuitem");
    if ("checked" in item) row.setAttribute("aria-checked", String(item.checked));
    row.addEventListener("click", () => {
      box.hidePopover();
      item.run();
    });
    box.append(row);
  }
  document.body.append(box);
  const at = button.getBoundingClientRect();
  box.style.left = `${at.left}px`;
  box.style.top = `${at.bottom + 2}px`;
  button.setAttribute("aria-expanded", "true");
  box.addEventListener("toggle", ({ newState }) => {
    if (newState !== "closed") return;
    button.setAttribute("aria-expanded", "false");
    box.remove();
  });
  box.addEventListener("keydown", (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const rows = [...box.querySelectorAll("button:not(:disabled)")];
    rows[(rows.indexOf(document.activeElement) + step + rows.length) % rows.length].focus();
  });
  box.showPopover();
  $("button:not(:disabled)", box)?.focus({ focusVisible: false });
}

// ---------------------------------------------------------------- nothing open yet

function start() {
  const root = document.createElement("div");
  root.className = "start";
  root.innerHTML = `<div class="start-in">
    <section>
      <h1>Open a mechanism</h1>
      <button class="btn" data-open>Choose files</button>
      <p>Or drop them anywhere in this window: the <span class="mono">.asm.txt</span> file with every
        <span class="mono">.part.txt</span> it uses, or a zip of them.</p>
      <p class="problem" role="alert" hidden></p>
      <p class="quiet">Files stay on this computer.</p>
      <details><summary>Getting the files from 3D Builds</summary>
        <ol><li>Open your design in the chat that made it.</li>
          <li>Ask: "Give me the assembly source and the source of every part as text files."</li>
          <li>Save them in one folder.</li></ol>
        <p style="margin-top:8px">STEP and STL files hold shapes only, so they cannot say how the parts
          move. An STL can be added later to replace the drawing of one part.</p></details>
    </section>
    <section>
      <h2>Examples</h2>
      <div class="samples"></div>
    </section>
  </div>`;
  $("[data-open]", root).addEventListener("click", () => picker.click());
  const problem = $(".problem", root);
  app.on("error", (error) => {
    problem.hidden = Boolean(app.state.design);
    problem.textContent = error?.message ?? "";
  });
  app.on("busy", (text) => text && (problem.hidden = true));
  const list = $(".samples", root);
  app
    .samples()
    .then((samples) => {
      for (const { id, title, blurb } of samples) {
        const row = document.createElement("button");
        row.className = "sample";
        row.innerHTML = `<img alt="" src="samples/${id}.webp" width="112" height="70">
          <span><strong></strong><br><span class="quiet"></span></span>`;
        $("strong", row).textContent = title;
        $(".quiet", row).textContent = blurb;
        row.addEventListener("click", () => app.openSample(id));
        list.append(row);
      }
    })
    .catch((error) => (list.textContent = error.message));
  return root;
}

function dropping() {
  let depth = 0;
  const over = (on) => document.body.classList.toggle("dragging", on);
  addEventListener("dragenter", (e) => {
    e.preventDefault();
    if (e.dataTransfer.types.includes("Files")) over((depth += 1) > 0);
  });
  addEventListener("dragleave", () => over((depth = Math.max(0, depth - 1)) > 0));
  addEventListener("dragover", (e) => e.preventDefault());
  addEventListener("drop", async (e) => {
    e.preventDefault();
    depth = 0;
    over(false);
    const items = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
    const files = items.length ? (await Promise.all(items.map(walk))).flat() : [...e.dataTransfer.files];
    if (files.length) app.openFiles(files);
  });
  picker.addEventListener("change", () => {
    if (picker.files.length) app.openFiles([...picker.files]);
    picker.value = "";
  });
}

/** Every file of a dropped folder. */
async function walk(entry) {
  if (entry.isFile) return [await new Promise((yes, no) => entry.file(yes, no))];
  const reader = entry.createReader();
  const found = [];
  for (;;) {
    const some = await new Promise((yes, no) => reader.readEntries(yes, no));
    if (!some.length) break;
    found.push(...some);
  }
  return (await Promise.all(found.map(walk))).flat();
}

// ---------------------------------------------------------------- panels and keys

/** The line between the parts and the setup can be moved, with the pointer or the arrow keys. */
function splitter() {
  const bar = $(".split");
  const left = $(".left");
  const set = (share) => {
    const now = Math.min(0.8, Math.max(0.12, share));
    left.style.setProperty("--tree", `${(100 * now).toFixed(1)}%`);
    bar.setAttribute("aria-valuenow", String(Math.round(100 * now)));
  };
  const share = () => $(".tree-pane").offsetHeight / left.offsetHeight;
  bar.addEventListener("pointerdown", (e) => {
    bar.setPointerCapture(e.pointerId);
    const box = left.getBoundingClientRect();
    const move = (m) => set((m.clientY - box.top) / box.height);
    bar.addEventListener("pointermove", move);
    bar.addEventListener("lostpointercapture", () => bar.removeEventListener("pointermove", move), { once: true });
  });
  bar.addEventListener("keydown", (e) => {
    const step = { ArrowUp: -0.05, ArrowDown: 0.05 }[e.key];
    if (!step) return;
    e.preventDefault();
    set(share() + step);
  });
  app.on("ask", () => page.classList.remove("no-left"));
}

function keys() {
  addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") app.run();
    if (e.target.closest("input, select, textarea, .menu, [contenteditable]")) return;
    if (e.key === "Escape") app.select(null);
    if (e.key === "f" && !e.ctrlKey && !e.metaKey) app.emit("fit");
  });
}

header();
mountStage({ strip: $(".strip"), view: $(".view"), status: $(".status") }, app, start());
tree.mount($(".tree-pane"), app);
setup.mount($(".setup-pane"), app);
results.mount($(".right"), app);
timeline.mount($(".bottom"), app);
splitter();
dropping();
keys();
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (chosenTheme() !== "system") return;
  setTheme("system");
  app.emit("theme");
});

// A link can name a sample, and the command line a design.
const wanted = new URLSearchParams(location.search).get("sample");
if (wanted) app.openSample(wanted);
else app.openGiven();
