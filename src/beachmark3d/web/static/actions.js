// What each command does, by the state and the events of the app, so that it goes on working when a
// pane is drawn in another way. A pane that knows better provides its own instead.

import { copyText } from "./clipboard.js";
import { tiedPair } from "./belts.js";
import { showAbout, showKeys, area } from "./keys.js";
import { failureText } from "./menus.js";
import { isToothed, joinPath, KINDS, progress, splitPath } from "./setup.js";
import { chosenTheme, setTheme } from "./theme.js";
import { cap, nice } from "./text.js";
import { WORKSPACES } from "./commands.js";
import { fieldName, isJointQuestion, openJoints } from "./words.js";

const CHECKS = "https://github.com/fmdcmota/BeachMark3D/blob/main/docs/CHECKS.md";
const $ = (selector) => document.querySelector(selector);

/** `files` is what app.js does with files and dialogs. */
export function provideCommands(app, files) {
  const { state } = app;
  const { provide, layout } = app;
  const lc = () => state.loadcase ?? {};
  const chosen = (kind) => (state.selected?.kind === kind ? state.selected.name : null);
  const body = () => state.design.bodies.find((b) => b.name === chosen("body"));
  const joint = () => state.design.joints.find((j) => j.name === chosen("joint"));
  const ask = (...path) => app.emit("ask", { path: joinPath(path) });

  /** The paths of the answers that are missing: first the joints of an import that nobody has
   *  settled, which a test leaves out, then what it cannot do without. */
  app.open = () => (state.design && state.schema
    ? [...openJoints(state.design), ...progress(state.asks, lc(), state.schema, undefined, state.design).open] : []);
  /** To the place where a missing answer is given. */
  app.toAnswer = (path) => {
    if (!isJointQuestion(path)) return app.emit("ask", { path });
    app.do("readjoints");
    // It opens at the step it was left at.
    $('.im [data-step="joints"]')?.click();
    $(`.im [data-row="${CSS.escape(splitPath(path)[1])}"]`)?.click();
  };

  // ---------------------------------------------------------------- files

  provide("open", files.pick);
  provide("addfile", files.pick);
  provide("recent", { items: files.recentItems });
  provide("example", { items: files.exampleItems });
  provide("clearrecent", files.clearRecent);
  provide("kept", { run: () => app.useKept(), tip: () => (state.kept?.restored ? "Start from the files again" : "Continue from there") });
  provide("save", { run: () => app.exportToml(),
    tip: () => (state.design && app.fileDiffers() ? "The setup differs from its file" : "The setup is as in its file") });
  provide("saveas", () => app.exportToml({ ask: true }));
  provide("savedparts", () => app.exportChanged());
  provide("html", files.report);
  provide("print", files.print);
  provide("json", () => app.exportJson());
  provide("picture", files.picture);
  provide("film", files.film);
  provide("apart", files.apart);
  provide("cancelfilm", () => app.cancelFilm());

  // ---------------------------------------------------------------- the program

  provide("undo", { run: () => app.undo(), tip: () => app.undoName() ?? "" });
  provide("redo", { run: () => app.redo(), tip: () => app.redoName() ?? "" });
  // Asked while the parts are still being drawn, the test starts when that is done.
  let waiting = null;
  const run = () => {
    if (!state.busy) return app.run();
    app.say("The test starts when this is done");
    waiting ??= app.on("busy", (busy) => {
      if (busy) return;
      waiting();
      waiting = null;
      app.run();
    });
  };
  provide("run", { run, tip() {
    const joints = openJoints(state.design);
    if (!joints.length) return undefined;
    const more = joints.length > 1 ? ` And ${joints.length - 1} more like it.` : "";
    return `${fieldName(joints[0], state.design)}${more} Until you say, a test leaves ${more ? "them" : "it"} out`;
  } });
  provide("stop", { run: () => app.stop(), can: () => !app.stopping() || "Stopping" });
  const samples = (n) => ({
    text: `${n.toLocaleString("en-GB")} samples`, note: { 200: "quick", 400: "usual", 1500: "steady" }[n], checked: state.view.samples === n,
    run() {
      state.view.samples = n;
      app.emit("view", state.view);
    },
  });
  provide("samples", { items: () => [200, 400, 1500].map(samples) });
  const theme = (name, text) => ({
    text, checked: chosenTheme() === name,
    run() {
      setTheme(name);
      app.emit("theme");
    },
  });
  provide("theme", { items: () => [theme("light", "Light"), theme("dark", "Dark"), theme("system", "Same as the system")] });
  for (const side of ["left", "bottom", "right"]) {
    provide(side, { run: () => layout.toggle(side), on: () => layout.shown(side) });
  }
  provide("usual", () => layout.usual());
  provide("slim", { run: () => layout.slim(), on: () => layout.isSlim(), can: () => !layout.low || "The window is too low for the large buttons" });
  const turn = (way) => () => {
    const there = WORKSPACES.map(([id]) => id).filter((id) => $(`[data-space=${id}]:not([hidden])`));
    app.go(there.at((there.indexOf(state.workspace) + way) % there.length));
  };
  provide("wsnext", turn(1));
  provide("wsback", turn(-1));
  provide("area", () => area(1));
  provide("areaback", () => area(-1));
  provide("keys", () => showKeys(app));
  provide("checksdoc", () => open(CHECKS, "_blank", "noopener"));
  provide("about", showAbout);

  // ---------------------------------------------------------------- the design

  const inTree = (selector) => {
    layout.open("design");
    setTimeout(() => $(`.tree-pane ${selector}`)?.focus());
  };
  provide("filter", { run: () => inTree("[data-filter]"), can: () => Boolean($(".tree-pane [data-filter]")) || "The list is short enough to see" });
  provide("resetall", () => app.change(Object.entries(state.params).flatMap(([part, sizes]) =>
    Object.keys(sizes).map((param) => ({ part, param, value: undefined }))), "Every size as drawn"));

  // ---------------------------------------------------------------- the setup

  provide("drive", () => ask("drive", "joint"));
  provide("life", () => ask("duty", "life"));
  provide("room", () => ask("duty", "ambient"));
  provide("gravity", () => ask("gravity", "direction"));
  provide("nextopen", () => app.toAnswer(app.open()[0]));
  provide("load", () => {
    const loads = lc().load ?? [];
    let n = loads.length + 1;
    while (loads.some((l) => l.name === `load ${n}`)) n++;
    const part = chosen("body");
    app.change([
      ...(lc().no_external_load ? [{ path: ["no_external_load"], value: undefined }] : []),
      { path: ["load"], value: [...loads, { name: `load ${n}`, ...(part ? { body: part } : {}) }] },
    ], "Load added");
    ask("load", loads.length);
    app.emit("push", { index: loads.length }); // the place is clicked; Escape leaves it to be typed
  });
  provide("noload", { on: () => Boolean(lc().no_external_load), can: () => !lc().load?.length || "Take the loads out first",
    run: () => app.change([{ path: ["no_external_load"], value: lc().no_external_load ? undefined : true }], "Nothing pushes on it") });
  provide("joint", () => ask("joint", joint().name));
  provide("gears", { can: () => state.design.bodies.filter(isToothed).length > 1 || "No two parts here have teeth",
    run() {
      let name = "mesh";
      for (let n = 2; lc().gear?.[name]; n++) name = `mesh_${n}`;
      app.change([{ path: ["gear", name], value: {} }], "Gear pair added");
      ask("gear", name);
    } });
  provide("belts", { can: () => state.design.joints.filter((j) => j.kind === "revolute" || j.kind === "cylindrical").length > 1
    || "A belt needs two joints that turn",
    run() {
      let name = "belt";
      for (let n = 2; lc().belt?.[name]; n++) name = `belt_${n}`;
      app.change([{ path: ["belt", name], value: tiedPair(state.design.joints) }], "Belt added");
      ask("belt", name);
    } });
  const fixed = () => state.design.joints.filter((j) => j.kind === "fixed" && !lc().joint?.[j.name]
    && Object.values(state.schema?.interfaces ?? {}).some((kind) => kind.joints?.includes("fixed")));
  provide("fasten", { can: () => fixed().length > 0 || "Every fixed joint is checked", items: () => fixed().map((j) => ({
    text: cap(nice(j.name)), icon: "fixed",
    run() {
      app.change([{ path: ["joint", j.name], value: {} }], `${cap(nice(j.name))} checked`);
      ask("joint", j.name);
    },
  })) });
  provide("check", { can: () => !lc().part?.[chosen("body")]?.type || "Checked already", items: () =>
    Object.entries(state.schema?.members ?? {}).map(([kind, spec]) => {
      const name = chosen("body");
      const word = (KINDS[kind] ?? spec.label ?? kind).toLowerCase();
      return { text: `As a ${word}`, run() {
        app.change([{ path: ["part", name, "type"], value: kind }], `${cap(nice(name))} checked as a ${word}`);
        ask("part", name);
      } };
    }) });
  /** Where the check of what is chosen stands in the setup, and what is left there without it. */
  const checked = () => {
    const { kind, name } = state.selected;
    if (kind === "body" && lc().part?.[name]?.type) {
      // Mass, material and print direction of the part are not about this check.
      const rest = Object.entries(lc().part[name]).filter(([k]) => ["mass", "com", "inertia", "material", "layers"].includes(k));
      return { path: ["part", name], value: rest.length ? Object.fromEntries(rest) : undefined };
    }
    if (kind === "joint" && joint()?.kind === "fixed" && lc().joint?.[name]) return { path: ["joint", name], value: undefined };
    return ["gear", "mesh"].includes(kind) && lc().gear?.[name] ? { path: ["gear", name], value: undefined } : null;
  };
  provide("uncheck", { can: () => Boolean(checked()) || "It has no check of its own",
    run: () => app.change([checked()], `${cap(nice(state.selected.name))} no longer checked`) });
  provide("drivethis", { can: () => (lc().drive?.joint === chosen("joint") ? "Driven already" : true),
    run: () => app.change([{ path: ["drive", "joint"], value: chosen("joint") }], `${cap(nice(chosen("joint")))} driven`) });
  provide("props", () => {
    const place = placeOf(state.selected);
    if (place) ask(place.kind === "body" ? "part" : place.kind === "joint" ? "joint" : "gear", place.name);
  });

  // ---------------------------------------------------------------- the answer

  /** Show a part of the results and put the keyboard there. */
  const read = (key) => () => {
    layout.open("results");
    setTimeout(() => {
      const at = $(`.results-pane [data-key="${key}"]`);
      for (let fold = at; fold; fold = fold.parentElement.closest("details")) if (fold.matches("details")) fold.open = true;
      const head = at?.querySelector("h3, summary") ?? at;
      head?.focus({ preventScroll: true });
      head?.scrollIntoView({ block: "start" });
    });
  };
  provide("works", read("works"));
  provide("failures", read("table"));
  provide("unassessed", read("unassessed"));
  provide("inputs", read("rests"));
  provide("changes", read("changes"));
  provide("how", read("tested"));
  provide("first", () => app.select({ kind: "mode", name: state.result.report.ranking[0].mode }));
  provide("itsfail", () => {
    layout.open("results");
    setTimeout(() => $(".results-pane .mode:is(.selected, .related) .line")?.focus());
  });
  provide("copytext", async () => {
    const { report } = state.result;
    const mode = chosen("mode") ?? report.ranking[0].mode;
    await copyText(app, failureText(report, mode));
  });
  const others = () => state.tests.filter((t) => t.result !== state.result).reverse();
  const since = (t) => t.changed?.join(", ") || "first test";
  provide("against", { items: () => others().map((t) => ({ text: `Test ${t.n}`, note: since(t), checked: state.against === t.n,
    run() {
      state.against = t.n;
      app.emit("changes"); // the results draw the comparison again
      read("compare")();
    } })) });
  provide("goback", { items: () => others().map((t) => ({ text: `Test ${t.n}`, note: since(t), run: () => app.backTo(t.n) })) });

  // ---------------------------------------------------------------- playing

  const press = (selector) => () => $(selector)?.click();
  provide("play", press(".tm-play"));
  provide("cycle", { on: () => app.clock.mode !== "life" && app.clock.playing, run() {
    layout.open("motion");
    if (app.clock.mode === "life") app.clock.set({ mode: "cycle", life: 0, playing: true });
    else app.clock.set({ playing: !app.clock.playing });
  } });
  provide("wholelife", { on: () => app.clock.mode === "life", run() {
    layout.open("motion");
    if (app.clock.mode === "life") return app.clock.set({ mode: "cycle", life: 0, playing: false });
    app.clock.set({ mode: "life", life: 0, playing: false });
    press(".tm-play")();
  } });
  provide("plot", { can: () => Boolean($("[data-plot]")) || "Choose a joint first, and one cycle", items: () =>
    [...document.querySelectorAll("[data-plot]")].map((el) => ({
      text: el.textContent.trim(), checked: el.getAttribute("aria-pressed") === "true", run: () => el.click(),
    })) });

  // ---------------------------------------------------------------- the view

  provide("grid", { on: () => state.view.grid !== false, run() {
    state.view.grid = state.view.grid === false;
    app.emit("view", state.view);
  } });

  /** Where a ref is in the model: a failure is at its joint or its part. */
  function placeOf(ref) {
    if (ref?.kind !== "mode") return ref;
    const place = state.result?.places?.[ref.name];
    if (!place) return null;
    return place.body ? { kind: "body", name: place.body } : { kind: place.kind, name: place.name };
  }
  provide("axis", { can: () => Boolean(joint().quat) || "Its axis is not known", run() {
    const [x, y, z, w] = joint().quat;
    app.viewer?.look([2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)]); // the frame's own Z
  } });

  // Show or hide parts.
  const all = () => state.design.bodies.map((b) => b.name);
  provide("hide", { run: () => app.show([chosen("body")], state.hidden.has(chosen("body"))), on: () => state.hidden.has(chosen("body")) });
  provide("hideothers", () => {
    app.show([chosen("body")], true);
    app.show(all().filter((name) => name !== chosen("body")), false);
  });
  provide("showall", () => app.show(all(), true));
  provide("none", () => app.select(null));

  // The first test of a design shows the answer. After that the program stays where the user is.
  let tested = false;
  app.on("design", (what) => what?.fresh && (tested = false));
  app.on("result", (what) => {
    if (!what?.ran) return;
    if (!tested) app.go("results");
    tested = true;
  });
}
