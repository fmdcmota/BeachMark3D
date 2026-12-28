// The project: the design, its setup, its last tests, views and notes in one file, `name.beach`.
// It is opened and saved like any document: the title marks what is not saved, leaving asks first,
// and a copy of unsaved work is kept in case the program stops.

import { post } from "./api.js";
import { fileName } from "./file-names.js";
import * as recent from "./recent.js";

const MOST_TESTS = 10;
const IS_PROJECT = /\.beach$/i;

async function call(action, payload) {
  const answer = await post(action, payload);
  if (!answer.ok) throw new Error(answer.error ?? "Something went wrong.");
  return answer;
}

export function toBase64(bytes) {
  let text = "";
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(text);
}
export const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

// Objects of the state are replaced and never changed, so each is turned to text once.
const texts = new WeakMap();
function textOf(value) {
  if (!value || typeof value !== "object") return JSON.stringify(value);
  let text = texts.get(value);
  if (text === undefined) texts.set(value, (text = JSON.stringify(value)));
  return text;
}

/** What of the state would be lost with the window: two states that say the same give the same text. */
export function signature(state) {
  const { files, main, meshes, loadcase, params, names, remark, views = [], pins = [], tests } = state;
  return [textOf(files), main, textOf(Object.values(meshes ?? {}).map((m) => m.key)), textOf(loadcase), textOf(params),
    textOf(names), remark, JSON.stringify(views), JSON.stringify(pins), JSON.stringify(tests.map((t) => [t.n, t.name ?? "", t.at]))]
    .join("\n");
}

// ---------------------------------------------------------------- the screen

/** The workspace and the way the model is looked at. */
export function screenNow(app) {
  const { viewer, state } = app;
  const screen = { workspace: state.workspace, hidden: [...state.hidden] };
  if (!viewer) return screen;
  const { camera, controls, cut } = viewer;
  const { mode, forces, joints, paths, explode, section } = viewer.options;
  return { ...screen, position: camera.position.toArray(), target: controls.target.toArray(),
    options: { mode, forces, joints, paths, explode, section }, cut: cut && { ...cut } };
}

const triple = (v) => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);

export function showScreen(app, screen) {
  if (!screen) return;
  const { viewer, state } = app;
  if (screen.workspace && app.go) app.go(screen.workspace);
  const names = new Set(state.design?.bodies.map((b) => b.name));
  const hidden = new Set((Array.isArray(screen.hidden) ? screen.hidden : []).filter((n) => names.has(n)));
  app.show([...names].filter((n) => !hidden.has(n)), true);
  app.show([...hidden], false);
  if (!viewer) return;
  if (triple(screen.position) && triple(screen.target)) {
    viewer.tween = viewer.framed = null;
    viewer.camera.position.fromArray(screen.position);
    viewer.controls.target.fromArray(screen.target);
    viewer.controls.update();
  }
  if (screen.options) {
    viewer.cut = screen.cut ?? null;
    viewer.setOptions({ ...screen.options });
    app.emit("restored-view");
  }
  viewer.invalidate();
}

// ---------------------------------------------------------------- what goes into the file

const sameFiles = (a, b) => a === b || textOf(a) === textOf(b);

export function gather(app, name, version) {
  const { files, main, meshes, loadcase, params, typed, names, remark, views = [], pins = [], tests, result, sample, view } = app.state;
  return {
    project: {
      name, version, main, sample, loadcase, params, typed: [...typed], samples: view.samples, names, remark, views, pins,
      screen: screenNow(app),
      current: tests.find((t) => t.result === result)?.n ?? null,
      meshes: Object.fromEntries(Object.entries(meshes).map(([part, m]) =>
        [part, { key: m.key, data: toBase64(new Uint8Array(m.positions.buffer, m.positions.byteOffset, m.positions.byteLength)) }])),
      tests: tests.slice(-MOST_TESTS).map((t) => ({
        n: t.n, at: t.at, name: t.name ?? "", version: t.version ?? version, result: t.result, loadcase: t.loadcase,
        params: t.params, typed: [...t.typed], samples: t.samples, changed: t.changed,
        // A test made with other files can be read, and counts as out of date.
        otherFiles: t.otherFiles ?? !sameFiles(t.files, files),
      })),
    },
    files,
  };
}

const meshesOf = (held) => Object.fromEntries(Object.entries(held ?? {}).map(([part, { data, key }]) => {
  const positions = new Float32Array(fromBase64(data).buffer);
  return [part, { positions, index: Uint32Array.from({ length: positions.length / 3 }, (_, i) => i), key }];
}));

// ---------------------------------------------------------------- dialogs

function ask(title, words, buttons) {
  return new Promise((done) => {
    const box = document.createElement("dialog");
    box.className = "save-dialog";
    box.setAttribute("aria-label", title);
    box.innerHTML = `<form method="dialog"><h2></h2><p></p><div class="actions">${buttons.map(([value, text], i) =>
      `<button class="btn ${i === buttons.length - 1 ? "primary" : "plain"}" value="${value}">${text}</button>`).join("")}</div></form>`;
    box.querySelector("h2").textContent = title;
    box.querySelector("p").textContent = words;
    box.addEventListener("close", () => {
      box.remove();
      done(box.returnValue || "cancel"); // Escape gives no value
    });
    document.body.append(box);
    box.showModal();
  });
}

const TYPES = [{ description: "BeachMark3D project", accept: { "application/zip": [".beach"] } }];

/** Write the bytes to `handle`, or ask where. Gives {name, handle}, or null if the box was closed. */
async function write(name, bytes, handle) {
  if (globalThis.showSaveFilePicker) {
    try {
      const file = handle ?? (await globalThis.showSaveFilePicker({ suggestedName: name, types: TYPES }));
      const out = await file.createWritable();
      await out.write(bytes);
      await out.close();
      return { name: file.name ?? name, handle: file };
    } catch (error) {
      if (error.name === "AbortError") return null;
      if (error.name !== "SecurityError" && error.name !== "NotAllowedError") throw error;
    }
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  return { name, handle: null, linked: true }; // whether it was written cannot be seen from here
}

// ---------------------------------------------------------------- the project that is open

export function mountProject(app) {
  let file = null; // {name, handle, design: what tells its design from another}
  let saved = ""; // the signature as opened or last saved
  let kept = ""; // the signature of the copy in the data folder
  let forgotten = 0; // so that a copy written while the work was being saved is taken away again
  const own = Array.from({ length: 12 }, () => Math.floor(36 * Math.random()).toString(36)).join(""); // this window
  let opening = false;
  let designs = 0; // the designs that have taken the place of another
  let restoring = false;
  let part = false; // what is being opened only adds to the design on screen
  let agreed = ""; // the signature of work that the person said may be discarded
  let version = "";
  call("about", {}).then((a) => (version = a.version), () => {});

  const designKey = () => JSON.stringify([app.state.design?.name, app.state.main]);
  const dirty = () => Boolean(file && app.state.design) && signature(app.state) !== saved;
  const changed = () => app.emit("changes");

  app.project = { dirty, get name() { return file?.name ?? null; } };

  function fail(error) {
    app.state.error = error.message;
    app.state.errorIn = "file";
    app.state.problems = [];
    app.emit("error", error);
  }

  async function save(as = false) {
    if (!app.state.design) return false;
    try {
      const base = file?.name ?? fileName(app.state.design.name);
      const content = gather(app, base, version);
      const written = signature(app.state);
      const turn = designs;
      const { data } = await call("project_save", content);
      const made = await write(`${base}.beach`, fromBase64(data), as ? null : file?.handle);
      if (!made) return false;
      if (made.linked && (await ask("Was the file saved?",
        `${made.name} was handed on to be saved. BeachMark3D cannot see whether it was written.`,
        [["cancel", "No, or not sure"], ["yes", "Yes, it is saved"]])) !== "yes") return false;
      // Another design may have been opened while the file was written: it is not this file's.
      if (turn === designs) {
        file = { name: made.name.replace(IS_PROJECT, ""), handle: made.handle };
        saved = written;
        forget();
      }
      changed();
      app.say(`Saved ${made.name}`);
      return true;
    } catch (error) {
      fail(error);
      return false;
    }
  }

  /** What a project holds, ready to be put on screen. Throws before anything has changed. */
  function read(p, files) {
    const held = p.tests ?? [];
    if (!Array.isArray(held) || held.some((t) => !t || typeof t.result !== "object" || !t.result || !Array.isArray(t.typed ?? []))) {
      throw new Error("The project is damaged: its stored tests cannot be read.");
    }
    if (!Array.isArray(p.typed ?? [])) throw new Error("The project is damaged: its setup cannot be read.");
    const meshes = meshesOf(p.meshes);
    return {
      p, files, meshes,
      tests: held.map((t) => ({ ...t, typed: new Set(t.typed ?? []), files, meshes, main: p.main })),
    };
  }

  async function show({ p, files, meshes, tests }) {
    const done = await app.openDesign(files, { main: p.main, meshes, params: p.params ?? {}, loadcase: p.loadcase ?? {} });
    if (!done) return false;
    await app.adopt({
      tests, current: p.current, params: p.params ?? {}, typed: p.typed ?? [], names: p.names ?? {},
      remark: String(p.remark ?? ""), sample: p.sample ?? null, samples: p.samples,
    });
    app.state.views = Array.isArray(p.views) ? p.views : [];
    app.state.pins = Array.isArray(p.pins) ? p.pins : [];
    app.emit("pins");
    showScreen(app, p.screen);
    return true;
  }

  /** What is on screen now, to be put back if something else fails to open. */
  function before() {
    const { files, main, meshes, params, loadcase, typed, names, remark, sample, views, pins, tests, result, view } = app.state;
    if (!app.state.design) return null;
    return {
      p: { main, params, loadcase, typed: [...typed], names, remark, sample, views, pins, samples: view.samples,
        screen: screenNow(app), current: tests.find((t) => t.result === result)?.n },
      files, meshes, tests,
    };
  }

  /** The project whose bytes these are. `handle` is what Save writes back to, if there is one.
   *  If it cannot be opened, what was there before stays, with its own file. */
  async function load(data, name, handle = null) {
    opening = true;
    const was = before();
    const had = file;
    try {
      const answer = await call("project_open", { data });
      const next = read(answer.project, answer.files);
      if (!(await show(next))) return false;
      file = { name: name.replace(IS_PROJECT, ""), handle };
      saved = signature(app.state);
      recent.remember(app.state.design.name, app.state.main, next.files, { names: app.state.names, remark: app.state.remark });
      changed();
      const other = [...new Set(next.tests.map((t) => t.version).filter((v) => v && v !== version))];
      if (other.length) app.say(`Stored tests were worked out with version ${other.join(" and ")}. Run again to use ${version}`);
      else app.say(`Opened ${name}`);
      return true;
    } catch (error) {
      if (was && app.state.files !== was.files) {
        restoring = true;
        await show(was).catch(() => {});
        restoring = false;
        file = had;
        kept = "";
        changed();
      }
      fail(error);
      return false;
    } finally {
      opening = false;
    }
  }

  const openFile = async (blob, handle = null) => load(toBase64(new Uint8Array(await blob.arrayBuffer())), blob.name, handle);

  /** Before the project that is open is left. Whether to go on. Nothing is thrown away here:
   *  that happens when something else has in fact taken its place. */
  async function leave() {
    if (!dirty() || agreed === signature(app.state)) return true;
    const choice = await ask("Save the project?", `${file.name} has changes that are not saved.`,
      [["cancel", "Cancel"], ["discard", "Discard"], ["save", "Save project"]]);
    if (choice === "cancel" || (choice === "save" && !(await save()))) return false;
    if (choice === "discard") agreed = signature(app.state);
    return true;
  }

  async function choose() {
    if (globalThis.showOpenFilePicker) {
      try {
        const [handle] = await globalThis.showOpenFilePicker({ types: TYPES });
        return openFile(await handle.getFile(), handle);
      } catch (error) {
        if (error.name === "AbortError") return false;
        if (error.name !== "SecurityError" && error.name !== "NotAllowedError") return fail(error);
      }
    }
    const input = Object.assign(document.createElement("input"), { type: "file", accept: ".beach" });
    input.addEventListener("change", () => input.files[0] && openFile(input.files[0]));
    input.click();
  }

  async function fresh() {
    if (!(await leave())) return;
    await app.keepWork();
    forget();
    location.assign(`${location.pathname}?new=1`);
  }

  // A .beach file that is dropped or chosen among the design files.
  const openFiles = app.openFiles;
  app.openFiles = async (list) => {
    const all = Array.isArray(list) || list instanceof FileList ? [...list] : [];
    const found = all.find((f) => IS_PROJECT.test(f.name));
    if (!found) return openFiles(list);
    if (all.length > 1) app.say(`Only ${found.name} is opened: a project holds its whole design`);
    return openFile(found);
  };

  // Another design takes the project's place; a part added to it does not.
  const openDesign = app.openDesign;
  app.openDesign = async (files, options = {}) => {
    part = Boolean(app.state.design && options.given?.length && options.main === app.state.main &&
      !options.given.some((n) => /\.asm(\.txt)?$|\.json$/i.test(n)));
    try {
      const done = await openDesign(files, options);
      if (done && agreed && !part) forget(); // the discarded work has been replaced
      return done;
    } finally {
      part = false;
      agreed = "";
    }
  };
  let last = "";
  app.on("design", (what) => {
    if (!what?.fresh) return;
    const now = designKey();
    if (!opening && !part) {
      // Save must not write this design over the file of the one before, whatever it is called.
      file = null;
      designs += 1;
      if (now !== last) {
        app.state.views = [];
        app.state.pins = [];
      }
    }
    last = now;
  });

  const unsaved = app.unsaved;
  app.unsaved = () => !restoring && (dirty() ? agreed !== signature(app.state) : unsaved());
  const askUnsaved = app.askUnsaved;
  app.askUnsaved = async () => {
    if (!dirty()) return askUnsaved();
    return (await leave()) ? "discard" : "cancel";
  };

  // ------------------------------------------------------------ the copy of unsaved work

  /** Unsaved changes of a project, or tests that are in no file. */
  const atRisk = () => Boolean(app.state.design) && (file ? dirty() : app.state.tests.length > 0);

  const copy = (what) => call("recovery", { id: own, ...what });

  async function keep() {
    if (opening || app.state.busy) return;
    const now = atRisk() ? signature(app.state) : "";
    if (kept && file && !dirty()) forget(); // changed back to what the file holds
    if (!now || now === kept) {
      // The copy stays this window's own, and is written again if something took it away.
      if (kept) copy({ alive: true }).then((a) => a.kept || (kept = ""), () => {});
      return;
    }
    const turn = forgotten;
    kept = now;
    try {
      const name = file?.name ?? fileName(app.state.design.name);
      const { data } = await call("project_save", gather(app, name, version));
      const answer = await copy({ data, name, at: Date.now() });
      if (turn !== forgotten) forget();
      else if (!answer.kept) kept = "";
    } catch {
      kept = ""; // tried again later
    }
  }
  function forget() {
    kept = "";
    forgotten += 1;
    post("recovery", { id: own, clear: true }).catch(() => {});
  }
  setInterval(keep, 5000);
  // A clean close of work that no project holds leaves nothing to recover. A project closed with
  // changes keeps its copy, which is offered at the next start.
  addEventListener("pagehide", () => {
    if (!file && kept) forget();
    else if (kept) post("recovery", { id: own, gone: true }).catch(() => {});
  });

  async function offer() {
    const found = await post("recovery", { id: own, find: true }).catch(() => null);
    if (!found?.kept) return;
    const choice = await ask("Recover unsaved work?",
      `${found.name} was not saved. The copy is from ${recent.when(found.at)}. Later keeps it and asks again.`,
      [["discard", "Discard"], ["cancel", "Later"], ["recover", "Recover"]]);
    const drop = () => post("recovery", { id: found.id, clear: true }).catch(() => {});
    if (choice === "discard") await drop();
    if (choice !== "recover") return;
    if (await load(found.data, `${found.name}.beach`)) {
      saved = ""; // it is still in no file
      changed();
      await keep(); // under this window, before the old copy goes
      if (kept) await drop();
    }
  }

  // The design or project named on the command line, and any copy of unsaved work from before.
  const openGiven = app.openGiven;
  let started = false;
  app.openGiven = async () => {
    const first = !started;
    started = true;
    if (first && new URLSearchParams(location.search).has("new")) {
      globalThis.history?.replaceState(null, "", location.pathname + location.hash); // a reload is a start
      return;
    }
    try {
      await openGiven();
    } finally {
      if (first) await offer();
    }
  };

  app.provide("newproject", { run: fresh, can: () => Boolean(app.state.design) || "Nothing is open" });
  app.provide("openproject", () => choose()); // asked about unsaved work once a file is chosen
  app.provide("saveproject", { run: () => save(), can: () => Boolean(app.state.design) || "Open a design first",
    tip: () => (dirty() ? `${file.name} has changes that are not saved` : "Design, setup, the last ten tests, views and notes in one .beach file") });
  app.provide("saveprojectas", { run: () => save(true), can: () => Boolean(app.state.design) || "Open a design first" });
}
