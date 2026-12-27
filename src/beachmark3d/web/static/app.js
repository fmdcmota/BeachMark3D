// Puts the page together: header, start screen, viewport and panels.

import { MARK, icon } from "./icons.js";
import { createApp } from "./store.js";
import { mountStage } from "./stage.js";
import { getTheme, setTheme } from "./theme.js";
import * as results from "./results.js";
import * as setup from "./setup.js";
import * as timeline from "./timeline.js";
import * as tree from "./tree.js";

const $ = (selector, root = document) => root.querySelector(selector);
const app = createApp();
const page = $("#app");
const picker = $("#picker");

function header() {
  const head = $(".head");
  head.innerHTML = `
    <div class="brand">${MARK}<span>BeachMark3D</span></div>
    <div class="title clip grow"></div>
    <button class="btn ghost icon only-open" data-do="left" aria-label="Show or hide the setup" aria-pressed="true">${icon("left_panel")}</button>
    <button class="btn ghost icon only-open" data-do="right" aria-label="Show or hide the results" aria-pressed="true">${icon("right_panel")}</button>
    <button class="btn ghost icon" data-do="theme" aria-label="Light or dark"></button>
    <button class="btn only-result" data-do="report">${icon("file")}Report</button>
    <button class="btn" data-do="open">${icon("open")}Open</button>`;
  const dress = () => ($("[data-do=theme]", head).innerHTML = icon(getTheme() === "dark" ? "sun" : "moon"));
  dress();
  head.addEventListener("click", (event) => {
    const button = event.target.closest("[data-do]");
    if (!button) return;
    const act = button.dataset.do;
    if (act === "open") picker.click();
    if (act === "report") app.exportHtml();
    if (act === "left" || act === "right") {
      const hidden = page.classList.toggle(`no-${act}`);
      button.setAttribute("aria-pressed", String(!hidden));
    }
    if (act === "theme") {
      setTheme(getTheme() === "dark" ? "light" : "dark");
      dress();
      app.emit("theme");
    }
  });
  const update = () => {
    const { design, main, result } = app.state;
    $(".title", head).textContent = design ? design.name : "";
    $(".title", head).title = main ?? "";
    for (const el of head.querySelectorAll(".only-open")) el.hidden = !design;
    for (const el of head.querySelectorAll(".only-result")) el.hidden = !result;
    document.title = design ? `${design.name} - BeachMark3D` : "BeachMark3D";
    page.classList.toggle("empty", !design);
  };
  app.on("design", update);
  app.on("result", update);
  update();
}

function start() {
  const root = document.createElement("div");
  root.className = "start";
  root.innerHTML = `<div class="start-in">
    <div style="display:grid;gap:12px">
      <h1>Find out what breaks first</h1>
      <p class="lead">Open a mechanism, watch it move, and see which part or joint is likely to fail
        first, how soon, and what to change.</p>
    </div>
    <div class="drop">
      <div class="row"><button class="btn primary" data-open>${icon("upload")}Choose files</button>
        <span class="muted">or drop them anywhere on this page</span></div>
      <p class="muted small">The <span class="mono">.asm.txt</span> file and every
        <span class="mono">.part.txt</span> file it uses, or a zip of them. Your files stay on this
        computer.</p>
      <details class="small"><summary>How do I get these files from 3D Builds?</summary>
        <ol><li>Open your design in the chat that made it.</li>
          <li>Ask: "Give me the assembly source and the source of every part as text files."</li>
          <li>Save them in one folder and drop them all here.</li></ol>
        <p style="margin-top:8px">STEP and STL files hold shapes only, so they cannot say how the parts
          move. You can add an STL later to replace the drawing of one part.</p></details>
    </div>
    <div style="display:grid;gap:12px"><h2>Or try one of these</h2><div class="samples"></div></div>
  </div>`;
  $("[data-open]", root).addEventListener("click", () => picker.click());
  const list = $(".samples", root);
  app
    .samples()
    .then((samples) => {
      list.innerHTML = "";
      for (const sample of samples) {
        const card = document.createElement("button");
        card.className = "sample";
        card.innerHTML = `<div class="shot"><img alt="" src="samples/${sample.id}-${getTheme()}.webp"></div>
          <div class="text"><h3></h3><p class="muted small"></p></div>`;
        $("h3", card).textContent = sample.title;
        $("p", card).textContent = sample.blurb;
        $("img", card).addEventListener("error", (e) => e.target.replaceWith(shape()));
        card.addEventListener("click", () => app.openSample(sample.id));
        list.append(card);
      }
    })
    .catch((error) => (list.textContent = error.message));
  const shape = () => {
    const span = document.createElement("span");
    span.innerHTML = icon("solid");
    return span;
  };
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

function leftPanel() {
  const root = $(".left");
  root.innerHTML = `<div class="panel-head"><div class="seg" role="tablist" aria-label="Left panel">
      <button role="tab" data-tab="setup">Test setup</button><button role="tab" data-tab="model">Model</button>
    </div></div><div class="tab grow" data-of="setup"></div><div class="tab grow" data-of="model"></div>`;
  for (const pane of root.querySelectorAll(".tab")) {
    Object.assign(pane.style, { minHeight: 0, display: "flex", flexDirection: "column" });
  }
  const show = (tab) => {
    app.state.view.tab = tab;
    for (const b of root.querySelectorAll("[data-tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === tab));
    for (const p of root.querySelectorAll(".tab")) p.style.display = p.dataset.of === tab ? "flex" : "none";
  };
  root.addEventListener("click", (e) => {
    const tab = e.target.closest("[data-tab]")?.dataset.tab;
    if (tab) show(tab);
  });
  app.on("ask", () => {
    page.classList.remove("no-left");
    show("setup");
  });
  setup.mount($("[data-of=setup]", root), app);
  tree.mount($("[data-of=model]", root), app);
  show("setup");
}

function keys() {
  addEventListener("keydown", (e) => {
    if (e.target.closest("input, select, textarea, [contenteditable]")) return;
    if (e.key === "Escape") app.select(null);
    if (e.key === "f" && !e.ctrlKey && !e.metaKey) app.emit("fit");
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") app.run();
  });
}

header();
mountStage($(".view"), app, start());
leftPanel();
results.mount($(".right"), app);
timeline.mount($(".bottom"), app);
dropping();
keys();

// A link can name a sample, and the command line a design.
const wanted = new URLSearchParams(location.search).get("sample");
if (wanted) app.openSample(wanted);
else app.openGiven();
