// The Study workspace: one value over a range with a curve for each failure, the value that meets
// a goal, and a map of two values at once. Each point is one request, so the points appear as they
// are worked out and Stop takes effect at once. What the points say is worked out by the program
// (sweep.py), which the command line uses too; this file draws it.
//
// mount(root, app, {chart}) puts everything into `root`, or the chart into `chart` where the frame
// wants it apart from the fields.

import { post } from "./api.js";
import { morph } from "./dom.js";
import { build, fromMesh, ready } from "./solid.js";
import { esc, nice } from "./text.js";
import { ramp, risk } from "./theme.js";
import { mapDrawing, sweepDrawing, valueText } from "./study-chart.js";

const SIZES = "Sizes of the parts";
const MODES = [["sweep", "One value"], ["best", "Best value"], ["map", "Two at once"]];
const RUN = { sweep: "Sweep", best: "Find it", map: "Draw the map" };
const CAPTION = "Typical values. The spread is not shown: run a test at the value you choose.";
const NOBODY = "Nobody looked whether parts run into each other at these values.";

const states = new WeakMap(); // app -> what was asked and found, kept when the pane is rebuilt

const fresh = () => ({
  mode: "sweep", variables: [], problem: "", of: null, // of: the design that `variables` are of
  form: { key: "", from: "", to: "", points: 9, up: "", from2: "", to2: "", want: "smallest", goal: "1.5", only: "" },
  done: {}, // mode -> {variable, up, points, read, sig, total, xs, ys, search, weighed}
  running: null, cursor: null, adopt: 0,
});

async function call(action, payload) {
  const answer = await post(action, payload).catch(() => null);
  if (answer?.ok) return answer;
  throw new Error(answer?.error ?? "The program behind this page does not answer.");
}

export function mount(root, app, { chart = null } = {}) {
  const s = states.get(app) ?? fresh();
  states.set(app, s);
  // The rules that follow the room given are about what is inside, so each element gets one child.
  root.classList.add("study");
  root.innerHTML = `<div class="st-in"><div class="st-side"><div class="st-head"></div><div class="st-form"></div><div class="st-table"></div></div></div>`;
  const inner = root.firstChild;
  const side = inner.firstChild;
  const [head, form, table] = side.children;
  const plot = document.createElement("div");
  plot.className = "st-plot";
  plot.innerHTML = `<div class="st-chart" tabindex="0" role="group"><div class="st-draw"></div><div class="st-read" hidden></div></div>
    <p class="st-note"></p><p class="st-sr" aria-live="polite"></p>`;
  if (chart) {
    chart.classList.add("study", "st-apart");
    const holder = Object.assign(document.createElement("div"), { className: "st-in" });
    holder.append(plot);
    chart.replaceChildren(holder);
  } else inner.append(plot);
  const [box, note, said] = plot.children;
  const [draw, readout] = box.children;

  const shown = () => s.done[s.mode];
  const variable = (key) => s.variables.find((v) => v.key === key);

  // ------------------------------------------------------------ what can be changed

  /** The setup and sizes without the values swept, to see whether results are still of them. */
  function signature(done) {
    const { loadcase, params, main } = app.state;
    const setup = structuredClone(loadcase);
    const sizes = structuredClone(params);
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
      Object.assign(s, { variables: [], done: {}, of: null, problem: "" });
      return render();
    }
    if (s.of !== files) Object.assign(s, { done: {}, of: files, variables: [], form: { ...fresh().form } });
    const turn = ++asked;
    try {
      const { variables } = await call("sweep_vars", { files, main, params, loadcase });
      if (turn !== asked) return;
      Object.assign(s, { variables, problem: "" });
      if (!variable(s.form.key)) choose(suggested());
    } catch (error) {
      if (turn !== asked) return;
      s.problem = error.message;
    }
    render();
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
    const likely = sizes.find((v) => v.stated) ?? sizes.find((v) => /\.(thick|thickness|face|width|length)$/.test(v.key));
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
    // A map is most often of load against speed.
    if (mode === "map" && !s.done.map) {
      const load = s.variables.find((v) => v.group === "Loads");
      const speed = variable("drive.speed");
      if (load && speed) {
        choose(load.key);
        chooseUp(speed.key);
      }
    }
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

  /** What the parts weigh with these sizes, from their drawn solids, as a test weighs them. */
  async function weigh(params, made) {
    const key = JSON.stringify(params);
    if (made.has(key)) return made.get(key);
    const { files, main } = app.state;
    let { bodies } = app.state.design;
    if (key !== JSON.stringify(app.state.params)) ({ bodies } = await call("sweep_shapes", { files, main, params }));
    await ready();
    const masses = {};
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
      if (!mesh || solid.watertight) masses[body.name] = { volume_mm3: solid.volume, com: solid.com, inertia_mm5: solid.inertia };
    }
    made.set(key, masses);
    return masses;
  }

  async function test(run, at) {
    const { done, payload, params, made } = run;
    const sizes = sizesAt(params, at, done);
    let masses;
    try {
      masses = await weigh(sizes, made);
    } catch (error) {
      return { at, gap: error.message, missed: [] };
    }
    return (await call("sweep_point", { ...payload, params, masses, at })).point;
  }

  async function read(done) {
    if (done.up) return call("sweep_read", { points: done.points, across: done.variable, up: done.up });
    return call("sweep_read", { points: done.points, variable: done.variable, search: done.search });
  }

  async function start() {
    if (s.running) return stop();
    const { files, main, params, loadcase } = app.state;
    const mode = s.mode;
    const { form: f } = s;
    const v = variable(f.key);
    const done = { variable: v, up: null, points: [], read: null, total: 0, search: null };
    const queue = [];
    try {
      if (!v) throw new Error("There is nothing to change in this design.");
      const [low, high] = range(f.from, f.to);
      if (mode === "map") {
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
    done.range = [Math.min(...ends(v.key)), Math.max(...ends(v.key))];
    done.total = queue.length;
    done.sig = signature(done);
    const run = { done, params: structuredClone(params), payload: { files, main, loadcase: structuredClone(loadcase) }, made: new Map(), from: performance.now() };
    s.done[mode] = done;
    Object.assign(s, { running: run, problem: "", cursor: null });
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
    render();
    said.textContent = headline(done).join(" ");
  }

  const netOf = (list) => [list[0], list[Math.floor((list.length - 1) / 2)], list.at(-1)];

  function stop() {
    if (!s.running) return;
    const { done } = s.running;
    s.running = null;
    done.stopped = true;
    render();
  }

  // ------------------------------------------------------------ taking a value over

  /** Put the values of a point into the design, as one step of undo. */
  function take(at) {
    const done = shown();
    if (!done || s.running || outdated(done)) return;
    const places = [];
    const words = [];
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
      words.push(`${v.label} ${valueText(at[v.key], v.unit)}`);
    }
    if (!places.length) return;
    s.adopt = performance.now() + 5000; // what follows from this change is not a reason to start again
    app.change(places, words.join(", "));
    app.say(`Set ${words.join(", ")}`);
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

  function rows(done) {
    if (!done || done.up || !done.read?.table) return "";
    const [heads, ...body] = done.read.table;
    const { key } = done.variable;
    const xs = done.points.map((p) => p.at[key]).sort((a, b) => a - b);
    const columns = heads.map((_, i) => i).filter((i) => i !== 1 && i !== 2 && i !== heads.length - 1);
    const short = (text) => text.replace(/ \(×\)$/, "");
    const cell = (text) => (text === "" ? '<td class="quiet">–</td>'
      : `<td class="${Number(text) < 1 ? "fails" : ""}">${esc(Number(text) >= 10 ? ">10" : Number(text).toPrecision(2))}×</td>`);
    return `<table class="num"><thead><tr><th scope="col">${esc(done.variable.label)}</th>${
      columns.slice(1).map((i) => `<th scope="col">${esc(short(heads[i]))}</th>`).join("")}</tr></thead><tbody>${
      body.map((row, r) => `<tr${xs[r] === variable(key)?.now ? ' class="now"' : ""}><th scope="row">
        <button type="button" data-take="${xs[r]}">${esc(valueText(xs[r], done.variable.unit))}</button></th>${
        row.at(-1) && row.slice(1, -1).every((c) => c === "") ? `<td colspan="${columns.length - 1}" class="quiet st-why">${esc(row.at(-1))}</td>`
          : columns.slice(1).map((i) => cell(row[i])).join("")}</tr>`).join("")}</tbody></table>`;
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
      value="${esc(s.form[name])}"${more}><i>${esc({ degC: "°C", "N*m": "N·m" }[unit] ?? unit)}</i></span></label>`;
  const select = (name, label, html) =>
    `<label class="st-row"><span>${label}</span><select class="select" name="${name}">${html}</select></label>`;

  function fields() {
    const v = variable(s.form.key);
    const u = variable(s.form.up);
    const places = [...new Map(s.variables.filter((x) => x.key.startsWith("joint.") || x.group === SIZES)
      .map((x) => x.key.split(".")[x.key.startsWith("joint.") ? 1 : 0]).map((p) => [p, nice(p)]))];
    let out = `<div class="seg" role="group" aria-label="Kind of study">${MODES.map(([mode, word]) =>
      `<button type="button" data-mode="${mode}" aria-pressed="${s.mode === mode}">${word}</button>`).join("")}</div>`;
    if (s.mode === "map") {
      out += select("key", "Across", options(s.form.key)) + field("from", "From", v?.unit) + field("to", "To", v?.unit)
        + select("up", "Up", options(s.form.up, s.form.key)) + field("from2", "From", u?.unit) + field("to2", "To", u?.unit);
    } else {
      out += select("key", "Change", options(s.form.key));
      if (s.mode === "best") {
        out += select("want", "Find the", [["smallest", "smallest value"], ["largest", "largest value"]].map(([x, word]) =>
          `<option value="${x}"${s.form.want === x ? " selected" : ""}>${word}</option>`).join(""))
          + field("goal", "With a reserve of", "× or more")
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
    } else if (v && s.mode !== "map") out += `<span class="quiet">now ${esc(valueText(v.now, v.unit))}</span>`;
    return `${out}</div>`;
  }

  function render() {
    const done = shown();
    const old = outdated(done);
    const [first, ...more] = headline(done);
    morph(head, s.problem ? `<p class="st-problem" role="alert">${esc(s.problem)}</p>`
      : old ? `<p class="st-problem">The setup has changed since this was worked out. ${esc(RUN[s.mode])} again.</p>`
      : first ? `<h2>${esc(first)}</h2>${more.map((t) => `<p>${esc(t)}</p>`).join("")}`
      : `<p class="quiet">${!app.state.design ? "Open a design first."
        : s.mode === "sweep" ? "Change one value over a range and see how near each failure comes."
        : s.mode === "best" ? "Find the smallest or largest value that keeps the reserve you ask for."
        : "Try two values against each other, such as load and speed, and see where each failure begins."}</p>`);
    morph(form, app.state.design ? fields() : "");
    const listed = old ? "" : rows(done);
    morph(table, listed ? `<div class="st-scroll">${listed}</div>
      <div class="st-actions"><button type="button" class="btn" data-copy>Copy table</button><button type="button" class="btn" data-csv>Save CSV</button></div>`
      : done?.up && done.points.length ? '<div class="st-actions"><button type="button" class="btn" data-csv>Save CSV</button></div>' : "");
    drawChart();
  }

  // ------------------------------------------------------------ the chart

  let geometry = null; // of the drawing on the screen, for the crosshair

  function drawChart() {
    const done = shown();
    const width = Math.floor(box.clientWidth);
    const height = Math.floor(box.clientHeight);
    geometry = null;
    readout.hidden = true;
    plot.classList.toggle("st-old", outdated(done));
    let svg = "";
    if (done?.points.length && done.read && width > 120 && height > 90) {
      geometry = done.up ? mapDrawing(done, width, height) : sweepDrawing(done, width, height);
      svg = geometry.svg;
    }
    draw.innerHTML = svg || `<p class="st-empty quiet">${s.running ? "Working out the first point" : "The chart appears here."}</p>`;
    box.setAttribute("aria-label", geometry
      ? `${geometry.title}. Arrow keys read the points, Enter puts the value in the design.` : "Chart");
    note.innerHTML = geometry ? notes(done, geometry.unplaced) : "";
    if (geometry && s.cursor) point(s.cursor);
  }

  function notes(done, unnamed) {
    const out = [`${CAPTION} ${NOBODY}`];
    if (done.stopped) out.unshift(`Stopped after ${done.points.length} values.`);
    if (unnamed.length) out.push(`No room to name on the chart: ${unnamed.join(", ")}.`);
    const v = [done.variable, done.up].filter(Boolean);
    if (v.some((x) => x.group === SIZES)) out.push("Parts are weighed again at each size.");
    const gaps = done.points.filter((p) => p.gap);
    if (gaps.length) {
      const p = gaps[0];
      const at = v.map((x) => valueText(p.at[x.key], x.unit)).join(", ");
      out.push(`${gaps.length === 1 ? "No result at one value" : `No result at ${gaps.length} values`}: at ${at}, ${p.gap}`);
    }
    const missed = done.read.missed ?? [...new Set(done.points.flatMap((p) => p.missed ?? []))];
    const some = done.read.missed_some ?? [];
    const list = (items) => items.map(esc).join("; ");
    return `${out.map(esc).join(" ")}${missed.length || some.length ? `<details><summary>${
      missed.length + some.length} things not assessed</summary>${list(missed)}${
      some.length ? `. Only at some values: ${list(some)}` : ""}</details>` : ""}`;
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
  box.addEventListener("pointermove", (e) => geometry && point(place(e)));
  box.addEventListener("pointerleave", () => document.activeElement !== box && away());
  box.addEventListener("blur", away);
  box.addEventListener("click", (e) => {
    if (!geometry) return;
    point(place(e));
    take(geometry.at(s.cursor).values);
  });
  box.addEventListener("focus", () => geometry && !s.cursor && point(geometry.start()));
  box.addEventListener("keydown", (e) => {
    if (!geometry) return;
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1], Home: [-99, 0], End: [99, 0] }[e.key];
    if (step) point(geometry.move(s.cursor ?? geometry.start(), ...step));
    else if (e.key === "Enter" || e.key === " ") s.cursor && take(geometry.at(s.cursor).values);
    else if (e.key === "Escape") away();
    else return;
    e.preventDefault();
    e.stopPropagation(); // the arrows step the motion elsewhere
    if (step) said.textContent = readout.textContent.replace(/\s+/g, " ");
  });

  // ------------------------------------------------------------ events

  root.addEventListener("click", async ({ target }) => {
    const button = target.closest("button");
    if (!button) return;
    const done = shown();
    if (button.dataset.mode) setMode(button.dataset.mode);
    else if ("go" in button.dataset) start();
    else if (button.dataset.take) take({ [done.variable.key]: Number(button.dataset.take) });
    else if ("copy" in button.dataset) {
      await navigator.clipboard.writeText(done.read.table.map((row) => row.join("\t")).join("\n"));
      app.say("Table copied");
    } else if ("csv" in button.dataset) saveCsv(done);
  });
  root.addEventListener("change", ({ target }) => {
    const { name, value } = target;
    if (!name) return;
    if (name === "key") choose(value);
    else if (name === "up") chooseUp(value);
    else s.form[name] = value;
    s.problem = "";
    render();
  });
  root.addEventListener("input", ({ target }) => target.name && target.tagName === "INPUT" && (s.form[target.name] = target.value));
  root.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.tagName === "INPUT") {
      s.form[e.target.name] = e.target.value;
      start();
    }
  });

  function saveCsv(done) {
    let text = done.read.csv;
    if (done.up) {
      const rows = [[`${done.variable.label} (${done.variable.unit})`, `${done.up.label} (${done.up.unit})`, "Lowest reserve (×)", "Set by", "Note"]];
      for (const p of done.points) {
        const low = Object.values(p.results ?? {}).sort((a, b) => a.reserve - b.reserve)[0];
        rows.push([p.at[done.variable.key], p.at[done.up.key], low?.reserve ?? "", low?.title ?? "", p.gap ?? ""]);
      }
      text = rows.map((row) => row.map((c) => (/[",\n]/.test(c) ? `"${String(c).replace(/"/g, '""')}"` : c)).join(",")).join("\n");
    }
    const link = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(new Blob([`${text.trimEnd()}\n`], { type: "text/csv" })),
      download: `${app.state.design.name} sweep.csv`.replace(/[\\/:*?"<>|]/g, " "),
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
    if (performance.now() < s.adopt) {
      for (const done of Object.values(s.done)) done.sig = signature(done);
    }
    later();
    render();
  };
  const off = [app.on("design", changed), app.on("loadcase", changed), app.on("result", later)];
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
    /** Take the frame's pane away again. */
    unmount() {
      off.forEach((f) => f());
      sized.disconnect();
      root.replaceChildren();
      chart?.replaceChildren();
    },
  };
}
