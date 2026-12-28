// Puts the page together: header, menus, start page, model and panels.

import { watchClashes } from "./clash.js";
import { startControls } from "./controls.js";
import { icon, MARK } from "./icons.js";
import { keyOf, mountKeys, showAbout, showKeys } from "./keys.js";
import { mountLayout } from "./layout.js";
import { mountMenus, openMenu as menu } from "./menus.js";
import { mountStage } from "./stage.js";
import * as recent from "./recent.js";
import { createApp } from "./store.js";
import { chosenTheme, setTheme } from "./theme.js";
import * as results from "./results.js";
import * as setup from "./setup.js";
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

const CHECKS = "https://github.com/fmdcmota/BeachMark3D/blob/main/docs/CHECKS.md";
const DETAIL = [[200, "200 samples"], [400, "400 samples"], [1500, "1,500 samples"]];
const CARET = '<svg class="caret" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5"/></svg>';

function header() {
  const head = $(".head");
  head.innerHTML = `
    <span class="mark">${MARK}</span>
    <span class="name clip"><strong class="clip"></strong><span class="quiet tiny clip"></span></span>
    <button class="btn plain" data-do="open" data-tip="Open files" data-keys="${keyOf("open")}">${icon("open")}Open<span class="open-more" hidden>${CARET}</span></button>
    <button class="btn plain with-design" data-menu="save" aria-haspopup="menu">${icon("save")}Save${CARET}</button>
    <span class="bar with-design wide"></span>
    <button class="btn plain square with-design wide" data-do="undo" aria-label="Undo" data-tip="Undo" data-keys="${keyOf("undo")}">${icon("undo")}</button>
    <button class="btn plain square with-design wide" data-do="redo" aria-label="Redo" data-tip="Redo" data-keys="${keyOf("redo")}">${icon("redo")}</button>
    <span class="grow"></span>
    <button class="btn square" data-menu="view" aria-haspopup="menu" aria-label="View and theme" data-tip="View and theme">${icon("settings")}</button>
    <span class="bar with-design wide"></span>
    <select class="select with-design wide" style="width:124px" aria-label="Samples"
      data-tip="How often the test is worked out, each time with other values for the uncertain inputs. More samples take longer and give steadier shares.">${DETAIL.map(
        ([n, text]) => `<option value="${n}">${text}</option>`).join("")}</select>
    <button class="btn primary with-design" data-do="run" data-tip="Test the mechanism" data-keys="${keyOf("run")}">${icon("play")}<span></span></button>
    <button class="btn square" data-menu="help" aria-haspopup="menu" aria-label="Help" data-tip="Help">?</button>`;
  const detail = $("select", head);
  detail.addEventListener("change", () => setSamples(Number(detail.value)));
  head.addEventListener("click", ({ target, detail: clicks }) => {
    const button = target.closest("button");
    if (button?.dataset.do === "open") {
      if (samples.length || opened.length) menu(button, openItems());
      else picker.click();
    }
    if (button?.dataset.do === "run" && clicks < 2) {
      // The second click of a double click does not stop what the first one started.
      if (app.state.busy === "Testing") app.stop();
      else if (!app.state.busy) app.run();
    }
    if (button?.dataset.do === "undo") app.undo();
    if (button?.dataset.do === "redo") app.redo();
    if (button?.dataset.menu) menu(button, MENUS[button.dataset.menu]());
  });
  // A right click on the arrow lists the steps; one of them goes back that far.
  $("[data-do=undo]", head).addEventListener("contextmenu", (e) => {
    e.preventDefault();
    if (app.state.busy === "Testing" || !app.canUndo()) return;
    menu(e.currentTarget, app.undoNames().map((text, i) => ({ text, run: () => app.undo(i + 1) })));
  });
  const update = () => {
    const { design, main, busy } = app.state;
    const name = $(".name", head);
    name.firstChild.textContent = design?.name ?? "BeachMark3D";
    const differs = app.fileDiffers();
    name.lastChild.textContent = design ? `${main}${differs ? ", setup not in a file" : ""}` : "";
    name.lastChild.hidden = !design;
    for (const el of head.querySelectorAll(".with-design")) el.hidden = !design;
    $(".open-more", head).hidden = !samples.length && !opened.length;
    detail.value = String(app.state.view.samples);
    const run = $("[data-do=run]", head);
    const testing = busy === "Testing";
    // Not `disabled`, which would throw the keyboard out of the button.
    run.setAttribute("aria-disabled", String(Boolean(busy) && !testing));
    const word = !testing ? "Run test" : app.stopping() ? "Stopping" : "Stop";
    if (run.dataset.shows !== word) {
      run.dataset.shows = word;
      run.innerHTML = `${icon(testing ? "stop" : "play")}<span>${word}</span>`;
      if (testing) delete run.dataset.keys;
      else run.dataset.keys = keyOf("run");
    }
    const { schema, asks, loadcase } = app.state;
    const missing = app.state.design && schema
      ? setup.progress(asks, loadcase, schema, undefined, app.state.design).open.length : 0;
    run.dataset.tip = testing ? "Stop the test"
      : missing ? `${missing} value${missing > 1 ? "s" : ""} needed` : "Test the mechanism";
    // The store takes no step back while a test runs.
    for (const [name, what] of [["undo", app.undoName()], ["redo", app.redoName()]]) {
      const step = $(`[data-do=${name}]`, head);
      step.setAttribute("aria-disabled", String(testing || !what));
      const word = name === "undo" ? "Undo" : "Redo";
      step.dataset.tip = testing ? `${word}: not while a test runs` : what ? `${word}: ${what}` : word;
    }
    head.classList.toggle("working", Boolean(busy));
    const share = app.progress?.share;
    const far = share === null || share === undefined ? "" : `${Math.round(100 * share)}% `;
    head.classList.toggle("told", Boolean(far));
    head.style.setProperty("--share", far ? String(share) : "0");
    document.title = design ? `${far}${design.name}${differs ? "*" : ""} - BeachMark3D` : "BeachMark3D";
    page.classList.toggle("empty", !design);
  };
  const events = ["design", "result", "busy", "view", "history", "openable", "loadcase", "saved", "progress"];
  for (const event of events) app.on(event, update);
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
  run: () => layout.toggle(name),
});

function setSamples(n) {
  app.state.view.samples = n;
  app.emit("view", app.state.view);
}

const openItems = () => [
  { icon: "open", text: "Choose files…", note: keyOf("open"), run: () => picker.click() },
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
      <p>Open a mechanism from 3D Builds, say what drives it and what it works against, and test it.</p>
      <div class="drop">
        <button class="btn" data-open>${icon("open")}Choose files</button>
        <p class="quiet">Or drop them anywhere in the window: the <span class="mono">.asm.txt</span> file with
          every <span class="mono">.part.txt</span> it uses, or a zip of them. They stay on this computer.</p>
        <p class="problem" role="alert" hidden></p>
      </div>
      <div class="recent" hidden>
        <div class="recent-head"><h2>Recent</h2><button class="link small" data-clear>Clear</button></div>
        <ul></ul>
      </div>
      <details class="steps"><summary>Getting the files from 3D Builds</summary>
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
  $("[data-clear]", root).addEventListener("click", async () => {
    if (opened.some((entry) => entry.work) && !(await askClear())) return;
    recent.clear();
  });
  const refresh = async () => {
    opened = await recent.list();
    $(".recent", root).hidden = !opened.length;
    $(".recent ul", root).replaceChildren(...opened.map((entry) => {
      const item = document.createElement("li");
      item.innerHTML = `<button type="button"><span class="clip grow"></span><span class="quiet small"></span></button>`;
      const row = item.firstChild;
      row.title = entry.main;
      row.firstChild.textContent = entry.name;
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

startControls();
header();
const layout = mountLayout(app);
mountStage({ strip: $(".strip"), view: $(".view"), status: $(".status") }, app, start());
tree.mount($(".tree-pane"), app);
setup.mount($(".setup-pane"), app);
results.mount($(".right-in"), app);
watchClashes(app);
timeline.mount($(".bottom"), app);
keptBar();
holdStill();
dropping();
mountKeys(app, layout);
mountMenus(app, {
  showPanel(side) {
    if (page.classList.contains(`no-${side}`)) layout.toggle(side);
  },
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (chosenTheme() !== "system") return;
  setTheme("system");
  app.emit("theme");
});

// A link can name a sample, and the command line a design.
const wanted = new URLSearchParams(location.search).get("sample");
if (wanted) app.openSample(wanted);
else app.openGiven();
