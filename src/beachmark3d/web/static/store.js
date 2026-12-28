// What the app knows, and the calls that change it. The panels only read it and call these.

import { fileName, nameWithTest } from "./file-names.js";
import { post } from "./api.js";
import * as recent from "./recent.js";
import { htmlPage } from "./inch.js";
import { fieldName, getPath, gravitySummary, joinPath, quotePath, splitPath } from "./setup.js";
import { build, fromMesh, overlaps, ready } from "./solid.js";
import { cap, nice, percent, times } from "./text.js";
import { doubts } from "./swap.js";
import { alikeName } from "./tree.js";
import * as T from "./vendor/three.js";

const TEXT = /\.(asm|part)(\.txt)?$|\.(json|toml|mesh)$/i;
const STEP = /\.(step|stp)$/i;
const MATES = /\.mates\.json$/i;
/** The mates file given with a STEP file: the one of its name, or the only one. */
async function matesFor(given, step) {
  const all = given.filter(([name]) => MATES.test(name));
  const bare = (name) => name.toLowerCase().replace(MATES, "").replace(STEP, "");
  const [name, file] = all.find(([n]) => bare(n) === bare(step)) ?? (all.length === 1 ? all[0] : []);
  return name ? { name, text: typeof file === "string" ? file : await file.text() } : null;
}
const NATIVE = /\.(sldasm|sldprt)$/i;
export const NATIVE_WORDS = "SolidWorks files cannot be read here. In SolidWorks: File, Save As, STEP AP214. Then open that file.";
// What a .toml file holds when it is meant as a setup.
const SETUP = /^\s*(\[\[?(drive|duty|load|joint|gear|contact|spring|part|size|clutch|shift)\b|no_external_load\b)/m;
// A test of a large design holds a few megabytes, so not every one can be kept for ever.
const MOST_TESTS = 40;
const MOST_DESIGNS = 4; // whose tests are kept in memory

async function call(action, payload) {
  let answer;
  try {
    answer = await post(action, payload);
  } catch {
    answer = { ok: false, error: "The program behind this page does not answer. Start it again with 'beachmark ui'." };
  }
  if (answer.ok) return answer;
  const error = new Error(answer.error ?? "Something went wrong.");
  error.stopped = answer.stopped;
  error.problems = answer.problems ?? [];
  error.field = answer.field;
  throw error;
}

function later(fn, wait) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

export function createApp() {
  const listeners = new Map();
  const solids = new Map(); // body name -> solid
  const drawn = new Map(); // body name -> the shape it was made from, as text
  let opened = 0; // so that an answer to an old question is dropped
  const clashed = new Map(); // a change, by what it sets -> the pairs it was found to push together
  let shown = 0; // the designs opened so far
  let ran = 0;
  const sitting = new Map(); // the tests of the designs that were open before, by name and main file
  let testsOf = ""; // whose tests the ones in the state are
  let previewed = 0;
  let edits = 0; // counts changes, so that work begun on a result is given up after one
  const madeFrom = new WeakMap(); // result -> the design and setup it was tested with, see contentOf
  let changed = false; // a size was changed and the parts are not read again yet
  let drawing = Promise.resolve(); // a test waits for it, because the drawn parts give the masses
  let reading = null; // the read of the design that is under way
  let testing = null; // the job of the test that is under way
  let agreed = ""; // the missing files that a test has been let go ahead without
  let filming = null; // stops the film that is being made
  const designed = new Map(); // "part.size" -> what the design says
  const jobs = new Set(); // what the app is busy with, the newest last
  const drawable = new Set(); // bodies that have been drawn since the design was opened
  const history = { past: [], future: [], last: null, at: 0 }; // for undo and redo
  let savedAs = ""; // the setup as it was opened or last saved
  let handle = null; // the file that the setup was saved to, if the browser gave one
  let unkept = false; // the setup was changed and is not yet in this browser's storage
  let storable = false; // the last attempt to keep the work there went well
  const setupText = () => JSON.stringify([app.state.loadcase, app.state.params]);

  const app = {
    state: {
      files: {}, meshes: {}, main: null, params: {}, design: null, loadcase: {}, asks: [], notes: [],
      schema: null, result: null, before: null, selected: null, hovered: null, busy: null,
      overlaps: [], standIn: false,
      draft: {}, // the load case as measured from the parts, or as the files give it
      typed: new Set(), // the paths of the load case that were typed or applied
      refused: null, // {part, param, message} of a size that cannot be used
      hidden: new Set(), // names of the parts not shown
      names: {}, // own names, as {"body rod": "Main rod"}: they change what is shown and nothing else
      // The tests of this design, oldest first, at most MOST_TESTS: {n, at, name, result, loadcase,
      // params, typed, samples, changed: [what differs from the test before]}
      tests: [],
      against: null, // n of the test compared with
      sample: null, // the id of the example that is open
      remark: "", // the notes for the report
      // {at, restored, setup} when the design has work from before: put back (restored), or only
      // offered. `setup` is the one that the link leads to.
      kept: null,
      stale: false, error: null, problems: [], view: { samples: 400, tab: "setup" },
    },
    solids,
    progress: null, // {share: 0..1 or null, words, left: seconds or null} while something runs

    on(event, fn) {
      if (!listeners.has(event)) listeners.set(event, new Set());
      listeners.get(event).add(fn);
      return () => listeners.get(event).delete(fn);
    },
    emit(event, data) {
      for (const fn of [...(listeners.get(event) ?? [])]) {
        try {
          fn(data);
        } catch (error) {
          console.error(error); // one panel's mistake must not stop the others
        }
      }
    },

    select(ref) {
      app.state.selected = ref;
      app.emit("select", ref);
    },
    hover(ref) {
      app.state.hovered = ref;
      app.emit("hover", ref);
    },

    /** A short word on something that is done; emits "said". */
    say: (text) => app.emit("said", text),
    /** Ask for the menu of `ref` at this point of the page; emits "menu". */
    menu: (ref, x, y) => app.emit("menu", { ref, x, y }),
    show(names, visible) {
      const { hidden } = app.state;
      for (const name of names) {
        if (hidden.has(name) !== visible) continue; // it is so already
        if (visible) hidden.delete(name);
        else hidden.add(name);
        app.emit("visibility", { body: name, visible });
      }
    },

    /** What a part, a joint or a gear pair is called on screen: the name given here, or else that
     *  of its file. Copies that were named together keep their numbers. */
    named({ kind, name }) {
      const { names } = app.state;
      const [use, number] = alikeName(kind, name);
      const together = own(names, `${kind} ${use}`);
      return own(names, `${kind} ${name}`) ?? (together && number ? `${together} ${number}` : null) ??
        (name === "world" ? "Ground" : cap(nice(name)));
    },
    /** Give it a name of its own, as one step of undo. No name, or that of the file, takes it back.
     *  `ref.name` may be what several copies share, and then names them all. */
    rename(ref, text) {
      const key = `${ref.kind} ${ref.name}`;
      const words = text.replace(/\s+/g, " ").trim();
      const names = { ...app.state.names };
      if (words && words !== cap(nice(ref.name))) names[key] = words;
      else delete names[key];
      if (names[key] === app.state.names[key]) return;
      remember(null, `${cap(nice(ref.name))} renamed`, false);
      app.state.names = names;
      app.emit("names");
      keepNames();
    },

    // ------------------------------------------------------------ opening a design

    async openFiles(list) {
      const files = {};
      const meshes = {};
      const skipped = [];
      // An assembly from another program is read in its own steps, which import.js shows.
      const given = [...entries(list)];
      const step = given.find(([name]) => STEP.test(name));
      if (step && app.importStep) {
        if (given.length > 1) app.say(`Only ${step[0]} is opened: a STEP file is a whole design`);
        const [name, file] = step;
        const mates = await matesFor(given, name);
        return app.importStep(name, typeof file === "string" ? file : await file.text(), mates);
      }
      const job = begin("Reading your files");
      try {
        if (given.some(([name]) => MATES.test(name))) throw new Error("That is a mates file. Open it together with its STEP file.");
        const native = given.find(([name]) => NATIVE.test(name));
        if (native) throw new Error(NATIVE_WORDS);
        for (const [name, file] of given) {
          if (typeof file === "string") files[name] = file;
          else if (/\.zip$/i.test(name)) {
            Object.assign(files, (await call("unpack", { name, data: await base64(file) })).files);
          } else if (/\.stl$/i.test(name)) meshes[stem(name)] = await readStl(file);
          else if (TEXT.test(name)) files[name] = await file.text();
          else skipped.push(name);
        }
        // Meshes dropped on an open design are drawn in place of its parts.
        if (!Object.keys(files).length && Object.keys(meshes).length && app.state.design) {
          const lost = strangers(meshes);
          const known = await toDraw(Object.entries(meshes).filter(([name]) => !lost.includes(name)), job);
          if (known.length) {
            // A step of its own: the shapes and the results of before can be had back.
            const replaced = app.state.design.bodies.filter((body) => meshOf(body, Object.fromEntries(known)))
              .map((body) => cap(nice(body.name)));
            const words = `${replaced.join(", ")} now drawn from the STL file${known.length > 1 ? "s" : ""}`;
            remember(null, words);
            app.state.meshes = { ...app.state.meshes, ...Object.fromEntries(known) };
            // What was said of a file that was refused before goes with this one.
            Object.assign(app.state, { error: null, problems: [] });
            app.emit("error", null);
            judge(); // a new shape has a new weight
            await (drawing = draw(app.state.design, true));
            app.say(`${words}. Undo brings back the shape of before`);
          }
          if (lost.length) {
            throw new Error(`No part is called ${lost.join(" or ")}. Give the STL file the name of the part it shows.`);
          }
          return;
        }
        if (!Object.keys(files).length) {
          throw new Error(
            skipped.length
              ? "None of those files can be read. Open a STEP file or a zip, or an .asm.txt file with the .part.txt files it uses."
              : "There was nothing to open.",
          );
        }
        // One more part or load case for the design that is open.
        const adds = app.state.design && !Object.keys(files).some((n) => /\.asm(\.txt)?$|\.json$/i.test(n));
        // A new setup takes the place of the one before, which would otherwise be preferred.
        const setup = Object.keys(files).find((n) => /\.toml$/i.test(n) && SETUP.test(files[n]));
        // What was typed for it stays, unless a new setup says otherwise.
        const typed = adds && !setup;
        const had = Object.entries(app.state.files).filter(([n]) => !(setup && /\.toml$/i.test(n)));
        const done = await app.openDesign(adds ? { ...Object.fromEntries(had), ...files } : files, {
          given: Object.keys(files),
          // Files that take the place of those of the open design have to be readable.
          replacing: Boolean(app.state.design) && (adds || app.state.main in files),
          main: adds ? app.state.main : null,
          meshes: adds ? { ...app.state.meshes, ...meshes } : meshes,
          params: adds ? app.state.params : {},
          keep: typed,
          setup: adds ? setup : null,
          job,
        });
        if (!done) return;
        if (!adds) await comeBack(false);
        keepRecent();
        if (skipped.length) app.say(`Not used: ${listed(skipped)}`);
      } catch (error) {
        fail(error);
      } finally {
        job.end();
      }
    },

    /** The files that reading a STEP file made, opened like any design. */
    async openImported(files, main) {
      const job = begin("Opening the assembly");
      try {
        if (!(await app.openDesign(files, { main, job }))) return false;
        await comeBack(false);
        keepRecent();
        return true;
      } catch (error) {
        fail(error);
        return false;
      } finally {
        job.end();
      }
    },

    /** What is said about the joints of an imported design: `answers` is {id: {state, ...}},
     *  `more` may give `ground` and `leave_out`. One step of undo, called `label`. */
    async decide(answers, label, more = {}) {
      if (testing) return false;
      const job = begin("Putting the joints in");
      const of = shown;
      try {
        const { files, main } = app.state;
        const answer = await call("decide", { files, main, ...more, answers });
        if (of !== shown) return false;
        remember(null, label);
        app.state.files = answer.files;
        judge();
        if (app.state.selected) app.select(null);
        changed = true;
        await read();
        keepRecent();
        return true;
      } catch (error) {
        fail(error, "motion");
        return false;
      } finally {
        job.end();
      }
    },

    /** A newer file of the imported design that is open: its files and the setup as they now
     *  are, put in as one step of undo, so that nothing is lost by trying. */
    async updateImported(files, loadcase, label) {
      if (testing) return false;
      const job = begin("Updating the design");
      try {
        remember(null, label);
        app.state.files = files;
        app.state.loadcase = loadcase;
        judge();
        if (app.state.selected) app.select(null);
        changed = true;
        await read();
        app.emit("loadcase");
        keepRecent();
        return true;
      } catch (error) {
        fail(error, "motion");
        return false;
      } finally {
        job.end();
      }
    },

    async openSample(id) {
      const job = begin("Opening the sample");
      try {
        const { samples } = await call("samples", {});
        const sample = samples.find((s) => s.id === id);
        if (!sample) throw new Error(`There is no sample called ${id}.`);
        if (await app.openDesign(sample.files, { main: sample.main, loadcase: sample.loadcase, job })) {
          app.state.sample = id;
          await comeBack(false);
        }
      } catch (error) {
        fail(error);
      } finally {
        job.end();
      }
    },
    samples: async () => (await call("samples", {})).samples,
    /** A design that was open before, as `recent.list` gives it. */
    async openRecent({ name, main, files, sample }) {
      const job = begin(`Opening ${name}`);
      try {
        const loadcase = sample ? (await call("samples", {})).samples.find((s) => s.id === sample)?.loadcase : null;
        if (await app.openDesign(files, { main, loadcase, job })) {
          app.state.sample = sample ?? null;
          await comeBack(true);
          keepRecent();
        }
      } catch (error) {
        fail(error);
      } finally {
        job.end();
      }
    },
    /** The design named on the command line, if there is one. */
    async openGiven() {
      const { files, main, given } = await call("start", {});
      if (given) return app.openFiles([fileOf(given)]);
      if (!main) return;
      const job = begin(`Opening ${main}`);
      try {
        if (await app.openDesign(files, { main, job })) {
          await comeBack(false);
          keepRecent();
        }
      } catch (error) {
        fail(error);
      } finally {
        job.end();
      }
    },

    /** `keep`: the design is the one open with a file added, so what was typed for it stays. */
    async openDesign(files, {
      main = null, loadcase = null, meshes = {}, params = {}, keep = false, setup = null,
      given = [], replacing = false, job,
    } = {}) {
      const turn = ++opened;
      let answer = await call("open", { files, main, params, sizes: !keep });
      if (turn !== opened) return false;
      // A setup added to the open design that cannot be read leaves everything as it was.
      const unread = setup ? (answer.problems ?? []).filter((p) => p.startsWith(`${setup} was not used`)) : [];
      if (unread.length) {
        throw Object.assign(new Error(`${setup} could not be used, so the setup is as it was.`), { problems: unread });
      }
      // The setup among the files may change sizes. Those are put on top, and the design as
      // drawn is shown first, so that the model list can say what each size was.
      let asDrawn = null;
      if (answer.sizes && Object.keys(answer.sizes).length) {
        asDrawn = answer.design;
        params = withSizes(params, answer.sizes);
        const { problems } = answer;
        answer = await call("open", { files, main, params });
        if (turn !== opened) return false;
        answer.problems = [...new Set([...(problems ?? []), ...(answer.problems ?? [])])];
      }
      const broken = unreadable(answer.design.gaps ?? [], given);
      if (broken && replacing) throw new Error(`${broken} The design is as it was.`);
      if (broken) answer.problems = [...(answer.problems ?? []), broken];
      if (!keep && !setup && app.unsaved()) {
        const choice = await app.askUnsaved();
        if (choice === "cancel" || (choice === "save" && !(await app.exportToml()))) return false;
        if (turn !== opened) return false;
      }
      app.emit("leaving"); // while the design that is about to go is still drawn
      await app.keepWork(); // of that design
      // Parts added to an open design keep what was not saved; anything else starts afresh.
      const fresh = !keep || setup || setupText() === savedAs;
      if (!keep) {
        // The tests of a design are kept for the sitting, and come back with it.
        const { tests } = app.state;
        sitting.delete(testsOf);
        if (tests.length) sitting.set(testsOf, tests);
        if (sitting.size > MOST_DESIGNS) sitting.delete(sitting.keys().next().value);
        testsOf = JSON.stringify([answer.design.name, answer.design.main ?? main]);
        const back = sitting.get(testsOf) ?? [];
        Object.assign(app.state, { tests: back, against: back.at(-1)?.n ?? null });
        designed.clear();
        for (const body of (asDrawn ?? answer.design).bodies) {
          for (const { name, value, unit } of body.params ?? []) {
            designed.set(`${body.name}.${name}`, unit ? `${value} ${unit}` : `${value}`);
          }
        }
      }
      app.state.hidden.clear();
      agreed = "";
      if (!keep) {
        handle = null;
        Object.assign(app.state, { sample: null, kept: null, remark: "", names: {} });
      }
      storable = recent.fits(files);
      ran += 1; // a test still running belongs to the design before
      shown += 1;
      changed = false;
      if (testing) call("stop", { job: testing.id }).catch(() => {});
      testing?.end();
      testing = null;
      solids.clear();
      drawn.clear();
      drawable.clear();
      forget();
      const draft = answer.draft ?? {};
      const kept = keep ? follow(app.state.loadcase, app.state.draft, draft, app.state.typed) : null;
      if (!keep) app.state.typed = new Set();
      Object.assign(app.state, {
        files, meshes, main: answer.design.main, params, design: answer.design,
        loadcase: kept ?? loadcase ?? structuredClone(draft), draft,
        asks: quoted(answer.asks), notes: quoted(answer.draft_notes),
        schema: answer.schema, result: null, before: null, selected: null, hovered: null, stale: false,
        error: null, refused: null, problems: answer.problems ?? [], overlaps: [], standIn: false,
      });
      if (fresh) savedAs = setupText();
      app.clock.set({ mode: "cycle", t: 0, life: 0, playing: false });
      if (asDrawn) Object.assign(app.state, { design: asDrawn, params: {} });
      app.emit("design", { fresh: true });
      if (asDrawn) {
        Object.assign(app.state, { design: answer.design, params });
        app.emit("design", { fresh: false });
      }
      app.emit("loadcase");
      app.emit("result");
      job?.say("Drawing the parts");
      await (drawing = draw(answer.design, false));
      if (turn !== opened) return false;
      app.state.standIn = Boolean(answer.design.motion?.looking);
      if (answer.design.motion) play();
      else preview();
      return true;
    },

    setParam(body, name, text) {
      remember(`size ${body} ${name}`);
      setSize(body, name, text);
      judge();
      changed = true;
      readSoon();
    },

    // ------------------------------------------------------------ the test

    setLoadcase(path, value) {
      remember(path);
      const next = structuredClone(app.state.loadcase);
      put(next, splitPath(path), value);
      // A value typed over what a chosen motor gave is no longer that motor.
      if (FROM_MOTOR.includes(path) && next.drive?.motor) {
        delete next.drive.motor;
        delete next.drive.motor_source;
      }
      markTyped(app.state.loadcase, next, splitPath(path));
      app.state.loadcase = next;
      app.state.error = null;
      app.state.problems = [];
      judge();
      app.emit("loadcase", { path });
      if (path.startsWith("drive")) preview();
    },

    /** Every gear of the shift table tested in turn, under a name that `stopGears` takes. */
    testGears: (job) => call("gears", { ...design(), loadcase: app.state.loadcase, masses: masses(), job }),
    gearsProgress: (job) => call("progress", { job }),
    stopGears: (job) => call("stop", { job }).catch(() => {}),

    /** The lowest reserve with one input at each end of its range, at typical values. */
    async numberEnds(key) {
      await read();
      const { loadcase } = app.state;
      return call("number_ends", { ...design(), loadcase, masses: masses(), key });
    },

    /** The table of motors, each judged on this design where the setup allows it. */
    /** The machine followed through time, as `asked`: see dynamics.js. */
    dynamics(asked, job) {
      const { loadcase } = app.state;
      return call("dynamics", { ...design(), loadcase, masses: masses(), dynamics: asked, job });
    },

    motors() {
      const { design: drawn, loadcase } = app.state;
      if (!drawn) return call("motors", {});
      return call("motors", { ...design(), loadcase, masses: masses() });
    },

    /** A question about the design and setup on screen, asked of the program: see jam.js. */
    whatif(action, more) {
      return call(action, { ...design(), loadcase: app.state.loadcase, masses: masses(), ...more });
    },
    /** The stresses of one part, its shape given by the page; how far that is; and stop. */
    stressOf(asked) {
      return call("stress", { ...design(), loadcase: app.state.loadcase, masses: masses(), ...asked });
    },
    progressOf: (job) => call("progress", { job }),
    stopJob: (job) => call("stop", { job }),

    /** Which bearings of the parts table last `hours` at a joint, under the present setup. */
    partsSearch(joint, hours, bore) {
      return call("parts_search", { ...design(), loadcase: app.state.loadcase, masses: masses(), joint, hours, bore });
    },

    /** Put a motor of the table into the setup, in place of the one there, in one step. */
    chooseMotor(row) {
      if (!app.state.design) return;
      remember(null, `motor ${row.name}`);
      const next = structuredClone(app.state.loadcase);
      for (const key of MOTOR_KEYS) delete next.drive?.[key];
      for (const [key, value] of Object.entries(row.set)) put(next, ["drive", key], value);
      markTyped(app.state.loadcase, next, ["drive"]);
      app.state.loadcase = next;
      app.state.error = null;
      app.state.problems = [];
      judge();
      app.emit("loadcase", { path: "drive" });
      preview();
    },

    /** Test what is on screen. `step` is the step of undo of the change that is being tried. */
    async run(step) {
      const { state } = app;
      if (testing || !state.design) return;
      const held = app.blocked?.(); // an imported design with parts that nothing holds
      if (held) return app.say(held);
      const lacking = JSON.stringify(state.design.missing ?? []);
      if (lacking !== "[]" && lacking !== agreed && app.askMissing) {
        if (!(await app.askMissing(state.design.missing))) return;
        agreed = lacking; // asked once
      }
      if (testing) return;
      const turn = ++ran;
      const job = (testing = begin("Testing"));
      job.id = crypto.randomUUID();
      history.last = null; // what is typed after a test is a step of its own
      try {
        // The parts must be drawn with the sizes on screen, because that gives their weights.
        await read();
        if (turn !== ran) return;
        state.error = null;
        state.problems = [];
        const { loadcase, params, view: { samples } } = state;
        const { files, meshes, main } = state;
        const tested = { loadcase, params, typed: new Set(state.typed), samples, files, meshes, main };
        const content = contentOf(tested);
        if (job.stopped) return app.say("Test stopped");
        // The test begins at once, and takes what the search for clashes finds when that is done.
        const search = app.clashes?.(); // see clash.js
        follows(job);
        const running = call("run", {
          ...design(), loadcase, samples, masses: masses(), clashes_later: Boolean(search), job: job.id,
        });
        search?.then((clashes) => testing === job && call("clashes", { job: job.id, clashes }).catch(() => {}));
        const answer = await running;
        if (turn !== ran) return;
        if (job.stopped) return app.say("Test stopped");
        state.before = state.result;
        state.result = answer;
        state.result.report.changes.forEach((change, i) => Object.assign(change, answer.edits[i]));
        madeFrom.set(answer, content);
        state.stale = content !== contentOf(state); // changed while the test ran
        state.selected = null;
        keepTest(answer, tested);
        if (step) step.ran = answer;
        // A step of undo back to what was just tested has this result, although it was made
        // before the result was there.
        for (const held of [...history.past, ...history.future]) {
          if (madeFrom.get(held.result) === content) continue;
          if (contentOf({ ...state, loadcase: held.loadcase, params: held.params }) !== content) continue;
          Object.assign(held, { result: answer, before: state.before });
        }
        app.emit("result", { ran: true });
        app.emit("select", null);
        app.clock.set({ mode: "cycle", life: 0 });
        play();
        collisions(state.result);
      } catch (error) {
        if (turn !== ran) return;
        if (job.stopped) app.say("Test stopped");
        // Nobody pressed Stop: the program heard nothing from this page for too long.
        else if (error.stopped) fail(Object.assign(new Error("It was given up because the window did not answer."), { again: true }), "test");
        else fail(error, "test");
      } finally {
        job.end();
        if (testing === job) {
          testing = null;
          tell(null);
        }
      }
    },

    /** Stop the test under way. What is on screen stays as it was. */
    stop() {
      const job = testing;
      if (!job || job.stopped) return;
      job.stopped = true;
      job.say("Testing"); // so that the panels draw again, and read `stopping`
      call("stop", { job: job.id }).catch(() => {
        // The server cannot be told: the answer is dropped when it comes.
        if (testing !== job) return;
        ran += 1;
        testing = null;
        job.end();
        tell(null);
        app.say("Test stopped");
      });
    },
    stopping: () => Boolean(testing?.stopped),

    /** Put a suggested change into the design or the setup, and test again. A change is
     *  suggested for one design and setup, so it is not made once they are others. `said`
     *  is what `applied()` then tells. */
    async applyChange({ edits: places }, said = "") {
      if (!places?.length || testing || app.state.stale) return;
      remember(null);
      const step = history.past.at(-1);
      Object.assign(step, { prefix: "Applied: ", applied: said });
      putEdits(places);
      app.emit("loadcase");
      await app.run(step);
    },
    /** What was applied, while the test of it is on screen and `undo` would take it back. */
    applied() {
      const step = history.past.at(-1);
      const shown = step?.ran && step.ran === app.state.result && !app.state.stale;
      return shown ? step.applied : "";
    },

    /** Several changes as one step of undo, without a test. Each is {path: [...], value} or
     *  {part, param, value}; a value of undefined takes it out. `of` is the field they were all
     *  changed from, if it was one: quick changes there are one step, as in setLoadcase. */
    change(places, label, of = null) {
      if (!places?.length) return;
      remember(of, label);
      putEdits(places);
      app.state.error = null;
      app.state.problems = [];
      app.emit("loadcase", of === null ? undefined : { path: of });
      if (changed) readSoon();
      preview();
    },

    /** Take back what was typed at these paths, as one step of undo: they hold again what the
     *  files or the parts say, and follow the parts. */
    takeBack(paths, label) {
      remember(null, label);
      const next = structuredClone(app.state.loadcase);
      for (const path of paths) put(next, splitPath(path), structuredClone(getPath(app.state.draft, path)));
      app.state.loadcase = next;
      app.state.typed = new Set([...app.state.typed].filter((t) => !paths.some((p) => `${t}.`.startsWith(`${p}.`))));
      app.state.error = null;
      app.state.problems = [];
      judge();
      app.emit("loadcase", { path: paths[0] });
      preview();
    },

    /** What a project file holds beside what `openDesign` takes, put in after it (project.js).
     *  `tests` are as `state.tests`, and one with `otherFiles` was made with other files. */
    async adopt({ tests, current, params, typed, names, remark, sample, samples }) {
      if (ordered(params) !== ordered(app.state.params)) {
        app.state.params = params;
        changed = true;
        await read();
      }
      for (const t of tests) {
        madeFrom.set(t.result, t.otherFiles ? "" : contentOf({ ...app.state, loadcase: t.loadcase, params: t.params }));
      }
      Object.assign(app.state, { tests, typed: new Set(typed), names, remark, sample, against: tests.at(-2)?.n ?? null });
      app.state.view.samples = samples ?? app.state.view.samples;
      app.emit("view", app.state.view);
      app.emit("names");
      const now = tests.find((t) => t.n === current);
      if (!now) return;
      const before = tests[tests.indexOf(now) - 1];
      Object.assign(app.state, { result: now.result, before: before?.result ?? null });
      app.state.stale = outdated();
      app.emit("result", { stale: app.state.stale });
      app.emit("loadcase");
    },

    /** Put back the setup, the sizes and the result of test `n`, as one step of undo. The files
     *  stay as they are, so a test of other files is shown as out of date. Whether it went back. */
    backTo(n) {
      const test = app.state.tests.find((t) => t.n === n);
      if (!test || testing) return false;
      const left = app.state.tests.find((t) => t.result === app.state.result);
      remember(null, `Back to test ${n}`);
      if (left && left !== test) app.state.against = left.n;
      const { loadcase, params, typed, result } = test;
      const before = app.state.tests[app.state.tests.indexOf(test) - 1]?.result ?? null;
      restore({ loadcase, params, typed, result, before });
      touched();
      app.state.selected = null;
      app.emit("select", null);
      return true;
    },

    /** Give test `n` a name of its own. An empty one takes it away. */
    nameTest(n, name) {
      const test = app.state.tests.find((t) => t.n === n);
      if (!test) return;
      test.name = String(name).trim();
      app.emit("changes");
    },

    /** What differs from one setup to another, each as a few words. */
    changesBetween,

    /** What to do with a setup that another design would replace: "save", "discard" or "cancel".
     *  The page asks the user. */
    askUnsaved: async () => "discard",

    /** Whether the setup differs from the one in the files, as opened or last saved. */
    fileDiffers: () => Boolean(app.state.design) && setupText() !== savedAs,
    /** Whether work would be lost: it differs and this browser cannot keep it. */
    unsaved: () => app.fileDiffers() && !storable,

    /** Keep the setup in this browser now, if it was changed. */
    async keepWork() {
      if (!unkept || !app.state.design) return;
      unkept = false;
      const { loadcase, params, typed, view: { samples } } = app.state;
      const work = app.fileDiffers() ? { loadcase, params, typed: [...typed], samples, at: Date.now() } : null;
      storable = await keepRecent(app.state.files, { work, sample: app.state.sample });
    },

    /** Follow the link of `state.kept`, as one step of undo. */
    useKept() {
      const { kept } = app.state;
      if (!kept || testing) return;
      remember(null, kept.restored ? "Start from the files again" : "Continue from before");
      goTo(kept.setup);
      touched();
    },
    /** The step that Undo would take back now, to know it again by. */
    lastStep: () => history.past.at(-1) ?? null,
    canUndo: () => history.past.length > 0,
    canRedo: () => history.future.length > 0,
    undo: (count) => travel(history.past, history.future, count),
    redo: () => travel(history.future, history.past),
    undoName: () => (app.canUndo() ? stepName(history.past, history.past.length - 1) : null),
    redoName: () => (app.canRedo() ? stepName(history.future, history.future.length - 1) : null),
    /** The last ten steps that can be taken back, the newest first. */
    undoNames: () =>
      history.past.map((_, i) => i).slice(-10).reverse().map((i) => stepName(history.past, i)),

    /** The setup with the changed sizes, and what the drawn parts weigh at those sizes, so
     *  that 'beachmark run' gives the result that the app shows. */
    async exportToml({ ask = false } = {}) {
      try {
        await read(); // the weights are of the parts with the sizes on screen
        const { loadcase, params, design: { name }, main, view: { samples } } = app.state;
        const file = `${fileName(name)} setup.toml`;
        const { text } = await call("toml", {
          loadcase, ...design(), sizes: params, measured: masses(), run: { main, name: file, samples },
        });
        const written = setupText();
        const saved = await save(file, text, "application/toml", ask ? null : handle);
        if (!saved) return false;
        handle = saved.handle;
        savedAs = written;
        app.emit("saved");
        app.say(`Saved ${saved.name}`);
        // Opened from Recent, the design comes back with this setup.
        const others = Object.entries(app.state.files).filter(([n, t]) => !(/\.toml$/i.test(n) && SETUP.test(t)));
        keepRecent({ ...Object.fromEntries(others), [main.replace(/[^/]*$/, file)]: text }, { work: null });
        return true;
      } catch (error) {
        fail(error);
        return false;
      }
    },
    /** The folder of an imported design as a zip: the joints, the parts and the setup. */
    async exportDesign() {
      try {
        const { data } = await call("design_zip", { files: app.state.files });
        const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
        await save(`${fileName(app.state.design.name)}.zip`, bytes, "application/zip");
      } catch (error) {
        fail(error);
      }
    },
    /** A zip of the design files with the changed sizes written into them. */
    async exportChanged() {
      try {
        const { data } = await call("changed_parts", design());
        const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
        await save(`${fileName(app.state.design.name)} changed parts.zip`, bytes, "application/zip");
      } catch (error) {
        fail(error);
      }
    },
    /** The report of the test on the screen, as it was written when the test ran, with what the
     *  user adds: {title, notes, picture (a data: URL), against (n of a test)}. */
    async exportHtml({ title, notes = "", picture = null, against = null, one = false, print = false } = {}) {
      const { result, stale, params, tests, design: { name: designName } = {} } = app.state;
      if (!result) return;
      if (stale) {
        return fail(new Error("The results are out of date. Run the test again, then save the report."));
      }
      try {
        const loadcase = {};
        // Saved views and pinned notes go at the end of the report (notes.js).
        const extra = app.reportExtra ? await app.reportExtra() : "";
        const page = filled(one ? result.page : result.html, {
          by: app.state.loadcase?.report ?? {},
          why: app.state.loadcase?.why ?? {},
          title: title && title !== result.report.design ? title : null,
          day: new Date(),
          changed: changesBetween({ loadcase, params: {} }, { loadcase, params }),
          compared: comparison(tests.find((t) => t.n === against), result),
          picture,
          notes,
          changes: result.report.changes,
        }).replace("</body>", (end) => extra + end);
        if (notes !== app.state.remark) {
          app.state.remark = notes;
          keepRecent(app.state.files, { remark: notes, sample: app.state.sample });
        }
        if (print) return printPage(htmlPage(page));
        const saved = await save(`${nameWithTest(app.state, title || designName)} report${one ? " one page" : ""}.html`, htmlPage(page), "text/html");
        if (saved) app.say(`Saved ${saved.name}`);
      } catch (error) {
        fail(error);
      }
    },

    /** The result as data, as `beachmark run --json` writes it, with the pairs of parts that each
     *  change would push into each other where that was looked at. */
    async exportJson() {
      const { result, stale, design: drawn } = app.state;
      if (!result || stale) return;
      const changes = result.report.changes.map(({ edits, collides, ...change }) => ({ ...change, runs_into: collides ?? null }));
      try {
        const saved = await save(`${nameWithTest(app.state, drawn?.name)} results.json`,
          `${JSON.stringify({ ...result.report, changes }, null, 2)}\n`, "application/json");
        if (saved) app.say(`Saved ${saved.name}`);
      } catch (error) {
        fail(error);
      }
    },

    /** Save the film that `make(progress, signal)` gives as a Blob. */
    async exportFilm(make) {
      const job = begin("Making the film");
      const stop = (filming = new AbortController());
      // Nothing may move on or be changed meanwhile, or the film would show two states.
      const { playing } = app.clock;
      app.clock.set({ playing: false });
      app.emit("filming", (app.state.filming = true));
      let said = 0;
      const progress = (share) => {
        const percent = 5 * Math.floor(20 * share);
        if (percent !== said) job.say(`Making the film, ${(said = percent)}%`);
        tell({ share, words: "Making the film", left: null });
      };
      try {
        const film = await make(progress, stop.signal);
        if (stop.signal.aborted) return app.say("Film stopped");
        const kind = film.type.includes("mp4") ? "mp4" : "webm";
        await save(`${nameWithTest(app.state)}.${kind}`, film, film.type);
      } catch (error) {
        if (stop.signal.aborted) app.say("Film stopped");
        else fail(error);
      } finally {
        filming = null;
        tell(null);
        app.emit("filming", (app.state.filming = false));
        app.clock.set({ playing });
        job.end();
      }
    },
    cancelFilm: () => filming?.abort(),

    measure(body) {
      const solid = solids.get(body);
      if (!solid || !(solid.volume > 0)) return null;
      return { volume_mm3: solid.volume, com: solid.com, inertia_mm5: solid.inertia };
    },

    clock: {
      mode: "cycle", t: 0, life: 0, playing: false, speed: 1,
      set(change) {
        Object.assign(app.clock, change);
        app.emit("clock", change);
      },
    },
  };

  // Whoever hides or shows a part says so with this event.
  app.on("visibility", ({ body, visible }) => (visible ? app.state.hidden.delete(body) : app.state.hidden.add(body)));

  function play() {
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) app.clock.set({ playing: true });
  }

  /** Something under way. Only its own end() takes it off the screen again. */
  function begin(text) {
    const job = {
      text,
      say(now) {
        job.text = now;
        showBusy();
      },
      end() {
        if (jobs.delete(job)) showBusy();
      },
    };
    jobs.add(job);
    showBusy();
    return job;
  }

  function showBusy() {
    app.state.busy = [...jobs].at(-1)?.text ?? null;
    app.emit("busy", app.state.busy);
  }

  /** The line under the header says how much of the drawing is done, unless it is in use. */
  function drawingAt(share) {
    if (testing || filming) return;
    if (share !== null) tell({ share, words: "Drawing the parts", left: null });
    else if (app.progress) tell(null);
  }

  function tell(progress) {
    app.progress = app.state.progress = progress;
    app.emit("progress", progress);
  }

  /** Ask the server how far the test is, until it ends. */
  async function follows(job) {
    const from = performance.now();
    let left = null;
    let at = from;
    while (testing === job) {
      await new Promise((done) => setTimeout(done, 400));
      if (testing !== job) return;
      const answer = await call("progress", { job: job.id }).catch(() => null);
      if (testing !== job || !answer?.words) continue;
      const { share, words } = answer;
      if (!Number.isFinite(share)) {
        tell({ share: null, words, left: null }); // waiting for something that has no measure
        continue;
      }
      const now = performance.now();
      // A guess that would jump up only creeps up, by no more than it would have fallen.
      if (now - from >= 3000 && share >= 0.1) {
        const guess = ((now - from) * (1 - share)) / share / 1000;
        left = left === null ? guess : Math.min(guess, left + (now - at) / 1000);
      }
      at = now;
      tell({ share, words, left });
    }
  }

  function keepTest(result, tested) {
    const { tests } = app.state;
    const last = tests.at(-1);
    const n = (last?.n ?? 0) + 1;
    const changed = last ? changesBetween(last, tested) : [];
    tests.push({ n, at: Date.now(), result, ...tested, changed });
    if (tests.length > MOST_TESTS) tests.shift();
    app.state.against = last?.n ?? null;
  }

  const named = (path, { loadcase }) => fieldName(path, app.state.design, app.state.schema, loadcase);

  /** Two setups, each {loadcase, params, typed}, with {files, meshes} where the design may
   *  differ too. Files come first, then sizes, since a size can take drafted
   *  values along with it; those are not named, only what was set by hand. */
  function changesBetween(from, to) {
    const out = [];
    if (from.files && to.files) {
      const files = [designFiles(from.files), designFiles(to.files)];
      const [before, after] = same(...files) ? [] : files.map(importOf);
      if (before && after) {
        // The program wrote these files from the STEP file, and nobody knows them by name.
        const written = (all) => Object.fromEntries(Object.entries(all).filter(([name]) => !/\.(json|mesh)$/i.test(name)));
        if (!same(...files.map((all) => ordered(Object.entries(all).filter(([name]) => /\.(json|mesh)$/i.test(name)))))) {
          out.push(before.sha1 === after.sha1 && before.file === after.file ? `Parts or joints from ${after.file} changed` : `Updated from ${after.file}`);
        }
        files.forEach((all, i) => (files[i] = written(all)));
      }
      for (const [was, is, called] of [
        [...files, (name) => name],
        [meshKeys(from.meshes), meshKeys(to.meshes), (name) => `STL of ${nice(name)}`],
      ]) {
        for (const name of keysOf(was, is)) {
          const [a, b] = [own(was, name), own(is, name)];
          if (a !== b) out.push(`${called(name)}${a === undefined ? " added" : b === undefined ? " removed" : ""}`);
        }
      }
    }
    for (const part of keysOf(from.params, to.params)) {
      const sizes = [own(from.params, part), own(to.params, part)];
      for (const name of keysOf(...sizes)) {
        const key = `${part}.${name}`;
        const [a, b] = sizes.map((s) => own(s, name) ?? designed.get(key));
        if (a !== b) out.push(change(named(joinPath([part, name]), to), a, b));
      }
    }
    const typed = [...(from.typed ?? []), ...(to.typed ?? [])];
    const byHand = (path) => typed.some((t) => `${t}.`.startsWith(`${path}.`) || path.startsWith(`${t}.`));
    const walk = (a, b, keys) => {
      if (same(a, b)) return;
      // What experiments found is one change, however many figures it holds.
      if (keys[0] === "pair") return out.push("What you found by experiment");
      const given = [a, b].filter((x) => x !== undefined);
      if (given.every((x) => Array.isArray(x) && x.every(isTable))) {
        const [was = [], is = []] = [a, b];
        if (was.length === is.length) return was.forEach((x, i) => walk(x, is[i], [...keys, String(i)]));
        const what = cap(nice(keys.at(-1)));
        const missing = (list, other) => list.filter((x) => !other.some((y) => same(x, y)));
        for (const x of missing(was, is)) out.push(`${what} '${x.name ?? was.indexOf(x) + 1}' removed`);
        for (const x of missing(is, was)) out.push(`${what} '${x.name ?? is.indexOf(x) + 1}' added`);
      } else if (given.every(isTable)) {
        for (const key of keysOf(a, b)) walk(own(a, key), own(b, key), [...keys, key]);
      } else {
        const path = joinPath(keys);
        if (!byHand(path)) return;
        // A direction of gravity is a letter, not three numbers.
        const said = (v) => (v === undefined || !/^gravity(\.direction)?$/.test(path) ? v
          : gravitySummary(path === "gravity" ? v : { direction: v }));
        out.push(change(named(path, to), said(a), said(b)));
      }
    };
    walk(from.loadcase, to.loadcase, []);
    return out;
  }

  function putEdits(places) {
    const next = structuredClone(app.state.loadcase);
    for (const { path, part, param, value } of places) {
      if (path) {
        put(next, path, value);
        app.state.typed.add(joinPath(path));
      } else setSize(part, param, value);
    }
    app.state.loadcase = next;
    judge();
    changed ||= places.some((p) => p.part); // parts still to be read stay to be read
  }

  function fail(error, during = "file") {
    app.state.error = error.message;
    app.state.errorIn = during;
    app.state.again = Boolean(error.again);
    app.state.problems = error.problems ?? [];
    // A mistake in the page's own code, and not something the user can put right.
    if (error instanceof ReferenceError || (error instanceof TypeError && !/fetch|network/i.test(error.message))) {
      app.emit("fault", error);
    }
    if (error.field) app.state.refused = { ...error.field, message: error.message };
    app.emit("error", error);
  }

  /** A design and setup, known by what is in them: two that say the same give the same text,
   *  however they were arrived at. A result belongs to the one it was tested with. */
  function contentOf({ files, meshes, main, params, loadcase: setup }) {
    const { why, report, ...loadcase } = setup ?? {};
    const sizes = {};
    for (const [part, of] of Object.entries(params)) {
      for (const [name, value] of Object.entries(of)) {
        if (value !== designed.get(`${part}.${name}`)) (sizes[part] ??= {})[name] = value;
      }
    }
    return ordered({ files: designFiles(files), meshes: meshKeys(meshes), main, sizes, loadcase });
  }

  /** The one rule for what is out of date: the result shown is of another design or setup. */
  const outdated = () => Boolean(app.state.result) && madeFrom.get(app.state.result) !== contentOf(app.state);

  /** Something was changed. */
  function judge() {
    edits += 1;
    const now = outdated();
    if (now === app.state.stale) return;
    app.state.stale = now;
    app.emit("result", { stale: now });
  }

  /** What can be set, and the test that belongs to it. The load case is replaced, never changed. */
  function moment() {
    const { files, meshes, loadcase, params, typed, names, result, before } = app.state;
    return { files, meshes, loadcase, params, typed: new Set(typed), names, result, before };
  }

  /** Keep how things are before a change of `what`. Quick changes of one thing are one step.
   *  `setup` is false for what leaves the setup as it is. */
  function remember(what, label, setup = true) {
    const now = Date.now();
    if (what === null || what !== history.last || now - history.at > 1200) {
      history.past.push({ ...moment(), label });
      if (history.past.length > 200) history.past.shift();
    }
    Object.assign(history, { last: what, at: now });
    history.future.length = 0;
    if (setup) touched();
    app.emit("history");
  }

  function forget() {
    history.past.length = history.future.length = 0;
    history.last = null;
    app.emit("history");
  }

  /** Go `count` steps back or forward. */
  function travel(from, to, count = 1) {
    if (!from.length || testing) return;
    const name = stepName(from, from.length - Math.min(count, from.length));
    let now = moment();
    for (let i = 0; i < count && from.length; i++) {
      const { label, prefix, applied, ran: tried, ...setup } = from.pop();
      to.push({ ...now, label, prefix, applied, ran: tried });
      now = setup;
    }
    history.last = null;
    const before = setupText();
    restore(now);
    if (setupText() !== before) touched();
    app.say(`${from === history.past ? "Undone" : "Redone"}: ${name}`);
  }

  /** What the step at `index` of the undo or redo steps does, in words. */
  function stepName(steps, index) {
    const step = steps[index];
    if (step.label) return step.label;
    const other = steps[index + 1] ?? moment();
    // A step back holds what was before it, a step forward what comes after.
    const [first, ...more] = steps === history.past ? changesBetween(step, other) : changesBetween(other, step);
    if (!first) return "the last change";
    return `${step.prefix ?? ""}${first}${more.length ? `, and ${more.length} more` : ""}`;
  }

  function restore(then) {
    const now = moment();
    const was = app.state.stale;
    edits += 1;
    Object.assign(app.state, then, { typed: new Set(then.typed), error: null, refused: null, problems: [] });
    app.state.stale = outdated();
    // The joints of an imported design are in its files.
    if (!same(now.params, then.params) || (then.files && then.files !== now.files)) changed = true;
    app.emit("loadcase");
    if (now.names !== app.state.names) {
      app.emit("names");
      keepNames();
    }
    if (now.result !== then.result || was !== app.state.stale) app.emit("result", { stale: app.state.stale });
    app.emit("history");
    if (changed) readSoon();
    if (now.meshes !== app.state.meshes) drawing = draw(app.state.design, true);
    preview();
  }

  function setSize(body, name, text) {
    const params = { ...app.state.params };
    const sizes = { ...own(params, body) };
    if (text === undefined) delete sizes[name];
    else sizes[name] = text;
    delete params[body];
    app.state.params = Object.keys(sizes).length ? { ...params, [body]: sizes } : params;
  }

  /** Remember what under `keys` was set by hand, so that it no longer follows the parts. */
  function markTyped(before, after, keys) {
    for (const path of differing(at(before, keys), at(after, keys), keys)) app.state.typed.add(path);
  }

  function design() {
    const { files, main, params } = app.state;
    return { files, main, params };
  }

  /** What the drawn parts measure. The server takes from it what the design does not say: the
   *  mass, or for a part whose mass is given where that mass sits. */
  function masses() {
    const out = {};
    for (const body of app.state.design.bodies) {
      const whole = meshOf(body) ? solids.get(body.name)?.watertight : body.shape_complete !== false;
      const measured = whole && app.measure(body.name);
      if (measured) out[body.name] = measured;
    }
    return out;
  }

  /** The design read and drawn with the sizes on screen. One read at a time. */
  function read() {
    reading ??= (async () => {
      try {
        while (changed) {
          changed = false;
          try {
            await reopen();
          } catch (error) {
            // A size changed while this read ran may have put it right.
            const newer = changed;
            changed = true;
            if (!newer) throw error;
          }
        }
        await drawing;
      } finally {
        reading = null;
      }
    })();
    return reading;
  }
  const readSoon = later(() => changed && read().catch((error) => fail(error, "motion")), 90);

  /** Read the same files again with the sizes changed in the app. */
  async function reopen() {
    const of = shown;
    const step = history.past.at(-1);
    const answer = await call("open", design()).catch((error) => {
      if (of === shown) throw error;
    });
    if (of !== shown) return; // another design has been opened since
    // A step made or taken back meanwhile has other sizes, and `read` asks again for those. While
    // one size is dragged it is all one step, and each answer brings the model closer.
    if (changed && step !== history.past.at(-1)) return;
    const { state } = app;
    const draft = answer.draft ?? {};
    const loadcase = follow(state.loadcase, state.draft, draft, state.typed);
    const followed = !same(loadcase, state.loadcase);
    Object.assign(state, {
      design: answer.design, schema: answer.schema, draft, loadcase,
      asks: quoted(answer.asks), notes: quoted(answer.draft_notes),
      error: null, refused: null, problems: answer.problems ?? [],
    });
    judge(); // the drawn values have followed the parts
    await (drawing = draw(answer.design, true));
    app.emit("design", { fresh: false });
    if (followed) app.emit("loadcase");
    preview();
    const lost = answer.design.bodies.find((b) => drawable.has(b.name) && !solids.has(b.name));
    if (!lost) return;
    const error = new Error(`The part ${nice(lost.name)} cannot be drawn with these sizes.`);
    throw Object.assign(error, { field: { part: lost.name } });
  }

  const meshOf = (body, meshes = app.state.meshes) =>
    own(meshes, stem(body.part ?? "")) ?? own(meshes, body.name.toLowerCase());

  /** The STL files to draw from. One that does not look like the part it is named after is asked
   *  about first. */
  async function toDraw(list, job) {
    await ready();
    const asked = [];
    for (const [name, mesh] of list) {
      const body = app.state.design.bodies.find((b) => meshOf(b, { [name]: true }));
      const why = doubts(solids.get(body.name), fromMesh(mesh.positions, mesh.index));
      if (why.length) asked.push({ file: name, name: body.name, why });
    }
    if (!asked.length || !app.askSwap) return list;
    job.end(); // nothing is under way while the question stands
    if (await app.askSwap(asked)) return list;
    app.say(`${asked.map((a) => cap(nice(a.name))).join(", ")} ${asked.length > 1 ? "stay" : "stays"} as drawn`);
    return list.filter(([name]) => !asked.some((a) => a.file === name));
  }

  /** Names of STL files that show no part of this design. */
  function strangers(meshes) {
    const { bodies } = app.state.design;
    return Object.keys(meshes).filter((name) => !bodies.some((b) => meshOf(b, { [name]: true })));
  }

  /** Build every part whose shape is new. */
  async function draw(design, changed) {
    await ready();
    for (const [at, body] of design.bodies.entries()) {
      if (app.state.design !== design) return; // a newer read draws the parts
      const mesh = meshOf(body);
      const key = mesh ? mesh.key : JSON.stringify(body.shape);
      if (drawn.get(body.name) === key) continue;
      drawn.set(body.name, key);
      try {
        if (mesh) solids.set(body.name, fromMesh(mesh.positions, mesh.index));
        else if (body.shape) solids.set(body.name, build(body.shape));
        else solids.delete(body.name);
        // A shape that a size has shrunk to nothing counts as not drawn.
        if (solids.get(body.name)?.volume > 0) drawable.add(body.name);
        else if (!mesh && drawable.has(body.name)) solids.delete(body.name);
      } catch (error) {
        solids.delete(body.name);
        body.shape_gaps = [...(body.shape_gaps ?? []), { what: error.message, effect: "the part is not drawn" }];
      }
      if (!changed) {
        drawingAt((at + 1) / design.bodies.length);
        await new Promise(requestAnimationFrame); // so that the page stays alive
      }
    }
    drawingAt(null);
    app.emit("solids", { changed });
    fit();
  }

  /** Look for parts that run into each other at four moments of the cycle. */
  const fit = later(() => {
    const { design, result, stale } = app.state;
    const motion = (!stale && result?.motion) || design.motion;
    const parts = design.bodies
      .filter((body) => body.shape && solids.has(body.name))
      .map((body) => placed(body, motion));
    let found = [];
    try {
      found = overlaps(parts, { skip: touching(design) });
    } catch {
      return; // a drawing aid only
    }
    app.state.overlaps = found.filter((pair) => counts(pair, (name) => solids.get(name)?.volume));
    app.emit("overlaps", app.state.overlaps);
  }, 400);

  /**
   * Find, for each suggested change of a part, the pairs that would run into each other and
   * do not now, and put them in `change.collides`. One pair at a time, with a rest between,
   * and given up as soon as anything changes. Nothing on screen is touched.
   */
  async function collisions(result) {
    const changes = result.report.changes.filter((change) => change.edits?.some((e) => e.part));
    if (!changes.length) return;
    // What was found for the same change before is said until it has been looked at again.
    const keyOf = (change) => JSON.stringify([app.state.design?.name, change.edits]);
    for (const change of changes) change.earlier = clashed.get(keyOf(change));
    if (changes.some((change) => change.earlier)) app.emit("changes");
    const asked = `${opened} ${ran} ${edits}`;
    const rest = async (answer) => {
      const value = await answer;
      await new Promise((done) => setTimeout(done, 30));
      if (asked !== `${opened} ${ran} ${edits}` || app.state.result !== result || app.state.stale) throw new Error("changed");
      return value;
    };
    try {
      await rest(drawing);
      const { design: now, loadcase } = app.state;
      const files = design();
      const moved = async (of) =>
        (await rest(call("move", { ...of, loadcase, drive: loadcase.drive }))).motion;
      const before = await moved(files);
      for (const change of changes) {
        const sizes = {};
        for (const { part, param, value } of change.edits) if (part) (sizes[part] ??= {})[param] = value;
        const wanted = { ...files, params: withSizes(files.params, sizes) };
        const next = (await rest(call("open", wanted))).design;
        const after = await moved(wanted);
        const volumes = new Map([...solids].map(([name, solid]) => [name, solid.volume]));
        const differs = new Set(); // the parts with another shape, or other places
        for (const body of next.bodies) {
          const old = now.bodies.find((b) => b.name === body.name);
          const shaped = JSON.stringify(body.shape) !== JSON.stringify(old?.shape);
          if (shaped && body.shape && !meshOf(body)) volumes.set(body.name, (await rest(build(body.shape))).volume);
          if (shaped || (old && !same(placed(body, after).poses, placed(old, before).poses))) differs.add(body.name);
        }
        const drawnNow = now.bodies.filter((b) => b.shape && solids.has(b.name));
        const parts = next.bodies.filter((b) => b.shape && volumes.get(b.name) > 0 && drawnNow.some((d) => d.name === b.name));
        const skip = touching(next);
        const found = [];
        for (const [i, one] of parts.entries()) {
          for (const other of parts.slice(i + 1)) {
            const pair = [one.name, other.name];
            if (!pair.some((name) => differs.has(name)) || skip(...pair)) continue;
            const [hit] = overlaps([placed(one, after), placed(other, after)]);
            await rest();
            if (!hit || !counts(hit, (name) => volumes.get(name))) continue;
            const [was] = overlaps(pair.map((name) => placed(drawnNow.find((b) => b.name === name), before)));
            await rest();
            if (!was || !counts(was, (name) => solids.get(name)?.volume)) found.push(pair);
          }
        }
        change.collides = found;
        if (found.length) clashed.set(keyOf(change), found);
        else clashed.delete(keyOf(change));
        app.emit("changes");
      }
    } catch {
      // Given up, or a change that cannot be read or built: nothing is said about it.
    }
  }

  function keepRecent(files = app.state.files, more) {
    const { design: { name }, main } = app.state;
    return recent.remember(name, main, files, more);
  }

  /** Own names are kept beside the design, and leave the files and the work that are kept as they are. */
  async function keepNames() {
    const { design: { name }, main, files, names, sample } = app.state;
    const entry = await recent.find(name, main);
    recent.remember(name, main, entry?.files ?? files, { names, sample });
  }

  const keepSoon = later(() => app.keepWork(), 1000);

  /** A change was made: it is to be kept, and what was kept before is no longer offered. */
  function touched() {
    unkept = true;
    keepSoon();
    if (app.state.kept) {
      app.state.kept = null;
      app.emit("kept");
    }
  }

  /** After a design is opened: the work kept for it is put back, or offered. */
  async function comeBack(restored) {
    const of = shown;
    const { design: { name }, main } = app.state;
    const { work, remark = "", names = {} } = (await recent.find(name, main)) ?? {};
    if (of !== shown) return;
    Object.assign(app.state, { remark, names });
    app.emit("names");
    if (!work) return;
    const setup = { loadcase: work.loadcase, params: work.params, typed: new Set(work.typed) };
    if (same(setup.loadcase, app.state.loadcase) && same(setup.params, app.state.params)) return;
    const { loadcase, params, typed } = moment();
    if (restored) {
      app.state.view.samples = work.samples ?? app.state.view.samples;
      app.emit("view", app.state.view);
      goTo(setup);
    }
    app.state.kept = { at: work.at, restored, setup: restored ? { loadcase, params, typed } : setup };
    app.emit("kept");
  }

  /** Another setup, without the results of this one. */
  const goTo = ({ loadcase, params, typed }) =>
    restore({ loadcase, params, typed, result: null, before: null });

  /** Show the mechanism moving before any test, at a stand-in speed while there is none. */
  const preview = later(async () => {
    const { drive = {} } = app.state.loadcase;
    if (!drive.joint || (app.state.result && !app.state.stale)) return;
    const { joint, speed, sweep, stroke_time } = drive;
    const known = Boolean(speed || (sweep && stroke_time));
    const asked = known ? { joint, speed, sweep, stroke_time } : standIn(joint);
    if (!asked) return;
    const turn = opened;
    const newest = ++previewed;
    try {
      const { motion } = await call("move", { ...design(), loadcase: app.state.loadcase, drive: asked });
      if (turn !== opened || newest !== previewed) return;
      if (app.state.result && !app.state.stale) return; // an undo has put the tested motion back
      const first = !app.state.design.motion;
      app.state.design.motion = motion;
      app.state.standIn = !known;
      app.emit("motion", motion);
      if (first) play();
    } catch (error) {
      if (turn !== opened || newest !== previewed || !known) return; // a stand-in need not suit every mechanism
      app.emit("motion", null);
      app.state.errorIn = "motion";
      app.emit("error", error);
    }
  }, 160);

  function standIn(name) {
    const joint = app.state.design.joints.find((j) => j.name === name);
    const turns = joint?.kind === "revolute";
    if (joint?.limit) {
      const unit = turns ? "deg" : "mm";
      return { joint: name, sweep: joint.limit.map((x) => `${x} ${unit}`), stroke_time: "4 s" };
    }
    return turns ? { joint: name, speed: "15 rpm" } : null;
  }

  return app;
}

const escaped = (text) => String(text).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
const unescaped = (text) => text.replace(/&(amp|lt|gt|quot|#x27);/g,
  (_, name) => ({ amp: "&", lt: "<", gt: ">", quot: '"', "#x27": "'" })[name]);

/** Who the report is by, as rows of its title block: the keys of [report] that were typed. */
export const BY = [["project", "Project"], ["author", "Author"], ["date", "Date of issue"],
  ["revision", "Revision"], ["checked_by", "Checked by"]];
const byRows = (by) => BY.filter(([key]) => by[key]).map(([key, label]) => titleRow(label, by[key])).join("");

/** The browser's own printing, of the page alone, from a frame that nobody sees. */
function printPage(page) {
  document.querySelector("iframe.to-print")?.remove();
  const frame = document.createElement("iframe");
  frame.className = "to-print";
  frame.setAttribute("aria-hidden", "true");
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  frame.addEventListener("load", () => {
    for (const fold of frame.contentDocument.querySelectorAll("details")) fold.open = true;
    frame.contentWindow.print();
  });
  frame.srcdoc = page;
  document.body.append(frame);
}

const titleRow = (label, text) => `<tr><th scope="row">${label}</th><td colspan="3">${escaped(text)}</td></tr>`;

/** The report with its marks filled. Everything that was typed or named is escaped. */
export function filled(html, { title, day, changed, compared, picture, notes, changes = [], by, why }) {
  const places = {
    date: titleRow("Date", day.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })),
    changed: (changed.length ? titleRow("Changed from the design", changed.join("; ")) : "") +
      (compared ? titleRow("Compared with", compared) : ""),
    picture: picture ? `<p><img src="${escaped(picture)}" alt="The mechanism, painted by reserve" style="width:100%"></p>` : "",
    notes: notes.trim() ? `<p style="white-space:pre-wrap">${escaped(notes.trim())}</p>` : "",
  };
  let page = html.replace(/<!--(date|changed|picture|notes)-->/g, (_, mark) => places[mark])
    .replace("<!--clashes-->", "")
    .replace(/<!--clash (\d+)-->/g, (_, n) => {
      const said = clashOf(changes[n]);
      return said && `<strong>${escaped(said)}</strong> `;
    });
  if (by) page = page.replace(/<!--by-->.*?<!--\/by-->/s, () => byRows(by));
  if (why) {
    page = page.replace(/<span data-why="([^"]*)">.*?<\/span>(?=<\/div>)/gs, (all, key) => {
      const given = why[unescaped(key)];
      return `<span data-why="${key}">${given ? escaped(given) : `<span class="quiet">no reason given</span>`}</span>`;
    });
  }
  if (!title) return page;
  return page.replace(/<h1>[^<]*<\/h1>/, () => `<h1>${escaped(title)}</h1>`)
    .replace(/<title>[^<]*<\/title>/, () => `<title>${escaped(title)}: what breaks first</title>`);
}

/** What is known of the parts that a suggested change would push into each other, as a sentence.
 *  Only a change of a size can do that. */
export function clashOf(change) {
  const drawn = change?.edits?.some((e) => e.part);
  // A length that the app cannot put into a part was not looked at either.
  if (!drawn && change?.unit !== "mm") return "";
  const found = change.collides ?? change.earlier;
  if (!found) return "Nobody looked whether parts would run into each other.";
  const pairs = found.map(([a, b]) => `${nice(a)} and ${nice(b)}`);
  return pairs.length ? `${cap(listed(pairs))} would run into each other.` : "";
}

/** An older test beside this result, in a line. */
function comparison(test, result) {
  if (!test || test.result === result) return null;
  const said = ({ report }) => {
    const [first] = report.ranking;
    const share = percent(1 - report.survive_share);
    return `${share} fail within the wanted life${first ? `, ${first.name} at ${times(first.reserve.median)}` : ""}`;
  };
  return `Test ${test.n}: ${said(test.result)}. Now: ${said(result)}.`;
}

const listed = (names) =>
  names.length > 3 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ");

const worded = (value) => (Array.isArray(value) ? value.join(" to ") : String(value));
function change(path, a, b) {
  if (b === undefined) return `${path} removed`;
  // One unit is written once: "60 → 90 rpm".
  const [was, is] = [a, b].map((v) => /^(-?[\d.]+) (\D+)$/.exec(v));
  if (was && is && was[2] === is[2]) return `${path} ${was[1]} → ${is[1]} ${is[2]}`;
  return a === undefined ? `${path} set to ${worded(b)}` : `${path} ${worded(a)} → ${worded(b)}`;
}

/** What `object` itself holds under `key`: a part may be called "constructor". */
const own = (object, key) => (object != null && Object.hasOwn(object, key) ? object[key] : undefined);
const at = (object, keys) => keys.reduce(own, object);
const give = (object, key, value) =>
  Object.defineProperty(object, key, { value, writable: true, enumerable: true, configurable: true });

// The keys of [drive] that a chosen motor writes.
const MOTOR_KEYS = ["motor", "motor_source", "motor_torque", "motor_speed", "motor_travel",
  "continuous_share", "gearbox_steady", "gearbox_peak"];
const FROM_MOTOR = MOTOR_KEYS.slice(2).map((key) => `drive.${key}`);

function put(object, path, value) {
  const [key, ...rest] = path;
  if (!rest.length) {
    if (value !== undefined) give(object, key, value);
    else if (Array.isArray(object)) object.splice(Number(key), 1);
    else delete object[key];
    return;
  }
  if (own(object, key) === undefined) give(object, key, /^\d+$/.test(rest[0]) ? [] : {});
  put(object[key], rest, value);
  if (value === undefined && !Array.isArray(object) && isEmpty(object[key])) delete object[key];
}

/** The files that make the design. A setup file is left out: what it says is in the load case. */
const designFiles = (files) =>
  Object.fromEntries(Object.entries(files).filter(([n, t]) => !(/\.toml$/i.test(n) && SETUP.test(t))));
/** What the main file of a design read from a STEP file says of that file: {file, sha1}, or null. */
function importOf(files) {
  for (const [name, text] of Object.entries(files)) {
    if (!/\.json$/i.test(name)) continue;
    try {
      const { imported } = JSON.parse(text);
      if (imported?.file) return imported;
    } catch {
      // Another kind of file.
    }
  }
  return null;
}
const meshKeys = (meshes) => Object.fromEntries(Object.entries(meshes ?? {}).map(([name, m]) => [name, m.key]));
/** As text, with the keys of every table in one order. */
const ordered = (value) =>
  JSON.stringify(value, (_, v) => (isTable(v) ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1))) : v));

const isEmpty = (x) => typeof x === "object" && x !== null && !Object.keys(x).length;
const isTable = (x) => typeof x === "object" && x !== null && !Array.isArray(x);
const keysOf = (...tables) => new Set(tables.flatMap((t) => Object.keys(t ?? {})));
const same = (a, b) =>
  isTable(a) && isTable(b)
    ? [...keysOf(a, b)].every((key) => same(own(a, key), own(b, key)))
    : JSON.stringify(a) === JSON.stringify(b);

/** The paths of the values that differ between `a` and `b`. */
function differing(a, b, keys) {
  if ((isTable(a) || isTable(b)) && [a, b].every((x) => x === undefined || isTable(x))) {
    return [...keysOf(a, b)].flatMap((key) => differing(own(a, key), own(b, key), [...keys, key]));
  }
  return same(a, b) ? [] : [joinPath(keys)];
}

/**
 * The load case after the parts were read again: a value still as it was drafted, and not
 * typed, takes the new draft. Everything else stays.
 */
function follow(now, before, after, typed, keys = []) {
  const path = joinPath(keys);
  if (typed.has(path)) return now;
  const values = [now, before, after];
  const tables = values.some(isTable) && values.every((x) => x === undefined || isTable(x));
  if (!tables) return same(now, before) ? after : now;
  // A table that was taken out, or given another kind, is left as it is.
  if (now === undefined && (before !== undefined || [...typed].some((p) => p.startsWith(`${path}.`)))) return now;
  if (now?.type !== undefined && after?.type !== undefined && now.type !== after.type) return now;
  const out = {};
  for (const key of keysOf(now, after)) {
    const value = follow(own(now, key), own(before, key), own(after, key), typed, [...keys, key]);
    if (value !== undefined) give(out, key, value);
  }
  return Object.keys(out).length || now !== undefined ? out : undefined;
}

/** Which of the files `names` could not be read at all, and why, as the server's gaps tell it. */
function unreadable(gaps, names) {
  for (const name of names.map((n) => n.split("/").pop())) {
    for (const { where, reason } of gaps) {
      if (reason.startsWith(`${name}:`)) {
        const why = reason.slice(name.length + 1).trim().replace(/^(\d+): /, "line $1, ");
        return `${name} could not be read: ${why}.`;
      }
      if (reason === "not a part file" && where.endsWith(name)) return `${name} could not be read: ${reason}.`;
    }
  }
  return null;
}

const stem = (name) => name.split(/[\\/]/).pop().replace(/\.(part|asm|stl|txt)\b/gi, "").toLowerCase();

function entries(list) {
  if (list instanceof FileList || Array.isArray(list)) {
    return [...list].map((f) => [f.webkitRelativePath || f.name, f]);
  }
  return Object.entries(list);
}

/** A file that the program was started with, as if it had been dropped here. */
function fileOf({ name, data }) {
  return new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], name);
}

async function base64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(text);
}

async function readStl(file) {
  const bytes = await file.arrayBuffer();
  let positions;
  try {
    positions = new T.STLLoader().parse(bytes).getAttribute("position").array;
    if (!positions.length || !positions.every(Number.isFinite)) throw new Error("empty");
  } catch {
    throw new Error(`${file.name} holds no shape that can be read. Nothing was changed.`);
  }
  return {
    positions,
    index: Uint32Array.from({ length: positions.length / 3 }, (_, i) => i),
    key: `mesh ${file.name} ${bytes.byteLength} ${sum(new Uint8Array(bytes))}`,
  };
}

/** A number that changes when the bytes do. */
function sum(bytes) {
  let h = 2166136261;
  for (const b of bytes) h = Math.imul(h ^ b, 16777619);
  return h >>> 0;
}

/** A body with its shape and where it is at four moments of `motion`. */
function placed(body, motion) {
  const track = motion?.bodies[body.name];
  const at = (share) => Math.floor(share * track.pos.length);
  const poses = track
    ? [0, 0.25, 0.5, 0.75].map((s) => ({ pos: track.pos[at(s)], quat: track.quat[at(s)] }))
    : [body.placement];
  return { name: body.name, tree: body.shape, poses };
}

/** Which pairs touch by design: teeth of gears that run together, and parts fixed to each other. */
function touching(design) {
  const pair = (a, b) => [a, b].sort().join(" ");
  const pairs = new Set([
    ...design.meshes.map((m) => pair(m.part_a, m.part_b)),
    ...design.joints.filter((j) => j.kind === "fixed").map((j) => pair(j.parent, j.child)),
  ]);
  return (a, b) => pairs.has(pair(a, b));
}

/** Whether an overlap is more than the sliver that two faces in contact give. */
const counts = ({ a, b, volume }, size) => volume > Math.max(1, 0.005 * Math.min(size(a) ?? 0, size(b) ?? 0));

/** `params` with the sizes of `more` on top. */
const withSizes = (params, more) =>
  Object.fromEntries([
    ...Object.entries(params),
    ...Object.entries(more).map(([use, sizes]) => [use, { ...own(params, use), ...sizes }]),
  ]);

const quoted = (list) => (list ?? []).map((item) => ({ ...item, path: quotePath(item.path),
  // A copy is called "shaft 1" everywhere, and "shaft[0]" only in the files.
  ...(item.question && { question: nice(item.question) }), ...(item.why && { why: item.why.replace(/\w+\[\d+\]/g, nice) }) }));

/** Write to the file of before if there is one, else ask where. Gives {name, handle}, or null
 *  if the box was closed. */
async function save(name, text, type, into = null) {
  const blob = new Blob([text], { type });
  if (globalThis.showSaveFilePicker) {
    try {
      const file = into ?? (await globalThis.showSaveFilePicker({ suggestedName: name }));
      const out = await file.createWritable();
      await out.write(blob);
      await out.close();
      return { name: file.name ?? name, handle: file };
    } catch (error) {
      if (error.name === "AbortError") return null; // the box was closed
      // The box is refused once the click is long past, and the link below still saves.
      if (error.name !== "SecurityError" && error.name !== "NotAllowedError") throw error;
    }
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  return { name, handle: null };
}
