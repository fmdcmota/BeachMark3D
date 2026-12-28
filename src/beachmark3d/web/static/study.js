// The Study workspace: one value over a range with a curve for each failure, the value that meets
// a goal, a map of two values at once, and one part in each of the materials. Each point is one
// request, so the points appear as they are worked out and Stop takes effect at once. What the
// points say is worked out by the program (sweep.py), which the command line uses too; this file
// draws it.
//
// mount(root, app, {chart}) puts the answer and the settings into `root` and the chart into `chart`,
// and provides the commands of the Study tab. Choosing a point changes nothing: the model shows the
// size there where it can, and "Use this value" puts it into the design.

import { post } from "./api.js";
import { driveOf, plan } from "./clash.js";
import { copyText } from "./clipboard.js";
import { csvBlob, csvOf } from "./csv.js";
import { shownNumber, siText, typedUnit } from "./inch.js";
import { provideTargets } from "./targets.js";
import { morph } from "./dom.js";
import { build, fromMesh, ready } from "./solid.js";
import { esc, nice } from "./text.js";
import { barsDrawing, mapDrawing, sweepDrawing, valueText } from "./study-chart.js";
import { besideTest, follow } from "./study-now.js";

const SIZES = "Sizes of the parts";
const NAMES = { sweep: "Sweep", best: "Best value", map: "Two at once", materials: "Materials" };
const RUN = { sweep: "Sweep", best: "Find it", map: "Draw the map", materials: "Try them" };
const CAPTION = "Typical values. The spread is not shown: run a test at the value you choose.";
const NOBODY = "Nobody looked whether parts run into each other at these values.";
const DEEP = 0.5; // mm: deeper than this a test says the machine will not work (clashes.py)

const states = new WeakMap(); // app -> what was asked and found, kept when the pane is rebuilt

const fresh = () => ({
  mode: "sweep", variables: [], problem: "", of: null, // of: the design that `variables` are of
  form: { key: "", from: "", to: "", points: 9, up: "", from2: "", to2: "", want: "smallest", goal: "1.5", only: "" },
  done: {}, // mode -> {variable, up, part, points, read, sig, total, xs, ys, search, range, chosen}
  running: null, cursor: null, adopt: 0, asTable: false,
  part: "", // whose material is tried
  made: new Map(), // the drawn solids and weights of each set of sizes, for one design
});

async function call(action, payload) {
  const answer = await post(action, payload).catch(() => null);
  if (answer?.ok) return answer;
  throw new Error(answer?.error ?? "The program behind this page does not answer.");
}

export function mount(root, app, { chart }) {
  const s = states.get(app) ?? fresh();
  states.set(app, s);
  // The rules that follow the room given are about what is inside, so each pane gets one child.
  root.classList.add("study", "st-side");
  root.innerHTML = `<div class="pane-head"><h2 class="grow">Study</h2></div>
    <div class="scroll"><div class="st-head"></div><div class="st-form"></div><div class="st-table"></div></div>`;
  const [head, form, table] = root.lastChild.children;
  chart.classList.add("study", "st-apart");
  chart.innerHTML = `<div class="pane-head"><h2>Sweep</h2><span class="st-sub quiet clip grow"></span></div>
    <div class="st-plot"><div class="st-chart" tabindex="0" role="group"><div class="st-draw"></div><div class="st-read" hidden></div></div>
    <div class="st-full scroll" hidden></div>
    <p class="st-note"></p><p class="st-sr" aria-live="polite"></p></div>`;
  const sub = chart.querySelector(".st-sub");
  const plot = chart.lastElementChild;
  const [box, full, note, said] = plot.children;
  const [draw, readout] = box.children;

  const shown = () => s.done[s.mode];
  const variable = (key) => s.variables.find((v) => v.key === key);
  const bodies = () => app.state.design?.bodies ?? [];
  /** The parts that a material can be tried for, each once, with the bodies drawn from it. */
  function parts() {
    const found = new Map();
    for (const body of bodies()) {
      const key = body.part ?? body.name;
      if (!found.has(key)) found.set(key, []);
      found.get(key).push(body.name);
    }
    return [...found.values()].map((names) => ({
      name: names[0], names, words: names.length > 1 ? `${nice(names[0]).replace(/ \d+$/, "")}, all ${names.length}` : nice(names[0]),
    }));
  }
  const partOf = (name) => parts().find((p) => p.names.includes(name));
  const materialOf = (name) => app.state.loadcase?.part?.[name]?.material ?? bodies().find((b) => b.name === name)?.material;

  // ------------------------------------------------------------ what can be changed

  /** The setup and sizes without the values swept, to see whether results are still of them. */
  function signature(done) {
    const { loadcase, params, main } = app.state;
    const setup = structuredClone(loadcase);
    const sizes = structuredClone(params);
    for (const name of done.part?.names ?? []) {
      delete setup.part?.[name]?.material;
      if (setup.part?.[name] && !Object.keys(setup.part[name]).length) delete setup.part[name];
    }
    if (setup.part && !Object.keys(setup.part).length) delete setup.part;
    for (const v of [done.variable, done.up].filter(Boolean)) {
      const [a, ...rest] = v.key.split(".");
      if (v.group === SIZES) {
        delete sizes[a]?.[rest.join(".")];
        if (sizes[a] && !Object.keys(sizes[a]).length) delete sizes[a];
      } else if (a === "load") delete setup.load?.[rest[0]]?.[rest[1]];
      else if (a === "joint" || a === "gear") delete setup[a]?.[rest[0]]?.[rest[1]];
      else delete setup[a]?.[rest[0]];
    }
    return JSON.stringify([main, setup, sizes]);
  }
  const outdated = (done) => Boolean(done && !s.running && done.sig !== signature(done));

  let asked = 0;
  async function list() {
    const { design, files, main, params, loadcase } = app.state;
    if (!design) {
      Object.assign(s, { variables: [], done: {}, of: null, problem: "", part: "" });
      return render();
    }
    if (s.of !== files) Object.assign(s, { done: {}, of: files, variables: [], form: { ...fresh().form }, part: "", made: new Map() });
    const turn = ++asked;
    try {
      const { variables } = await call("sweep_vars", { files, main, params, loadcase });
      if (turn !== asked) return;
      Object.assign(s, { variables, problem: "" });
      if (!variable(s.form.key)) choose(suggested());
      await catchUp();
      if (turn !== asked) return;
    } catch (error) {
      if (turn !== asked) return;
      s.problem = error.message;
    }
    render();
  }

  /** After a value has been taken over, "now" and what is said of it are of the new one. */
  async function catchUp() {
    for (const done of Object.values(s.done)) {
      const material = done.part && materialOf(done.part.name);
      if (s.running?.done === done || !follow(done, s.variables, material) || !done.points.length || outdated(done)) continue;
      done.read = await read(done);
    }
  }

  /** What to sweep if nobody has said: what the last test proposes to change, else the first size
   *  whose range the design states. */
  function suggested() {
    for (const change of app.state.result?.report.changes ?? []) {
      for (const { part, param, path } of change.edits ?? []) {
        const key = part ? `${part}.${param}` : path?.join(".");
        if (variable(key)) return key;
      }
    }
    const sizes = s.variables.filter((v) => v.group === SIZES);
    const wide = sizes.filter((v) => /\.(thick|thickness|face|width|length)$/.test(v.key));
    // A part that there are several of carries a share of the load each, so its size tells most.
    const likely = sizes.find((v) => v.stated) ?? wide.find((v) => /, all \d+$/.test(v.label)) ?? wide[0];
    return (likely ?? sizes[0] ?? s.variables[0])?.key ?? "";
  }

  function choose(key) {
    const v = variable(key);
    Object.assign(s.form, { key, from: v ? String(v.low) : "", to: v ? String(v.high) : "" });
    if (!variable(s.form.up) || s.form.up === key) {
      const others = s.variables.filter((o) => o.key !== key);
      chooseUp((others.find((o) => o.key === "drive.speed") ?? others.find((o) => o.group === "Loads") ?? others[0])?.key ?? "");
    }
  }
  function chooseUp(key) {
    const v = variable(key);
    Object.assign(s.form, { up: key, from2: v ? String(v.low) : "", to2: v ? String(v.high) : "" });
  }

  function setMode(mode) {
    if (mode === s.mode) return;
    s.mode = mode;
    s.cursor = null;
    s.problem = "";
    // A map is most often of load against speed.
    if (mode === "map" && !s.done.map) {
      const load = s.variables.find((v) => v.group === "Loads");
      const speed = variable("drive.speed");
      if (load && speed) {
        choose(load.key);
        chooseUp(speed.key);
      }
    }
    restore();
    render();
  }

  // ------------------------------------------------------------ working it out

  function range(from, to) {
    const [low, high] = [Number(from), Number(to)];
    if (!(from !== "" && to !== "" && Number.isFinite(low + high) && low < high)) {
      throw new Error("Give a first value and a larger last one.");
    }
    return [low, high];
  }

  /** `count` values from low to high with the present one among them, as sweep.py spaces them. */
  function spaced(low, high, count, now) {
    const values = Array.from({ length: count }, (_, i) => Number((low + ((high - low) * i) / (count - 1)).toPrecision(6)));
    if (!(now >= low && now <= high) || values.includes(now)) return values;
    let near = 0;
    values.forEach((x, i) => Math.abs(x - now) < Math.abs(values[near] - now) && (near = i));
    if (near > 0 && near < count - 1 && Math.abs(values[near] - now) < (0.25 * (high - low)) / (count - 1)) values[near] = now;
    else values.push(now);
    return values.sort((a, b) => a - b);
  }

  /** The ends first and then the halves between, so that the shape shows early. */
  function coarse(list) {
    const order = [0, list.length - 1];
    const spans = [[0, list.length - 1]];
    while (spans.length) {
      const [a, b] = spans.shift();
      if (b - a < 2) continue;
      const mid = Math.floor((a + b) / 2);
      order.push(mid);
      spans.push([a, mid], [mid, b]);
    }
    return order.map((i) => list[i]);
  }

  const sizesAt = (params, at, done) => {
    const out = structuredClone(params);
    for (const v of [done.variable, done.up].filter(Boolean)) {
      if (v.group !== SIZES || !(v.key in at)) continue;
      const [part, ...name] = v.key.split(".");
      (out[part] ??= {})[name.join(".")] = `${at[v.key]} ${v.unit}`;
    }
    return out;
  };

  const meshOf = (body) =>
    app.state.meshes[(body.part ?? "").toLowerCase().split(/[\\/]/).pop().replace(/\.(part|asm)(\.txt)?$/, "")]
    ?? app.state.meshes[body.name.toLowerCase()];

  /** The drawn solids of all parts with these sizes, and what they weigh, as a test weighs them. */
  async function weigh(params) {
    const { made } = s;
    const key = JSON.stringify(params);
    if (made.has(key)) return made.get(key);
    const { files, main } = app.state;
    let { bodies } = app.state.design;
    if (key !== JSON.stringify(app.state.params)) ({ bodies } = await call("sweep_shapes", { files, main, params }));
    await ready();
    const masses = {};
    const solids = new Map();
    for (const body of bodies) {
      const mesh = meshOf(body);
      if (!mesh && (!body.shape || body.shape_complete === false)) continue;
      const shape = mesh ? mesh.key : JSON.stringify(body.shape);
      if (!made.has(shape)) {
        let solid = null;
        try {
          solid = mesh ? fromMesh(mesh.positions, mesh.index) : build(body.shape);
        } catch {
          // a shape that cannot be drawn
        }
        made.set(shape, solid);
      }
      const solid = made.get(shape);
      if (!(solid?.volume > 0)) throw new Error(`The part ${nice(body.name)} cannot be drawn with these sizes.`);
      solids.set(body.name, solid);
      if (!mesh || solid.watertight) masses[body.name] = { volume_mm3: solid.volume, com: solid.com, inertia_mm5: solid.inertia };
    }
    const found = { bodies, solids, masses };
    made.set(key, found);
    return found;
  }

  // ------------------------------------------------------------ the model at a chosen size

  const redrawn = new Set(); // bodies that the model shows at another size than the design has
  let wanted = 0; // so that only the last thing asked for is drawn
  let moving = ""; // why the model cannot show the size that is looked at

  function restore() {
    wanted++;
    for (const name of redrawn) {
      const solid = app.solids?.get(name);
      if (solid) app.viewer?.setSolid(name, solid);
    }
    redrawn.clear();
    moving = "";
    subtitle();
  }

  /** Draw in the model the sizes at `values`, or as the design is where nothing there is a size. */
  async function look(values) {
    const done = shown();
    const sized = values && done && !outdated(done) && [done.variable, done.up].some((v) => v?.group === SIZES);
    if (!sized || app.state.workspace !== "study" || !app.viewer) return restore();
    const turn = ++wanted;
    let found;
    try {
      found = await weigh(sizesAt(app.state.params, values, done));
    } catch {
      return turn === wanted && restore();
    }
    if (turn !== wanted) return;
    // A size that moves parts cannot be shown by changing shapes alone.
    const places = new Map(bodies().map((b) => [b.name, JSON.stringify(b.placement)]));
    if (found.bodies.some((b) => places.get(b.name) !== JSON.stringify(b.placement))) {
      restore();
      moving = "Parts move with this size, so the model is not redrawn";
      return subtitle();
    }
    moving = "";
    for (const [name, solid] of found.solids) {
      const now = app.solids.get(name);
      if (!now) continue;
      const same = solid === now || (Math.abs(solid.volume - now.volume) <= 1e-6 * now.volume
        && JSON.stringify(solid.bounds) === JSON.stringify(now.bounds));
      if (!same) {
        app.viewer.setSolid(name, solid);
        redrawn.add(name);
      } else if (redrawn.delete(name)) app.viewer.setSolid(name, now);
    }
    subtitle(values);
  }

  /** The words in the head of the chart: what is swept, and what the model shows. */
  function subtitle(values) {
    const done = shown();
    let words = "";
    if (s.mode === "materials") words = done ? `${done.part.words}, ${done.points.length} of ${done.total} materials` : "";
    else if (done?.variable) {
      const span = (v, list) => `${v.label}, ${valueText(list[0], "")} to ${valueText(list.at(-1), v.unit)}`;
      words = done.up ? `${span(done.variable, done.xs)}, against ${span(done.up, done.ys)}` : span(done.variable, done.range);
    }
    const at = values ?? done?.chosen;
    if (redrawn.size && at) {
      const sizes = [done.variable, done.up].filter((v) => v?.group === SIZES && v.key in at).map((v) => valueText(at[v.key], v.unit));
      words = `${words}. The model shows ${sizes.join(", ")}`;
    } else if (moving) words = `${words}. ${moving}`;
    sub.textContent = words;
  }

  // ------------------------------------------------------------ whether parts run into each other

  /** The sizes at `values`, as words to remember a look by. */
  const placeKey = (done, values) => JSON.stringify(done.variable ? sizesAt(done.params, values ?? {}, done) : done.params);

  /** What the page's own search finds with these sizes: the pairs that a test would fail for. */
  async function search(done, values) {
    const sizes = done.variable ? sizesAt(done.params, values ?? {}, done) : done.params;
    let answer;
    if (JSON.stringify(sizes) === JSON.stringify(app.state.params)) answer = await app.clashes();
    else {
      const { files, main } = app.state;
      const loadcase = done.loadcase;
      const { design } = await call("open", { files, main, params: sizes });
      const drive = driveOf(design, loadcase);
      if (!drive) return { failed: true };
      const { solids } = await weigh(sizes);
      const { parts, pairs } = plan(design, solids);
      const { motion } = await call("move", { files, main, params: sizes, loadcase, drive, steps: 360 });
      for (const part of parts) part.track = motion.bodies[part.name];
      const found = await inWorker(parts, pairs, motion.drive.value);
      answer = { found, slow: found.slow };
    }
    if (!answer?.found) return { failed: true };
    // A pair that was not looked at is no answer that nothing hits.
    const late = answer.slow || answer.untested?.some((r) => r.why === "too_long");
    const hits = answer.found.filter((r) => r.kind !== "fixed" && r.depth_mm - r.fit_mm > DEEP);
    if (late && !hits.length) return { failed: true };
    return { pairs: [...new Set(hits.map((r) => `${nice(r.a)} and ${nice(r.b)}`))] };
  }

  /** The search of clash.js in one worker, a pair at a time. */
  function inWorker(parts, pairs, drive) {
    if (!pairs.length) return [];
    const worker = new Worker(new URL("./clash.js", import.meta.url), { type: "module" });
    const found = [];
    const waiting = [...pairs];
    return new Promise((yes, no) => {
      const next = () => (waiting.length ? worker.postMessage({ pair: waiting.shift() }) : yes(found));
      worker.onmessage = ({ data }) => {
        if (data.alive) return;
        if (!data.found) return no(new Error("the search failed"));
        found.push(...data.found);
        if (data.slow) found.slow = true;
        next();
      };
      worker.onerror = no;
      worker.postMessage({ parts, drive });
      next();
    }).finally(() => worker.terminate());
  }

  const lookAt = (done, values) => done.looks.get(placeKey(done, values));

  /** The values worth looking at, the recommended one first. For a map or a list of materials
   *  that changes no size, the parts as they are now stand for every value. */
  function toLook(done) {
    if (!done.read) return [];
    const sizes = [done.variable, done.up].filter((v) => v?.group === SIZES);
    if (!sizes.length) return [{}];
    const list = [];
    const best = recommendation(done);
    if (best !== null) list.push({ [done.variable.key]: best });
    if (done.chosen) list.push(done.chosen);
    if (done.up) {
      // Each size once, at the present value of the other side.
      for (const v of sizes) {
        const xs = v === done.variable ? done.xs : done.ys;
        list.push(...[v.now, xs[0], xs.at(-1), ...xs].map((x) => ({ [v.key]: x })));
      }
    } else {
      const xs = done.points.filter((p) => !p.gap).map((p) => p.at[done.variable.key]).sort((a, b) => a - b);
      if (xs.length) list.push(...[xs[0], xs.at(-1), ...xs].map((x) => ({ [done.variable.key]: x })));
    }
    return list;
  }

  const recommendation = (done) => (done.up || !done.read ? null : (done.search ? done.read.answer?.found : done.read.recommend) ?? null);

  /** Look, one value after another, until all have been or the study is out of date. */
  async function lookThrough(done) {
    if (done.looking) return;
    done.looking = true;
    try {
      for (;;) {
        if (s.running || !Object.values(s.done).includes(done) || outdated(done)) return;
        const values = toLook(done).find((v) => !lookAt(done, v));
        if (!values) return;
        const key = placeKey(done, values);
        let answer;
        try {
          answer = await search(done, values);
        } catch {
          answer = { failed: true };
        }
        done.looks.set(key, { ...answer, values });
        render();
      }
    } finally {
      done.looking = false;
    }
  }

  const hitsAt = (done, values) => (values && lookAt(done, values)?.pairs?.length ? lookAt(done, values).pairs : null);

  /** Two bad things are joined by "and", a good one and a bad one by "but". */
  const joint = (first) => (first.startsWith("No ") ? "and" : "but");

  /** The headline and what follows it, with what was seen of parts that run into each other. */
  function checked(done, said) {
    if (!said.length || !done.read || done.stopped) return said;
    const [first, ...more] = said;
    const bare = first.replace(/\.$/, "");
    const sizes = [done.variable, done.up].some((v) => v?.group === SIZES);
    const best = recommendation(done);
    const at = best === null ? null : { [done.variable.key]: best };
    const there = best === null ? "" : ` at ${valueText(best, done.variable.unit)}`;
    const elsewhere = [...done.looks.values()].filter((l) => l.pairs?.length);
    if (!sizes || done.up) {
      const now = sizes ? lookAt(done, { [done.variable.group === SIZES ? done.variable.key : done.up.key]: (done.variable.group === SIZES ? done.variable : done.up).now }) : lookAt(done, {});
      if (!now) return [`${bare}. Looking whether parts run into each other.`, ...more];
      if (now.pairs?.length) return [`${bare}, ${joint(bare)} ${now.pairs[0]} run into each other.`, ...more];
      return [first, ...more, now.failed ? "Whether parts run into each other could not be found out."
        : "Parts do not run into each other as they are now."];
    }
    if (at) {
      const seen = lookAt(done, at);
      if (!seen) return [`${bare}. Looking whether parts run into each other there.`, ...more];
      if (seen.pairs?.length) return [`${bare}, ${joint(bare)} ${seen.pairs[0]} run into each other${there}.`, ...more];
      return [first, ...more, seen.failed ? `Whether parts run into each other${there} could not be found out.`
        : `Parts do not run into each other${there}. ${toLook(done).every((v) => lookAt(done, v)) ? "" : "Looking at other values."}`];
    }
    if (elsewhere.length) {
      const { pairs, values } = elsewhere[0];
      return [`${bare}, ${joint(bare)} ${pairs[0]} run into each other at ${valueText(values[done.variable.key], done.variable.unit)}.`, ...more];
    }
    if (!toLook(done).every((v) => lookAt(done, v))) return [`${bare}. Looking whether parts run into each other.`, ...more];
    return said;
  }

  /** Which values were looked at, and what was found there, for under the chart. */
  function lookedAt(done) {
    const all = [...done.looks.values()].filter((l) => !l.failed);
    if (!all.length) return NOBODY;
    const sizes = [done.variable, done.up].filter((v) => v?.group === SIZES);
    if (!sizes.length) return `Looked whether parts run into each other as they are now: ${all.some((l) => l.pairs.length) ? "they do" : "they do not"}.`;
    const words = (list) => [...new Set(list.flatMap((l) => sizes.filter((v) => v.key in l.values).map((v) => l.values[v.key])))]
      .sort((a, b) => a - b).map((x) => valueText(x, sizes[0].unit)).join(", ");
    const hit = all.filter((l) => l.pairs.length);
    return `Looked whether parts run into each other at ${words(all)}: ${hit.length ? `they do at ${words(hit)}` : "they do not"}. Nobody looked at other values.`;
  }

  async function test(run, at) {
    const { done, payload, params } = run;
    if (done.part) {
      const loadcase = structuredClone(payload.loadcase);
      for (const name of done.part.names) ((loadcase.part ??= {})[name] ??= {}).material = at.material;
      const { masses } = await weigh(params);
      const { point } = await call("sweep_point", { ...payload, loadcase, params, masses, at: {} });
      return { ...point, material: at.material, now: at.material === done.was };
    }
    const sizes = sizesAt(params, at, done);
    let masses;
    try {
      ({ masses } = await weigh(sizes));
    } catch (error) {
      return { at, gap: error.message, missed: [] };
    }
    return (await call("sweep_point", { ...payload, params, masses, at })).point;
  }

  async function read(done) {
    if (done.part) return call("sweep_read", { points: done.points, materials: done.part.words.replace(/, all \d+$/, "s").toLowerCase() });
    if (done.up) return call("sweep_read", { points: done.points, across: done.variable, up: done.up });
    return call("sweep_read", { points: done.points, variable: done.variable, search: done.search });
  }

  async function start() {
    if (s.running) return stop();
    const { files, main, params, loadcase } = app.state;
    const mode = s.mode;
    const { form: f } = s;
    const v = variable(f.key);
    const done = { variable: v, up: null, part: null, points: [], read: null, total: 0, search: null, chosen: null };
    const queue = [];
    try {
      if (mode === "materials") {
        done.part = partOf(s.part);
        if (!done.part) throw new Error("Choose a part first.");
        done.variable = null;
        done.was = materialOf(done.part.name);
        queue.push(...(app.state.schema.materials ?? []).map((m) => ({ material: m.name })));
      } else if (!v) throw new Error("There is nothing to change in this design.");
      const [low, high] = done.part ? [0, 1] : range(f.from, f.to);
      if (done.part) {
        // nothing more to set out
      } else if (mode === "map") {
        const up = variable(f.up);
        if (!up || up.key === v.key) throw new Error("Choose a second value that is not the first.");
        const [bottom, top] = range(f.from2, f.to2);
        done.up = up;
        done.xs = spaced(low, high, 7, v.now);
        done.ys = spaced(bottom, top, 7, up.now);
        const seen = new Set();
        // A coarse net of three by three, then the rest.
        for (const [xs, ys] of [[netOf(done.xs), netOf(done.ys)], [done.xs, done.ys]]) {
          for (const y of ys) {
            for (const x of xs) {
              if (!seen.has(`${x} ${y}`)) queue.push({ [v.key]: x, [up.key]: y });
              seen.add(`${x} ${y}`);
            }
          }
        }
      } else if (mode === "best") {
        const goal = Number(f.goal);
        if (!(goal > 0)) throw new Error("Give the reserve that is wanted, such as 1.5.");
        done.search = { low, high, goal, want: f.want, only: f.only };
        queue.push({ [v.key]: low }, { [v.key]: high });
      } else {
        const count = Math.round(Number(f.points));
        if (!(count >= 2 && count <= 25)) throw new Error("Give from 2 to 25 points.");
        queue.push(...coarse(spaced(low, high, count, v.now)).map((x) => ({ [v.key]: x })));
      }
    } catch (error) {
      s.problem = error.message;
      return render();
    }
    const ends = (name) => queue.map((at) => at[name]);
    if (!done.part) done.range = [Math.min(...ends(v.key)), Math.max(...ends(v.key))];
    done.total = queue.length;
    done.sig = signature(done);
    Object.assign(done, { looks: new Map(), looking: false, params: structuredClone(params), loadcase: structuredClone(loadcase) });
    const run = { done, params: structuredClone(params), payload: { files, main, loadcase: structuredClone(loadcase) }, from: performance.now() };
    s.done[mode] = done;
    Object.assign(s, { running: run, problem: "", cursor: null });
    restore();
    render();
    try {
      for (let i = 0; s.running === run && i < queue.length; i++) {
        const point = await test(run, queue[i]);
        if (s.running !== run) break;
        done.points.push(point);
        done.total = Math.max(done.total, queue.length);
        const answer = await read(done);
        if (s.running !== run) break;
        done.read = answer;
        // A search says after each point which value is worth trying next.
        if (done.search && i === queue.length - 1 && answer.next !== null && answer.next !== undefined) {
          queue.push({ [v.key]: answer.next });
          done.total = queue.length;
        }
        run.each = (performance.now() - run.from) / done.points.length;
        render();
      }
    } catch (error) {
      if (s.running === run) s.problem = error.message;
    }
    if (s.running !== run) return;
    s.running = null;
    // What the search found is what "Use this value" would take.
    // What the study recommends is what "Use this value" would take.
    const found = recommendation(done);
    if (found !== null && (done.search || done.variable.group === SIZES)) pick({ [v.key]: found });
    else render();
    lookThrough(done);
    said.textContent = checked(done, headline(done)).join(" ");
  }

  const netOf = (list) => [list[0], list[Math.floor((list.length - 1) / 2)], list.at(-1)];

  function stop() {
    if (!s.running) return;
    const { done } = s.running;
    s.running = null;
    done.stopped = true;
    render();
  }

  // ------------------------------------------------------------ choosing a point and taking it over

  /** Look at a point: it is marked, the model shows it, and "Use this value" would take it. */
  function pick(at) {
    const done = shown();
    if (!done || s.running || outdated(done)) return;
    done.chosen = at;
    render();
    look(at);
    lookThrough(done);
  }

  const words = (done, at) => (done.part ? `${done.part.words} made of ${at.material}`
    : [done.variable, done.up].filter((v) => v && v.key in at).map((v) => `${v.label} ${valueText(at[v.key], v.unit)}`).join(", "));

  /** Put the chosen point into the design, as one step of undo. */
  function take() {
    const done = shown();
    const at = done?.chosen;
    if (!at || s.running || outdated(done)) return;
    const places = [];
    if (done.part) {
      for (const name of done.part.names) places.push({ path: ["part", name, "material"], value: at.material });
    }
    for (const v of [done.variable, done.up].filter(Boolean)) {
      if (!(v.key in at)) continue;
      const value = `${at[v.key]} ${v.unit}`;
      const [first, ...rest] = v.key.split(".");
      if (v.group === SIZES) places.push({ part: first, param: rest.join("."), value });
      else {
        const path = v.key.split(".");
        const before = String(path.reduce((t, k) => t?.[k], app.state.loadcase) ?? "").trim();
        places.push({ path, value: v.key === "drive.speed" && before.startsWith("-") ? `-${value}` : value });
      }
    }
    if (!places.length) return;
    s.adopt = performance.now() + 5000; // what follows from this change is not a reason to start again
    restore(); // the design draws itself from here
    app.change(places, words(done, at));
    app.say(`Set ${words(done, at)}`);
  }

  // ------------------------------------------------------------ words and table

  function headline(done) {
    if (!done?.read) return [];
    const { sentence, answer } = done.read;
    if (answer) return [answer.headline, ...answer.sides];
    if (done.search) return [s.running ? "Looking for it" : "Stopped before it was found"];
    // Each sentence on its own, the first as the headline. A full stop before a capital ends one.
    return (sentence ?? "").split(/(?<=\.) (?=[A-Z])/).filter(Boolean);
  }

  const cell = (text) => {
    if (text === "") return '<td class="quiet">–</td>';
    const reserve = Number(text);
    return `<td class="${reserve < 1 ? "fails" : ""}">${esc(reserve >= 10 ? ">10" : reserve.toPrecision(2))}×</td>`;
  };
  const isChosen = (done, at) => Boolean(done.chosen) && Object.entries(at).every(([k, v]) => done.chosen[k] === v);
  const pickRow = (done, at, words, columns, classes = "") => `<tr class="${classes}${isChosen(done, at) ? " chosen" : ""}">
    <th scope="row"><button type="button" data-pick="${esc(JSON.stringify(at))}">${esc(words)}</button></th>${columns}</tr>`;
  const grid = (heads, body) => `<table class="num"><thead><tr>${heads.map((h) => `<th scope="col">${esc(h)}</th>`).join("")}</tr></thead><tbody>${body.join("")}</tbody></table>`;

  /** The points of a map as rows: both values, the lowest reserve, what sets it and why it is missing. */
  function mapRows(done) {
    const sorted = [...done.points].sort((a, b) => a.at[done.up.key] - b.at[done.up.key] || a.at[done.variable.key] - b.at[done.variable.key]);
    const head = [`${done.variable.label} (${done.variable.unit})`, `${done.up.label} (${done.up.unit})`, "Lowest reserve (×)", "Set by", "Note"];
    return [head, ...sorted.map((p) => {
      const low = Object.values(p.results ?? {}).sort((a, b) => a.reserve - b.reserve)[0];
      return [p.at[done.variable.key], p.at[done.up.key], low?.reserve ?? "", low?.title ?? "", p.gap ?? ""];
    })];
  }

  /** The table beside the chart: the first failures, or one row for each material. */
  function brief(done) {
    if (!done?.read) return "";
    if (done.part) {
      return grid(["Material", "Reserve"], done.read.rows.map((r) => pickRow(done, { material: r.material },
        r.material, r.reserve === null ? `<td class="quiet st-why">${esc(r.note)}</td>` : cell(String(r.reserve)), r.now ? "now " : "")));
    }
    if (done.up || !done.read.table) return "";
    const [heads, ...body] = done.read.table;
    const { key } = done.variable;
    const xs = done.points.map((p) => p.at[key]).sort((a, b) => a - b);
    const columns = heads.map((_, i) => i).filter((i) => i !== 1 && i !== 2 && i !== heads.length - 1);
    return grid([done.variable.label, ...columns.slice(1).map((i) => heads[i].replace(/ \(×\)$/, ""))], body.map((row, r) =>
      pickRow(done, { [key]: xs[r] }, valueText(xs[r], done.variable.unit),
        row.at(-1) && row.slice(1, -1).every((c) => c === "") ? `<td colspan="${columns.length - 1}" class="quiet st-why">${esc(row.at(-1))}</td>`
          : columns.slice(1).map((i) => cell(row[i])).join(""), xs[r] === variable(key)?.now ? "now " : "")));
  }

  /** Everything that was worked out, as a table in the place of the chart. */
  function whole(done) {
    if (!done?.read) return "";
    const data = done.up ? mapRows(done) : done.read.table;
    const [heads, ...body] = data;
    return grid(heads, body.map((row) => `<tr>${row.map((c, i) => {
      const number = c !== "" && Number.isFinite(Number(c));
      return `<td class="${number && /reserve|×/.test(heads[i]) && Number(c) < 1 ? "fails" : number ? "" : "st-words"}">${esc(String(c))}</td>`;
    }).join("")}</tr>`));
  }

  // ------------------------------------------------------------ the fields

  const options = (chosen, skip = "") => {
    const groups = new Map();
    for (const v of s.variables) {
      if (v.key === skip) continue;
      groups.set(v.group, [...(groups.get(v.group) ?? []), v]);
    }
    return [...groups].map(([group, list]) => `<optgroup label="${group}">${list.map((v) =>
      `<option value="${esc(v.key)}"${v.key === chosen ? " selected" : ""}>${esc(v.label)}</option>`).join("")}</optgroup>`).join("");
  };
  const field = (name, label, unit = "", more = "") =>
    `<label class="st-row"><span>${label}</span><span class="field st-num"><input name="${name}" inputmode="decimal" autocomplete="off"
      value="${esc(shownNumber(s.form[name], unit))}"${more}><i>${esc({ degC: "°C", "N*m": "N·m" }[typedUnit(unit)] ?? typedUnit(unit))}</i></span></label>`;
  const select = (name, label, html) =>
    `<label class="st-row"><span>${label}</span><select class="select" name="${name}">${html}</select></label>`;

  function fields() {
    const v = variable(s.form.key);
    const u = variable(s.form.up);
    const places = [...new Map(s.variables.filter((x) => x.key.startsWith("joint.") || x.group === SIZES)
      .map((x) => x.key.split(".")[x.key.startsWith("joint.") ? 1 : 0]).map((p) => [p, nice(p)]))];
    let out = `<h3>${NAMES[s.mode]}</h3>`;
    if (s.mode === "materials") {
      const chosen = partOf(s.part)?.name;
      out += select("part", "Part", `<option value="">Choose a part</option>${parts().map((p) =>
        `<option value="${esc(p.name)}"${p.name === chosen ? " selected" : ""}>${esc(p.words)}</option>`).join("")}`);
      if (chosen) out += `<p class="quiet">Now ${esc(materialOf(chosen) ?? "not stated")}</p>`;
    } else if (s.mode === "map") {
      out += select("key", "Across", options(s.form.key)) + field("from", "From", v?.unit) + field("to", "To", v?.unit)
        + select("up", "Up", options(s.form.up, s.form.key)) + field("from2", "From", u?.unit) + field("to2", "To", u?.unit);
    } else {
      out += select("key", "Change", options(s.form.key));
      if (s.mode === "best") {
        out += select("want", "Find the", [["smallest", "smallest value"], ["largest", "largest value"]].map(([x, word]) =>
          `<option value="${x}"${s.form.want === x ? " selected" : ""}>${word}</option>`).join(""))
          + field("goal", "At least", "× reserve")
          + select("only", "For", `<option value="">the whole machine</option>${places.map(([p, word]) =>
            `<option value="${esc(p)}"${s.form.only === p ? " selected" : ""}>the ${esc(word)} alone</option>`).join("")}`);
      }
      out += field("from", s.mode === "best" ? "Between" : "From", v?.unit) + field("to", s.mode === "best" ? "And" : "To", v?.unit);
      if (s.mode === "sweep") out += field("points", "Points");
    }
    const run = s.running;
    const n = run?.done.points.length ?? 0;
    const left = run?.each ? Math.ceil((run.each * (run.done.total - n)) / 1000) : null;
    const word = !run ? RUN[s.mode] : "Stop";
    out += `<div class="st-go"><button type="button" class="btn${run ? "" : " primary"}" data-go>${word}</button>`;
    if (run) {
      const count = run.done.search ? `${n} tested` : `${n} of ${run.done.total}`;
      out += `<span class="st-progress"><span class="num">${count}${left && !run.done.search ? `, about ${left} s left` : ""}</span>
        <progress max="${run.done.total}" value="${n}"></progress></span>`;
    } else if (v && (s.mode === "sweep" || s.mode === "best")) out += `<span class="quiet">now ${esc(valueText(v.now, v.unit))}</span>`;
    return `${out}</div>`;
  }

  /** What was not looked at, which stands with the answer. */
  function unassessed(done) {
    const missed = done.read?.missed ?? [...new Set(done.points.flatMap((p) => p.missed ?? []))];
    const some = done.read?.missed_some ?? [];
    const n = missed.length + some.length;
    if (!n) return "";
    const list = (items) => items.map((t) => `<li>${esc(t)}</li>`).join("");
    return `<details class="st-missed" data-key="missed"><summary>${n === 1 ? "1 thing" : `${n} things`} not assessed</summary>
      <ul>${list(missed)}</ul>${some.length ? `<p>Only at some values:</p><ul>${list(some)}</ul>` : ""}</details>`;
  }

  function render() {
    const done = shown();
    const old = outdated(done);
    const [first, ...more] = done ? checked(done, headline(done)) : [];
    const tested = app.state.stale ? null : app.state.result?.report;
    const beside = first && !s.running ? besideTest(done, tested) : "";
    if (beside) more.push(beside);
    morph(head, s.problem ? `<p class="st-problem" role="alert">${esc(s.problem)}</p>`
      : old ? `<p class="st-problem">The setup has changed since this was worked out. ${esc(RUN[s.mode])} again.</p>`
      : first ? `<h2>${esc(first.replace(/\.$/, ""))}</h2>${more.map((t) => `<p>${esc(t)}</p>`).join("")}${unassessed(done)}`
      : `<p class="quiet">${!app.state.design ? "Open a design first."
        : s.mode === "sweep" ? "Change one value over a range and see how near each failure comes."
        : s.mode === "best" ? "Find the smallest or largest value that keeps the reserve you ask for."
        : s.mode === "map" ? "Try two values against each other, such as load and speed, and see where each failure begins."
        : "Make one part of each material in turn, and see which keeps the most."}</p>`);
    morph(form, app.state.design ? fields() : "");
    const listed = old ? "" : brief(done);
    const saves = done?.points.length && !old;
    morph(table, `${listed ? `<div class="st-scroll">${listed}</div>` : ""}${saves
      ? '<div class="st-actions"><button type="button" class="btn" data-copy>Copy table</button><button type="button" class="btn" data-csv>Save CSV</button></div>' : ""}`);
    chart.firstElementChild.firstElementChild.textContent = NAMES[s.mode];
    // A map and a row for each material need more height than a curve.
    chart.classList.toggle("st-tall", s.mode === "map" || s.mode === "materials" || s.asTable);
    drawChart();
    subtitle();
    useWords();
    app.emit("commands");
  }

  /** The button that takes the chosen value says so where parts run into each other there. */
  function useWords() {
    const done = shown();
    const anyway = Boolean(here() && done?.chosen && done.looks && hitsAt(done, done.chosen));
    for (const button of document.querySelectorAll("[data-do=keep]")) {
      const words = button.querySelector(".words");
      const word = anyway ? "Use it anyway" : "Use this value";
      if (words && words.textContent.replace(/\s+/g, " ").trim() !== word) {
        words.innerHTML = button.classList.contains("large") ? word.replace(/ (?=[^ ]*$)/, " <br>") : word;
      }
      button.setAttribute("aria-label", word);
    }
  }

  // ------------------------------------------------------------ the chart

  let geometry = null; // of the drawing on the screen, for the crosshair

  function drawChart() {
    const done = shown();
    const asTable = s.asTable && Boolean(done?.read);
    box.hidden = asTable;
    full.hidden = !asTable;
    morph(full, asTable ? whole(done) : "");
    const width = Math.floor(box.clientWidth);
    const height = Math.floor(box.clientHeight);
    geometry = null;
    readout.hidden = true;
    plot.classList.toggle("st-old", outdated(done));
    let svg = "";
    if (!asTable && done?.points.length && done.read && width > 120 && height > 90) {
      const hit = [...done.looks.values()].filter((l) => l.pairs?.length).map((l) => l.values);
      geometry = done.part ? barsDrawing({ rows: done.read.rows, chosen: done.chosen?.material }, width, height)
        : done.up ? mapDrawing({ ...done, hit }, width, height)
        : sweepDrawing({ ...done, hit: hit.map((v) => v[done.variable.key]).filter((x) => x !== undefined) }, width, height);
      svg = geometry.svg;
    }
    draw.innerHTML = svg || `<p class="st-empty quiet">${s.running ? "Working out the first point" : "The chart appears here."}</p>`;
    box.setAttribute("aria-label", geometry
      ? `${geometry.title}. Arrow keys read the points, Enter chooses one.` : "Chart");
    note.textContent = done?.points.length && done.read ? notes(done, geometry?.unplaced ?? []) : "";
    if (geometry && s.cursor) point(s.cursor);
  }

  function notes(done, unnamed) {
    const out = [`${CAPTION} ${lookedAt(done)}`];
    if (done.stopped) out.unshift(`Stopped after ${done.points.length === 1 ? "1 value" : `${done.points.length} values`}.`);
    if (unnamed.length) out.push(`No room to name on the chart: ${unnamed.join(", ")}.`);
    const v = [done.variable, done.up].filter(Boolean);
    if (v.some((x) => x.group === SIZES)) out.push("Parts are weighed again at each size.");
    const gaps = done.points.filter((p) => p.gap);
    if (gaps.length && v.length) {
      const p = gaps[0];
      const at = v.map((x) => valueText(p.at[x.key], x.unit)).join(", ");
      out.push(`${gaps.length === 1 ? "No result at one value" : `No result at ${gaps.length} values`}: at ${at}, ${p.gap}`);
    }
    return out.join(" ");
  }

  /** Put the crosshair at a place of the drawing and read it out. */
  function point(cursor) {
    if (!geometry) return;
    const found = geometry.at(cursor);
    s.cursor = found.cursor;
    const cross = draw.querySelector(".st-cross");
    if (cross) cross.innerHTML = found.cross;
    readout.innerHTML = found.html;
    readout.hidden = false;
    const w = readout.offsetWidth;
    const left = found.x + 14 + w > box.clientWidth ? found.x - 14 - w : found.x + 14;
    readout.style.left = `${Math.max(2, left)}px`;
    readout.style.top = `${Math.max(2, Math.min(found.y - readout.offsetHeight / 2, box.clientHeight - readout.offsetHeight - 2))}px`;
  }

  const away = () => {
    s.cursor = null;
    readout.hidden = true;
    const cross = draw.querySelector(".st-cross");
    if (cross) cross.innerHTML = "";
  };
  const place = (e) => {
    const b = box.getBoundingClientRect();
    return { px: e.clientX - b.left, py: e.clientY - b.top };
  };
  let pause = null; // the model follows the pointer once it rests a moment
  const follow = () => {
    clearTimeout(pause);
    pause = setTimeout(() => geometry && s.cursor && !s.running && look(geometry.at(s.cursor).values), 120);
  };
  const back = () => {
    clearTimeout(pause);
    away();
    look(shown()?.chosen);
  };
  box.addEventListener("pointermove", (e) => {
    if (!geometry) return;
    point(place(e));
    follow();
  });
  box.addEventListener("pointerleave", () => document.activeElement !== box && back());
  box.addEventListener("blur", back);
  box.addEventListener("click", (e) => {
    if (!geometry) return;
    clearTimeout(pause);
    point(place(e));
    pick(geometry.at(s.cursor).values);
  });
  box.addEventListener("focus", () => geometry && !s.cursor && point(geometry.start()));
  box.addEventListener("keydown", (e) => {
    if (!geometry) return;
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1], Home: [-99, 0], End: [99, 0] }[e.key];
    if (step) {
      point(geometry.move(s.cursor ?? geometry.start(), ...step));
      follow();
    } else if (e.key === "Enter" || e.key === " ") s.cursor && pick(geometry.at(s.cursor).values);
    else if (e.key === "Escape") back();
    else return;
    e.preventDefault();
    e.stopPropagation(); // the arrows step the motion elsewhere
    if (step) said.textContent = readout.textContent.replace(/\s+/g, " ");
  });

  // ------------------------------------------------------------ the table, taken away

  async function copyTable(done) {
    const data = done.up ? mapRows(done) : done.read.table;
    await copyText(app, data.map((row) => row.join("\t")).join("\n"), "Table copied");
  }

  // ------------------------------------------------------------ commands

  const here = () => app.state.workspace === "study";
  /** Bring one kind of study to the front. Asked for again, it runs. */
  function open(mode) {
    const again = here() && s.mode === mode && app.layout.isOpen("study");
    app.go("study");
    setMode(mode);
    app.layout.open("study");
    app.layout.open("sweep");
    if (mode === "materials") {
      const chosen = app.state.selected?.kind === "body" && partOf(app.state.selected.name);
      if (chosen && chosen.name !== s.part) {
        s.part = chosen.name;
        render();
      }
      if (chosen) start();
    } else if (again && !s.running) start();
    render();
  }
  const has = () => (shown()?.points.length && !outdated(shown()) ? true : "Run a sweep first");
  for (const [id, mode] of [["sweep", "sweep"], ["sweep2", "map"], ["optimise", "best"], ["swapmat", "materials"]]) {
    app.provide(id, { run: () => open(mode), on: () => here() && s.mode === mode, can: () => (s.running ? "Not while a study runs" : true) });
  }
  provideTargets(app);
  app.provide("keep", { run: take, can: () => (shown()?.chosen && !s.running && !outdated(shown()) ? true : "Choose a point of the sweep first") });
  app.provide("table", {
    on: () => s.asTable,
    can: has,
    run() {
      s.asTable = !s.asTable;
      app.layout.open("sweep");
      render();
    },
  });
  app.provide("csv", { can: has, run: () => saveCsv(shown()) });

  // ------------------------------------------------------------ events

  async function pressed({ target }) {
    const button = target.closest("button");
    if (!button) return;
    const done = shown();
    if ("go" in button.dataset) start();
    else if (button.dataset.pick) pick(JSON.parse(button.dataset.pick));
    else if ("copy" in button.dataset) await copyTable(done);
    else if ("csv" in button.dataset) saveCsv(done);
  }
  // A range typed in inch units is kept in the units of the design.
  const kept = (name, value) => (/^(from|to)2?$/.test(name) ? siText(value, variable(/2$/.test(name) ? s.form.up : s.form.key)?.unit) : value);
  const typed = ({ target }) => target.name && target.tagName === "INPUT" && (s.form[target.name] = kept(target.name, target.value));
  function set({ target }) {
    const { name, value } = target;
    if (!name) return;
    if (name === "key") choose(value);
    else if (name === "up") chooseUp(value);
    else if (name === "part") s.part = value;
    else s.form[name] = kept(name, value);
    s.problem = "";
    render();
  }
  const enter = (e) => {
    if (e.key === "Enter" && e.target.tagName === "INPUT") {
      s.form[e.target.name] = kept(e.target.name, e.target.value);
      start();
    }
  };
  const listeners = [["click", pressed], ["change", set], ["input", typed], ["keydown", enter]];
  for (const [event, heard] of listeners) root.addEventListener(event, heard);

  function saveCsv(done) {
    const text = done.up ? csvOf(mapRows(done)) : done.read.csv;
    const kind = { sweep: "sweep", best: "search", map: "map", materials: "materials" }[s.mode];
    const link = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(csvBlob(`${text.trimEnd()}\n`)),
      download: `${app.state.design.name} ${kind}.csv`.replace(/[\\/:*?"<>|]/g, " "),
    });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    app.say(`Saved ${link.download}`);
  }

  let waiting = null;
  const later = () => {
    clearTimeout(waiting);
    waiting = setTimeout(list, 150);
  };
  const changed = () => {
    s.made = new Map(); // shapes and weights are read again after a change
    if (performance.now() < s.adopt) {
      for (const done of Object.values(s.done)) done.sig = signature(done);
    }
    later();
    render();
  };
  const off = [
    app.on("design", changed), app.on("loadcase", changed), app.on("result", later),
    app.on("workspace", ({ to }) => (to === "study" ? look(shown()?.chosen) : restore())),
    app.on("solids", () => redrawn.clear()), // the model was drawn anew, at the design's sizes
    app.on("select", (ref) => {
      const part = ref?.kind === "body" && partOf(ref.name);
      if (!part || s.mode !== "materials" || s.running) return;
      s.part = part.name;
      render();
    }),
    app.on("theme", () => drawChart()),
    app.on("commands", useWords), app.on("layout", useWords),
  ];
  const sized = new ResizeObserver(() => drawChart());
  sized.observe(box);
  list();
  render();

  return {
    setMode,
    setValue(key) {
      if (variable(key)) choose(key);
      render();
    },
    run: start,
    stop,
    /** Take the frame's panes away again. */
    unmount() {
      off.forEach((f) => f());
      sized.disconnect();
      for (const [event, heard] of listeners) root.removeEventListener(event, heard);
      root.replaceChildren();
      chart.replaceChildren();
    },
  };
}
