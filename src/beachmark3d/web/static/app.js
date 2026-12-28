// Puts the page together: header, menus, start page, model and panels.

import { watchClashes } from "./clash.js";
import { provideCommands } from "./actions.js";
import { mountButtons, openItems } from "./buttons.js";
import { mountCommands } from "./commands.js";
import { watchFaults } from "./crash.js";
import { startControls } from "./controls.js";
import { mountDone } from "./done.js";
import { icon } from "./icons.js";
import { mountKeys } from "./keys.js";
import { mountLayout } from "./layout.js";
import { mountMenus } from "./menus.js";
import { watchOffers } from "./offers.js";
import { mountRibbon } from "./ribbon.js";
import { mountSearch } from "./search.js";
import { mountStage } from "./stage.js";
import * as messages from "./messages.js";
import * as recent from "./recent.js";
import { createApp } from "./store.js";
import { chosenTheme, setTheme } from "./theme.js";
import * as results from "./results.js";
import * as before from "./before.js";
import * as properties from "./properties.js";
import { mountStatus } from "./status.js";
import { mountThumbs } from "./thumbs.js";
import { mountPartsList } from "./parts-list.js";
import * as timeline from "./timeline.js";
import { andList } from "./notices.js";
import { esc, nice } from "./text.js";
import * as tree from "./tree.js";

const $ = (selector, root = document) => root.querySelector(selector);
const app = createApp();
const page = $("#app");
const picker = $("#picker");

// What there is to open again, for the menu and the start page.
let samples = [];
let opened = [];
const sampled = app.samples();
app.provide?.("motors", () => openMotors(app));

// ---------------------------------------------------------------- what can be opened again

const recentItems = () => opened.map((entry) => ({
  text: entry.name, note: recent.ago(entry.at), run: () => app.openRecent(entry),
}));
const exampleItems = () => samples.map(({ id, title }) => ({ text: title, run: () => app.openSample(id) }));

async function clearRecent() {
  if (opened.some((entry) => entry.work) && !(await askClear())) return;
  recent.clear();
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
  run: () => layout.toggle(name),
});

function setSamples(n) {
  app.state.view.samples = n;
  app.emit("view", app.state.view);
}

const fromSolidWorks = () => showFromSolidWorks(() => picker.click());

const openItems = () => [
  { icon: "open", text: "Choose files…", note: keyOf("open"), run: () => picker.click() },
  { icon: "part", text: "From SolidWorks…", note: "STEP", run: fromSolidWorks },
  ...(opened.length
    ? [null, { label: "Recent" }, ...opened.map((entry) => ({
        text: entry.name, note: recent.ago(entry.at), run: () => app.openRecent(entry),
      }))]
    : []),
  ...(samples.length
    ? [null, { label: "Examples" }, ...samples.map(({ id, title }) => ({ text: title, run: () => app.openSample(id) }))]
    : []),
];

const MENUS = {
  save: () => {
    const { result, stale, params, busy } = app.state;
    const sizes = Object.keys(params).length > 0;
    return [
      { icon: "settings", text: "Save setup", note: keyOf("save"), run: () => app.exportToml() },
      { icon: "settings", text: "Save setup as…", note: keyOf("saveAs"), run: () => app.exportToml({ ask: true }) },
      ...(app.state.design?.imported ? [{ icon: "part", text: "Design folder…", note: ".zip", run: () => app.exportDesign() }] : []),
      { icon: "part", text: "Changed parts…", note: sizes ? ".zip" : "no sizes changed", disabled: !sizes,
        run: () => app.exportChanged() },
      null,
      { icon: "report", text: "Report…", note: !result ? "run a test first" : stale ? "run the test again" : ".html",
        disabled: !result || stale, run: reportDialog },
      { icon: "picture", text: "Picture…", note: ".png", run: pictureDialog },
      // A test that ends during the film would change what it shows.
      { icon: "play", text: "Film…",
        note: !app.canFilm ? "not in this browser" : busy ? "not while busy" : ".mp4",
        disabled: !app.canFilm || Boolean(busy), run: filmDialog },
    ];
  },
  view: () => [
    ...(app.state.design
      ? [
          { text: "Parts and setup", note: keyOf("left"), ...side("left") },
          { text: "Results", note: keyOf("right"), ...side("right") },
          {
            text: "Grid",
            checked: app.state.view.grid !== false,
            run() {
              app.state.view.grid = app.state.view.grid === false;
              app.emit("view", app.state.view);
            },
          },
          { text: "Usual layout", wide: true, run: () => layout.usual() },
          { label: "Samples", narrow: true },
          ...DETAIL.map(([n, text]) => ({
            text, narrow: true, checked: app.state.view.samples === n, run: () => setSamples(n),
          })),
          null,
        ]
      : []),
    { label: "Theme" },
    { text: "Light", ...theme("light") },
    { text: "Dark", ...theme("dark") },
    { text: "Same as the system", ...theme("system") },
  ],
  help: () => [
    { text: "From SolidWorks", run: fromSolidWorks },
    { text: "Keyboard shortcuts", note: keyOf("help"), run: showKeys },
    { text: "How the checks work", run: () => open(CHECKS, "_blank", "noopener") },
    { text: "About BeachMark3D", run: showAbout },
  ],
};

// ---------------------------------------------------------------- typed values

app.on("add", () => picker.click());

/** Whether to test although files are missing; "Add the file" opens the file box instead. */
app.askMissing = (missing) => new Promise((done) => {
  const parts = [...new Set(missing.flatMap((m) => m.parts))].map(nice);
  const box = document.createElement("dialog");
  box.className = "save-dialog";
  box.setAttribute("aria-label", "Test without the missing parts?");
  box.innerHTML = `<form method="dialog"><h2></h2>
    <div class="actions"><button class="btn plain" value="">Cancel</button>
      <button class="btn plain" value="add">Add the file${missing.length > 1 ? "s" : ""}</button>
      <button class="btn primary" value="test">Test anyway</button></div></form>`;
  $("h2", box).textContent = `Test without ${andList(parts)}?`;
  box.addEventListener("close", () => {
    box.remove();
    if (box.returnValue === "add") picker.click();
    done(box.returnValue === "test");
  });
  document.body.append(box);
  box.showModal();
});

app.askUnsaved = () => new Promise((done) => {
  const box = document.createElement("dialog");
  box.className = "save-dialog";
  box.setAttribute("aria-label", "Save the setup?");
  box.innerHTML = `<form method="dialog"><h2>Save the setup?</h2><p></p>
    <div class="actions"><button class="btn plain" value="cancel">Cancel</button>
      <button class="btn plain" value="discard">Discard</button>
      <button class="btn primary" value="save">Save setup</button></div></form>`;
  $("p", box).textContent = `What was typed for ${app.state.design.name} is not saved.`;
  box.addEventListener("close", () => {
    box.remove();
    done(box.returnValue || "cancel"); // Escape gives no value
  });
  document.body.append(box);
  box.showModal();
});

const askClear = () => new Promise((done) => {
  const box = document.createElement("dialog");
  box.className = "save-dialog";
  box.setAttribute("aria-label", "Clear the list?");
  box.innerHTML = `<form method="dialog"><h2>Clear the list?</h2><p>Setups that are not in a file are lost.</p>
    <div class="actions"><button class="btn plain" value="">Cancel</button>
      <button class="btn primary" value="clear">Clear</button></div></form>`;
  box.addEventListener("close", () => {
    box.remove();
    done(box.returnValue === "clear");
  });
  document.body.append(box);
  box.showModal();
});

// ---------------------------------------------------------------- picture and film

const SHAPES = { screen: null, square: [1200, 1200], wide: [1600, 900], "4K": [3840, 2160] };
const SHAPE_NAMES = { screen: "As on screen", square: "Square", wide: "Wide", "4K": "4K" };
const chosen = { shape: "screen", background: "screen", labels: "on" }; // as last saved

/** The size of the model on screen, in the pixels of the screen. */
function onScreen() {
  const canvas = app.viewer?.canvas;
  const view = $(".view");
  const [width, height] = canvas?.width && canvas.height
    ? [canvas.width, canvas.height]
    : [view.clientWidth * devicePixelRatio, view.clientHeight * devicePixelRatio];
  return [Math.round(width), Math.round(height)];
}

const choice = (name, label, options) => `<fieldset><legend>${label}</legend>
  <div class="seg" role="radiogroup" aria-label="${label}">${Object.entries(options).map(([value, text]) =>
    `<label><input type="radio" name="${name}" value="${value}"${chosen[name] === value ? " checked" : ""}><span>${
      esc(text)}</span></label>`).join("")}</div></fieldset>`;

/** A small dialog with a shape, `more` choices and Save, which calls `done(size)`. */
function dialog(title, shapes, more, done) {
  const box = document.createElement("dialog");
  box.className = "save-dialog";
  box.setAttribute("aria-label", title);
  const names = Object.fromEntries(shapes.map((shape) => [shape, SHAPE_NAMES[shape]]));
  if (!shapes.includes(chosen.shape)) chosen.shape = "screen";
  box.innerHTML = `<form method="dialog"><h2>${title}</h2>${choice("shape", "Shape", names)}
    <p class="quiet small num" data-size></p>${more}
    <div class="actions"><button class="btn plain" value="">Cancel</button><button class="btn primary" value="save">Save</button></div></form>`;
  const size = () => SHAPES[chosen.shape] ?? onScreen();
  const show = () => ($("[data-size]", box).textContent = `${size().join(" × ")} pixels`);
  box.addEventListener("change", ({ target }) => {
    chosen[target.name] = target.type === "checkbox" ? (target.checked ? "on" : "off") : target.value;
    show();
  });
  box.addEventListener("close", () => {
    box.remove();
    if (box.returnValue === "save") done(size());
  });
  document.body.append(box);
  show();
  box.showModal();
}

const labelSwitch = () => `<label class="save-labels"><span>Labels</span><input type="checkbox" class="switch" name="labels"${
  chosen.labels === "on" ? " checked" : ""}></label>`;

const pictureDialog = () =>
  dialog("Save a picture", Object.keys(SHAPES),
    `${choice("background", "Background", { screen: "As on screen", none: "None" })}
     ${labelSwitch()}`,
    ([width, height]) => app.emit("picture", {
      width, height, transparent: chosen.background === "none", labels: chosen.labels === "on",
    }));

const filmDialog = () =>
  dialog("Save a film", ["screen", "square", "wide"],
    `${labelSwitch()}<p class="quiet">8 seconds, once round the mechanism while it moves.</p>`,
    ([width, height]) => app.emit("film", {
      seconds: 8, width, height, turn: true, labels: chosen.labels === "on",
    }));

/** While a film is made the page is covered, so that nothing can be changed. */
function holdStill() {
  const cover = Object.assign(document.createElement("div"), { className: "film-cover", hidden: true });
  cover.innerHTML = `<button type="button" class="btn" data-tip="Nothing can be changed while the film is made"
    data-keys="Escape">Cancel the film</button>`;
  cover.firstChild.addEventListener("click", () => app.cancelFilm());
  document.body.append(cover);
  app.on("filming", (on) => {
    page.inert = on;
    cover.hidden = !on;
  });
  addEventListener("keydown", (e) => {
    if (!app.state.filming) return;
    if (e.key === "Escape") app.cancelFilm();
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
}

/** The model as on screen but painted by reserve, as a JPEG that stays small. */
async function reportPicture() {
  const { mode } = app.viewer.options;
  app.viewer.setOptions({ mode: "risk" });
  const image = new Image();
  try {
    image.src = app.viewer.picture({ width: 1600, height: 900, labels: true });
  } finally {
    app.viewer.setOptions({ mode });
  }
  await image.decode();
  const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height });
  canvas.getContext("2d").drawImage(image, 0, 0);
  return canvas.toDataURL("image/jpeg", 0.85);
}

function reportDialog() {
  const { design, result, tests, against, remark } = app.state;
  const older = tests.length > 1 ? tests.find((t) => t.n === against && t.result !== result) : null;
  const box = document.createElement("dialog");
  box.className = "save-dialog";
  box.setAttribute("aria-label", "Save a report");
  const toggle = (name, text, on) =>
    `<label class="save-labels"><span>${text}</span><input type="checkbox" class="switch" name="${name}"${on ? " checked" : ""}></label>`;
  box.innerHTML = `<form method="dialog"><h2>Save a report</h2>
    <label>Title<input class="input" name="title"></label>
    <label>Notes<textarea class="input" name="notes" rows="3"></textarea></label>
    ${toggle("picture", "Picture of the mechanism", true)}
    ${older ? toggle("against", `Compared with test ${older.n}`, false) : ""}
    <div class="actions"><button class="btn plain" value="" formnovalidate>Cancel</button><button class="btn primary" value="save">Save</button></div></form>`;
  const form = $("form", box).elements;
  form.title.value = design.name;
  form.notes.value = remark;
  box.addEventListener("close", async () => {
    box.remove();
    if (box.returnValue !== "save") return;
    app.exportHtml({
      title: form.title.value.trim(),
      notes: form.notes.value,
      picture: form.picture.checked ? await reportPicture().catch(() => null) : null,
      against: form.against?.checked ? older.n : null,
    });
  });
  document.body.append(box);
  box.showModal();
}

// ---------------------------------------------------------------- nothing open yet

function start() {
  const root = document.createElement("div");
  root.className = "start";
  root.innerHTML = `<div class="start-in">
    <section>
      <h1>See what breaks first</h1>
      <p>Open a mechanism from 3D Builds or SolidWorks, say what drives it and what it works against, and test it.</p>
      <div class="drop">
        <button class="btn" data-open>${icon("open")}Choose files</button>
        <p class="quiet">Or drop them anywhere in the window: the <span class="mono">.asm.txt</span> file with
          every <span class="mono">.part.txt</span> it uses, a zip of them, or a STEP file of an assembly
          (<span class="mono">.step</span>, <span class="mono">.stp</span>). They stay on this computer.</p>
        <p class="problem" role="alert" hidden></p>
      </div>
      <div class="recent" hidden>
        <div class="recent-head"><h2>Recent</h2><button class="link small" data-clear>Clear</button></div>
        <ul></ul>
      </div>
      <button type="button" class="link" data-solidworks>From SolidWorks: what to save, and what comes across</button>
      <details class="steps"><summary>Getting the files from 3D Builds</summary>
        <ol><li>Open your design in the chat that made it.</li>
          <li>Ask: "Give me the assembly source and the source of every part as text files."</li>
          <li>Save them in one folder.</li></ol>
        <p style="margin-top:8px">An STL holds one shape only. It can be added later to replace the drawing
          of one part.</p></details>
    </section>
    <section>
      <h2>Examples</h2>
      <div class="samples"></div>
    </section>
  </div>`;
  $("[data-open]", root).addEventListener("click", () => picker.click());
  $("[data-solidworks]", root).addEventListener("click", fromSolidWorks);
  $("[data-clear]", root).addEventListener("click", async () => {
    if (opened.some((entry) => entry.work) && !(await askClear())) return;
    recent.clear();
  });
  const refresh = async () => {
    opened = await recent.list();
    app.recent = opened;
    $(".recent", root).hidden = !opened.length;
    $(".recent ul", root).replaceChildren(...opened.map((entry) => {
      const item = document.createElement("li");
      item.innerHTML = `<button type="button"><img alt="" width="64" height="40"><span class="clip grow"></span><span class="quiet small"></span></button>`;
      const row = item.firstChild;
      row.title = entry.main;
      // A design not left yet, or kept before there were pictures, has an empty frame.
      if (entry.thumb?.startsWith("data:image/jpeg;")) row.firstChild.src = entry.thumb;
      else row.firstChild.removeAttribute("src");
      row.children[1].textContent = entry.name;
      row.lastChild.textContent = recent.ago(entry.at);
      row.addEventListener("click", () => app.openRecent(entry));
      return item;
    }));
    app.emit("openable");
  };
  recent.onChange(refresh);
  app.on("design", refresh); // the times move on
  refresh();
  const problem = $(".problem", root);
  app.on("error", (error) => {
    problem.hidden = Boolean(app.state.design);
    problem.textContent = error?.message ?? "";
  });
  app.on("busy", (text) => text && (problem.hidden = true));
  const list = $(".samples", root);
  sampled
    .then((found) => {
      samples = found;
      app.emit("openable");
      for (const { id, title, blurb } of found) {
        const row = document.createElement("button");
        row.className = "sample";
        row.innerHTML = `<img alt="" src="samples/${id}.webp" width="336" height="210">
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
    if (app.state.filming) return;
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

// ---------------------------------------------------------------- the frame

/** Work from before, at the top of the results. */
function keptBar() {
  const bar = $(".kept");
  const update = () => {
    const { kept } = app.state;
    bar.hidden = !kept;
    if (!kept) return;
    $("span", bar).textContent = kept.restored
      ? `Opened as you left it, ${recent.when(kept.at)}.`
      : `You changed this setup ${recent.when(kept.at)}.`;
    $("button", bar).textContent = kept.restored ? "Start from the files again" : "Continue from there";
  };
  $("button", bar).addEventListener("click", () => app.useKept());
  app.on("kept", update);
  app.on("design", update);
}

// A setup that is not saved is not thrown away without asking: a browser asks before it
// leaves the page, and the program's own window asks the page before it closes.
globalThis.beachmarkUnsaved = () => app.unsaved();
addEventListener("beforeunload", (e) => app.unsaved() && e.preventDefault());
addEventListener("pagehide", () => app.keepWork());

mountCommands(app, openItems);
watchFaults(app);
startControls(app);
mountLayout(app);
provideCommands(app, {
  pick: () => picker.click(), recentItems, exampleItems, clearRecent,
  report: reportDialog, picture: pictureDialog, film: filmDialog,
});
mountButtons(app);
mountRibbon(app);
mountSearch(app);
mountStage({ strip: $(".strip"), view: $(".view") }, app, start());
mountStatus($(".status"), app);
tree.mount($(".tree-pane"), app);
properties.mount($(".setup-pane"), app);
before.mount($(".before-pane"), app);
results.mount($(".right-in"), app);
createImport(app, $(".import-pane"));
app.provide("solidworks", fromSolidWorks);
app.provide("export", { run: () => app.exportDesign(), can: () => Boolean(app.state.design?.imported) || "Only for a design from SolidWorks" });
app.provide("readjoints", { run: () => app.showJoints(), can: () => Boolean(app.state.design?.imported) || "Only for a design from SolidWorks" });
watchClashes(app);
timeline.mount($(".bottom"), app);
study.mount($(".study-pane"), app, { chart: $(".sweep-pane") });
keptBar();
holdStill();
dropping();
mountKeys(app);
watchOffers(app);
mountThumbs(app);
mountPartsList(app);
mountDone(app);
mountMenus(app);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (chosenTheme() !== "system") return;
  setTheme("system");
  app.emit("theme");
});

// A link can name a sample, and the command line a design.
globalThis.beachmarkOpenGiven = () => app.openGiven(); // a second start, see desktop/one.py
const wanted = new URLSearchParams(location.search).get("sample");
if (wanted) app.openSample(wanted);
else app.openGiven();
