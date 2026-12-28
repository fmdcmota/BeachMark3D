// Puts the page together: header, menus, start page, model and panels.

import { startControls } from "./controls.js";
import { icon, MARK } from "./icons.js";
import { mountLayout } from "./layout.js";
import { mountStage } from "./stage.js";
import * as recent from "./recent.js";
import { createApp } from "./store.js";
import { chosenTheme, setTheme } from "./theme.js";
import * as results from "./results.js";
import * as setup from "./setup.js";
import * as timeline from "./timeline.js";
import { esc } from "./text.js";
import * as tree from "./tree.js";

const $ = (selector, root = document) => root.querySelector(selector);
const app = createApp();
const page = $("#app");
const picker = $("#picker");

// What there is to open again, for the menu and the start page.
let samples = [];
let opened = [];
const sampled = app.samples();

const DETAIL = [[200, "200 samples"], [400, "400 samples"], [1500, "1,500 samples"]];
const CARET = '<svg class="caret" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5"/></svg>';

function header() {
  const head = $(".head");
  head.innerHTML = `
    <span class="mark">${MARK}</span>
    <span class="name clip"><strong class="clip"></strong><span class="quiet tiny clip"></span></span>
    <button class="btn plain" data-do="open" data-tip="Open files" data-keys="Ctrl+O">${icon("open")}Open<span class="open-more" hidden>${CARET}</span></button>
    <button class="btn plain with-design" data-menu="save" aria-haspopup="menu">${icon("save")}Save${CARET}</button>
    <span class="bar with-design wide"></span>
    <button class="btn plain square with-design wide" data-do="undo" aria-label="Undo" data-tip="Undo" data-keys="Ctrl+Z">${icon("undo")}</button>
    <button class="btn plain square with-design wide" data-do="redo" aria-label="Redo" data-tip="Redo" data-keys="Ctrl+Y">${icon("redo")}</button>
    <span class="grow"></span>
    <button class="btn square" data-menu="view" aria-haspopup="menu" aria-label="View and theme" data-tip="View and theme">${icon("settings")}</button>
    <span class="bar with-design wide"></span>
    <select class="select with-design wide" style="width:124px" aria-label="Samples"
      data-tip="How often the test is worked out, each time with other values for the uncertain inputs. More samples take longer and give steadier shares.">${DETAIL.map(
        ([n, text]) => `<option value="${n}">${text}</option>`).join("")}</select>
    <button class="btn primary with-design" data-do="run" data-tip="Test the mechanism" data-keys="Ctrl+Enter">${icon("play")}<span></span></button>`;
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
    if (run.dataset.shows !== String(testing)) {
      run.dataset.shows = String(testing);
      run.innerHTML = `${icon(testing ? "stop" : "play")}<span>${testing ? "Stop" : "Run test"}</span>`;
      run.dataset.tip = testing ? "Stop the test" : "Test the mechanism";
      if (testing) delete run.dataset.keys;
      else run.dataset.keys = "Ctrl+Enter";
    }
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
  { icon: "open", text: "Choose files…", note: "Ctrl+O", run: () => picker.click() },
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
      { icon: "settings", text: "Save setup", note: "Ctrl+S", run: () => app.exportToml() },
      { icon: "settings", text: "Save setup as…", note: "Ctrl+Shift+S", run: () => app.exportToml({ ask: true }) },
      { icon: "part", text: "Changed parts…", note: sizes ? ".zip" : "no sizes changed", disabled: !sizes,
        run: () => app.exportChanged() },
      null,
      { icon: "report", text: "Report…", note: !result ? "run a test first" : stale ? "out of date" : ".html",
        disabled: !result || stale, run: () => app.exportHtml() },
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
};

/** Open a menu under `button`. Items are {text, icon, note, run, checked, disabled}, {label}, or null for a line, and may
 *  be for a `wide` or a `narrow` page only. */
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
    if (item.label) {
      const className = item.narrow ? "label narrow" : "label";
      box.append(Object.assign(document.createElement("div"), { className, textContent: item.label }));
      continue;
    }
    const row = document.createElement("button");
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
  const at = button.getBoundingClientRect();
  box.style.left = `${Math.min(at.left, innerWidth - box.offsetWidth - 8)}px`;
  box.style.top = `${at.bottom + 6}px`;
  $("button:not(:disabled)", box)?.focus({ focusVisible: false });
}

// ---------------------------------------------------------------- typed values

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
  cover.dataset.tip = "Nothing can be changed while the film is made";
  document.body.append(cover);
  app.on("filming", (on) => {
    page.inert = on;
    cover.hidden = !on;
  });
  addEventListener("keydown", (e) => {
    if (!app.state.filming) return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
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

// ---------------------------------------------------------------- keys

function keys() {
  let uncommitted = null; // the field that holds typing not yet taken from it
  addEventListener("input", (e) => (uncommitted = e.target), true);
  addEventListener("change", () => (uncommitted = null), true);
  /** Do `act` with the keyboard out of its field, because a panel drawn again leaves the field
   *  that has it alone. */
  const beside = (act) => {
    const field = document.activeElement;
    if (!field?.matches("input, textarea, select")) return act();
    field.blur();
    act();
    setTimeout(() => field.focus()); // after its panel is drawn again, with the new value
  };
  addEventListener("keydown", (e) => {
    if (document.querySelector("dialog[open]")) return; // it has the keyboard
    // A field stores its value when it is left, so it is left before the test reads it.
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") beside(() => app.run());
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      if (app.state.design) beside(() => app.exportToml({ ask: e.shiftKey }));
    }
    // In a field, Ctrl+Z first takes back what is typed there and not yet in use.
    const typing = e.target === uncommitted && e.target.value !== e.target.defaultValue;
    const key = (e.ctrlKey || e.metaKey) && !typing && e.key.toLowerCase();
    if (key === "z" || key === "y") {
      e.preventDefault();
      beside(key === "y" || e.shiftKey ? app.redo : app.undo);
    }
    if ((e.ctrlKey || e.metaKey) && e.key === "o") {
      e.preventDefault();
      picker.click();
    }
    if (e.target.closest("input, select, textarea, .menu, [contenteditable]")) return;
    if (e.key === "Escape") app.select(null);
    if (e.key === "f" && !e.ctrlKey && !e.metaKey && !e.altKey) app.emit("fit");
  });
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
timeline.mount($(".bottom"), app);
keptBar();
holdStill();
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
