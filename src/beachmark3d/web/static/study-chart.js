// The two drawings of the Study workspace, as SVG text: curves of reserve against one value, and
// a map of two. No DOM: each gives {svg, title, at(cursor), move(cursor, dx, dy), start()} for
// the crosshair. Lines are ink and greys told apart by dash and by the name on them; red is
// what fails.

import { esc, times } from "./text.js";
import { ramp, risk } from "./theme.js";

const UNITS = { degC: "°C", "N*m": "N·m" };

import { shown as inchShown, typedUnit } from "./inch.js";
export function valueText(x, unit) {
  [x, unit] = [inchShown(x, unit), typedUnit(unit)];
  const shown = Number(x.toPrecision(Math.abs(x) >= 1000 ? 6 : 3)).toLocaleString("en-GB", { maximumFractionDigits: 4 });
  return `${shown} ${UNITS[unit] ?? unit}`.trim();
}

/** Round places for an axis from `low` to `high`, about `count` of them. */
export function axis(low, high, count) {
  const rough = (high - low) / Math.max(count, 1);
  const ten = 10 ** Math.floor(Math.log10(rough));
  const step = ten * ([1, 2, 5, 10].find((m) => ten * m >= rough * 0.999) ?? 10);
  const out = [];
  for (let k = Math.ceil(low / step - 1e-6); k * step <= high + step * 1e-6; k++) out.push(Number((k * step).toPrecision(10)));
  return out;
}

/** About the room a label takes at 11 px. */
export const fieldOf = (text) => Math.ceil(text.length * 5.7) + 2;

const overlap = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
const n1 = (x) => Math.round(x * 10) / 10;
const path = (points) => points.map(([x, y], i) => `${i ? "L" : "M"}${n1(x)} ${n1(y)}`).join("");
const text = (x, y, words, cls = "", anchor = "start") =>
  `<text x="${n1(x)}" y="${n1(y)}" class="${cls}" text-anchor="${anchor}">${esc(words)}</text>`;

const DASHES = ["", "7 3", "2 3", "9 3 2 3", "14 4", "1 4"];

/** Break a line of places where it cannot be drawn. */
function runs(list) {
  const out = [[]];
  for (const p of list) {
    if (p) out.at(-1).push(p);
    else if (out.at(-1).length) out.push([]);
  }
  return out.filter((r) => r.length);
}

/**
 * The lowest of the lines, as places: between two points the lines are straight in the drawing,
 * so where two of them cross is a corner of the lowest.
 */
function envelope(columns) {
  const out = [];
  for (let i = 0; i < columns.length; i++) {
    const here = columns[i];
    out.push(here.ys.length ? [here.x, Math.max(...here.ys.filter((y) => y !== null))] : null);
    const next = columns[i + 1];
    if (!next) break;
    const both = here.ys.map((a, k) => [a, next.ys[k]]).filter(([a, b]) => a !== null && b !== null);
    if (!both.length) {
      out.push(null);
      continue;
    }
    const cuts = [];
    both.forEach(([a, b], k) => both.slice(k + 1).forEach(([c, d]) => {
      const t = (a - c) / (a - c - (b - d));
      if (t > 0 && t < 1) cuts.push(t);
    }));
    for (const t of cuts.sort((a, b) => a - b)) {
      // Downwards in the drawing is less reserve, so the lowest line has the largest y.
      out.push([here.x + (next.x - here.x) * t, Math.max(...both.map(([a, b]) => a + (b - a) * t))]);
    }
  }
  return out;
}

export function sweepDrawing(done, width, height) {
  const { variable, read, points, search } = done;
  const key = variable.key;
  const [low, high] = done.range;
  const left = 36, right = 14, top = 10, bottom = 32;
  const inner = { x0: left, x1: width - right, y0: top, y1: height - bottom };
  const sorted = [...points].sort((a, b) => a.at[key] - b.at[key]);
  const xs = read.x;
  const X = (v) => inner.x0 + ((v - low) / (high - low)) * (inner.x1 - inner.x0);

  const all = [...read.lines.flatMap((l) => l.values), ...read.low].filter((v) => v !== null);
  if (search) all.push(search.goal);
  const least = Math.min(1, ...all);
  const most = Math.max(1, ...all);
  const bottomAt = least >= 0.75 ? 0.7 : least >= 0.5 ? 0.5 : least >= 0.25 ? 0.25 : 0.1;
  const topAt = [1.5, 2, 2.5, 3, 5, 10].find((t) => t >= most * 1.08) ?? 10;
  const Y = (r) => inner.y1 - (Math.log(Math.min(Math.max(r, bottomAt), topAt) / bottomAt) / Math.log(topAt / bottomAt)) * (inner.y1 - inner.y0);
  const one = Y(1);

  const lines = read.lines.map((line, k) => ({
    ...line, k,
    places: line.values.map((v, i) => (v === null || read.gaps[i] ? null : [X(xs[i]), Y(v)])),
  }));
  const columns = xs.map((v, i) => ({
    x: X(v),
    ys: read.gaps[i] ? [] : lines.map((l) => (l.values[i] === null ? null : Y(l.values[i]))),
  }));

  const clip = `st-clip-${width}x${height}`;
  let out = `<svg class="st-svg num" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">`
    + `<clipPath id="${clip}-a"><rect x="0" y="0" width="${width}" height="${n1(one)}"/></clipPath>`
    + `<clipPath id="${clip}-b"><rect x="0" y="${n1(one)}" width="${width}" height="${n1(height - one)}"/></clipPath>`;

  // Where nothing can be said: a band as wide as half the way to the neighbours.
  sorted.forEach((p) => {
    if (!p.gap) return;
    const i = xs.indexOf(p.at[key]);
    const from = i > 0 ? (X(xs[i - 1]) + X(xs[i])) / 2 : X(xs[i]) - 6;
    const to = i < xs.length - 1 ? (X(xs[i + 1]) + X(xs[i])) / 2 : X(xs[i]) + 6;
    out += `<rect class="st-gap" x="${n1(from)}" y="${inner.y0}" width="${n1(to - from)}" height="${n1(inner.y1 - inner.y0)}"/>`;
    if (to - from > 52) out += text((from + to) / 2, inner.y1 - 6, "no result", "", "middle");
  });

  const levels = [0.1, 0.2, 0.5, 1, 2, 5, 10];
  if (topAt / bottomAt < 8) levels.push(0.7, 1.5, 2.5, 3);
  let last = [];
  for (const level of [1, ...levels.filter((l) => l !== 1)]) {
    if (level < bottomAt || level > topAt) continue;
    const y = Y(level);
    if (last.some((o) => Math.abs(o - y) < 14)) continue;
    last.push(y);
    out += `<line class="${level === 1 ? "st-one" : "st-grid"}" x1="${inner.x0}" x2="${inner.x1}" y1="${n1(y)}" y2="${n1(y)}"/>`;
    out += text(inner.x0 - 6, y + 4, `${level}×`, level === 1 ? "st-strong" : "", "end");
  }

  const ticks = axis(low, high, Math.floor((inner.x1 - inner.x0) / 70));
  ticks.forEach((t) => (out += text(X(t), inner.y1 + 14, valueText(inchShown(t, done.variable.unit), ""), "", "middle")));
  const unit = UNITS[variable.unit] ?? variable.unit;
  out += text(inner.x1, height - 4, `${variable.label}, ${unit}`, "", "end");

  const obstacles = [];
  const now = variable.now;
  if (now >= low && now <= high) {
    out += `<line class="st-now" x1="${n1(X(now))}" x2="${n1(X(now))}" y1="${inner.y0}" y2="${inner.y1}"/>`;
    out += text(X(now), height - 4, "now", "", "middle");
  }
  if (search && search.goal >= bottomAt && search.goal <= topAt && search.goal !== 1) {
    out += `<line class="st-goal" x1="${inner.x0}" x2="${inner.x1}" y1="${n1(Y(search.goal))}" y2="${n1(Y(search.goal))}"/>`;
    const words = `wanted ${search.goal}×`;
    out += text(inner.x0 + 4, Y(search.goal) - 4, words);
    obstacles.push({ x0: inner.x0 + 4, x1: inner.x0 + 4 + fieldOf(words), y0: Y(search.goal) - 15, y1: Y(search.goal) });
  }

  // The lines, red where below 1.
  const lowest = runs(envelope(columns));
  for (const [half, extra] of [["a", ""], ["b", " st-bad"]]) {
    out += `<g clip-path="url(#${clip}-${half})">`;
    for (const run of lowest) out += `<path class="st-lowest${extra}" d="${path(run)}"/>`;
    for (const line of lines) {
      for (const run of runs(line.places)) {
        out += `<path class="st-line st-s${line.k}${extra}" stroke-dasharray="${DASHES[line.k]}" d="${path(run)}"/>`;
      }
    }
    out += "</g>";
  }
  for (const line of lines) {
    for (const p of line.places) {
      if (p) out += `<circle class="st-dot st-s${line.k}${p[1] > one + 0.5 ? " st-bad" : ""}" cx="${n1(p[0])}" cy="${n1(p[1])}" r="2.2"/>`;
    }
  }
  const found = read.answer?.found;
  if (found !== null && found !== undefined) {
    const x = X(found);
    out += `<line class="st-found" x1="${n1(x)}" x2="${n1(x)}" y1="${inner.y0}" y2="${inner.y1}"/>`;
    const words = valueText(found, variable.unit);
    const end = x + 6 + fieldOf(words) > inner.x1;
    out += text(end ? x - 6 : x + 6, inner.y0 + 10, words, "st-strong", end ? "end" : "start");
    obstacles.push({ x0: end ? x - 6 - fieldOf(words) : x + 6, x1: end ? x - 6 : x + 6 + fieldOf(words), y0: inner.y0, y1: inner.y0 + 13 });
  }

  const labels = placeLabels(lines, inner, one, obstacles);
  for (const { x, y, words, anchor, red, k } of labels.placed) {
    out += text(x, y, words, `st-label st-s${k}${red ? " st-bad" : ""}`, anchor);
  }
  // Where a search found parts that run into each other.
  const hit = (done.hit ?? []).filter((v) => v >= low && v <= high);
  for (const v of hit) out += `<path class="st-hit" d="M${n1(X(v) - 4)} ${n1(inner.y1 - 9)}l8 8m0 -8l-8 8"/>`;
  if (hit.length) out += text(Math.min(...hit.map(X)) + 8, inner.y1 - 3, "parts run into each other", "st-label st-bad");
  const picked = xs.indexOf(done.chosen?.[key]);
  if (picked >= 0) {
    const x = X(xs[picked]);
    out += `<line class="st-picked-line" x1="${n1(x)}" x2="${n1(x)}" y1="${inner.y0}" y2="${inner.y1}"/>`;
    for (const line of lines) {
      const at = line.places[picked];
      if (at) out += `<circle class="st-dot st-s${line.k}${at[1] > one + 0.5 ? " st-bad" : ""}" cx="${n1(at[0])}" cy="${n1(at[1])}" r="4.5"/>`;
    }
  }
  out += `<g class="st-cross"></g></svg>`;

  const clampI = (i) => Math.min(xs.length - 1, Math.max(0, i));
  return {
    svg: out,
    unplaced: labels.unplaced,
    title: `Reserve of each failure against ${variable.label.toLowerCase()}`,
    start: () => ({ i: clampI(xs.indexOf(variable.now)) }),
    move: (cursor, dx) => ({ i: clampI((cursor.i ?? 0) + dx) }),
    at(cursor) {
      let i = cursor.i;
      if (i === undefined) {
        i = 0;
        xs.forEach((v, j) => Math.abs(X(v) - cursor.px) < Math.abs(X(xs[i]) - cursor.px) && (i = j));
      }
      i = clampI(i);
      const x = X(xs[i]);
      const here = lines.map((l) => ({ l, v: l.values[i] })).filter((r) => r.v !== null && !read.gaps[i]).sort((a, b) => a.v - b.v);
      let cross = `<line x1="${n1(x)}" x2="${n1(x)}" y1="${inner.y0}" y2="${inner.y1}"/>`;
      for (const { l, v } of here) cross += `<circle cx="${n1(x)}" cy="${n1(Y(v))}" r="4" class="st-s${l.k}${v < 1 ? " st-bad" : ""}"/>`;
      const rows = here.map(({ l, v }) => `<tr><td><svg width="22" height="6" aria-hidden="true"><path class="st-line st-s${l.k}${v < 1 ? " st-bad" : ""}" stroke-dasharray="${DASHES[l.k]}" d="M0 3H22"/></svg></td><th scope="row">${esc(l.label)}</th><td class="${v < 1 ? "fails" : ""}">${times(v)}</td></tr>`).join("");
      return {
        cursor: { i }, x, y: cursor.py ?? inner.y0 + 40, cross, values: { [key]: xs[i] },
        html: `<b>${esc(valueText(xs[i], variable.unit))}</b>${read.gaps[i] ? `<p>${esc(read.gaps[i])}</p>` : `<table class="num">${rows}</table>`}<p class="quiet">Click to choose this value</p>`,
      };
    },
  };
}

/**
 * A name on each line, beside it where there is room: clear of the other names, of every line
 * and of the line at 1, and nearer its own line than any other.
 */
export function placeLabels(lines, inner, one, obstacles = []) {
  const taken = [...obstacles];
  const placed = [], unplaced = [];
  // Every few pixels of every line, to keep names off them.
  const marks = [];
  for (const line of lines) {
    for (const run of runs(line.places)) {
      for (let i = 0; i + 1 < run.length; i++) {
        const [[ax, ay], [bx, by]] = [run[i], run[i + 1]];
        const steps = Math.ceil((bx - ax) / 3) || 1;
        for (let j = 0; j <= steps; j++) marks.push([ax + ((bx - ax) * j) / steps, ay + ((by - ay) * j) / steps, line.k]);
      }
      if (run.length === 1) marks.push([...run[0], line.k]);
    }
  }
  for (let x = inner.x0; x <= inner.x1; x += 4) marks.push([x, one, -1]);
  const heightAt = (line, x) => {
    for (const run of runs(line.places)) {
      for (let i = 0; i + 1 < run.length; i++) {
        const [[ax, ay], [bx, by]] = [run[i], run[i + 1]];
        if (x >= ax - 0.01 && x <= bx + 0.01) return ay + ((by - ay) * (x - ax)) / (bx - ax || 1);
      }
    }
    return null;
  };
  for (const line of lines) {
    const words = line.label.charAt(0).toLowerCase() + line.label.slice(1);
    const w = fieldOf(words);
    let best = null;
    for (let share = 1; share >= 0; share -= 0.025) {
      const x = inner.x0 + share * (inner.x1 - inner.x0);
      // The name ends at x, or starts there near the left edge.
      const anchor = x - w >= inner.x0 ? "end" : "start";
      const x0 = anchor === "end" ? x - w : x;
      if (x0 + w > inner.x1 + 1) continue;
      for (const [dy, side] of [[-7, 0], [15, 1], [-18, 2], [26, 3]]) {
        const near = [x0 + 2, x0 + w / 2, x0 + w - 2].map((at) => heightAt(line, at));
        if (near.some((y) => y === null)) continue;
        const base = (dy < 0 ? Math.min(...near) : Math.max(...near)) + dy;
        const box = { x0, x1: x0 + w, y0: base - 10, y1: base + 3 };
        if (box.y0 < inner.y0 - 6 || box.y1 > inner.y1 || taken.some((t) => overlap(t, box))) continue;
        let cost = (1 - share) * 30 + side * 6;
        for (const [mx, my, k] of marks) {
          if (mx < box.x0 - 1 || mx > box.x1 + 1) continue;
          if (my > box.y0 - 1 && my < box.y1 + 1) cost += 40;
          else if (k !== line.k && k >= 0 && my > box.y0 - 7 && my < box.y1 + 7) cost += 1.5;
        }
        const slope = Math.max(...near) - Math.min(...near);
        cost += slope / 4;
        if (!best || cost < best.cost) best = { cost, box, x: anchor === "end" ? x : x0, y: base, anchor };
      }
    }
    if (!best) {
      unplaced.push(line.label);
      continue;
    }
    taken.push(best.box);
    const under = line.places.filter(Boolean).filter(([px]) => px >= best.box.x0 - 20 && px <= best.box.x1 + 20);
    placed.push({ x: best.x, y: best.y, words, anchor: best.anchor, k: line.k, red: under.length > 0 && under.every(([, py]) => py > one + 0.5), box: best.box });
  }
  return { placed, unplaced };
}

// ------------------------------------------------------------------ the map

/** The reserves at one tested place: {name of the failure: reserve}, copies as one. */
function node(p) {
  if (!p || p.gap) return null;
  const v = {};
  for (const { reserve, title } of Object.values(p.results)) {
    const name = title.replace(/ \d+\b/g, "").replace(/\b(\w+) \1\b/gi, "$1").replace(" past its limit", " out");
    if (!(name in v) || reserve < v[name]) v[name] = reserve;
  }
  return Object.keys(v).length ? v : null;
}

/** The colour of a reserve: the program's own scale, mixed into the pane so that ink reads on it. */
export const paint = (reserve, share = reserve < 1 ? 50 : 24) => `color-mix(in srgb, rgb(${ramp(risk(reserve)).map(Math.round).join(", ")}) ${share}%, var(--panel))`;

export const HOLDS = "all that was checked holds";

/** The largest block of cells that are all in `cells` ("i j"), as {i, j, w, h}. */
function block(cells, nx, ny, fits) {
  let best = null;
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      for (let w = 1; i + w <= nx; w++) {
        for (let h = 1; j + h <= ny; h++) {
          let all = true;
          for (let a = i; a < i + w; a++) for (let b = j; b < j + h; b++) all &&= cells.has(`${a} ${b}`);
          if (!all || !fits(w, h)) continue;
          if (!best || w * h > best.w * best.h || (w * h === best.w * best.h && w > best.w)) best = { i, j, w, h };
        }
      }
    }
  }
  return best;
}

/** `words` in at most `most` rows of at most `room` pixels, or null. */
function wrap(words, room, most) {
  for (let rows = 1; rows <= most; rows++) {
    const goal = Math.ceil(words.length / rows);
    const out = [""];
    for (const word of words.split(" ")) {
      const joined = out.at(-1) ? `${out.at(-1)} ${word}` : word;
      if (out.at(-1) && joined.length > goal && out.length < rows) out.push(word);
      else out[out.length - 1] = joined;
    }
    if (out.every((row) => fieldOf(row) + 8 <= room)) return out;
  }
  return null;
}

/**
 * A map of two values: one cell for each place that was tested, in its own colour. Nothing is
 * drawn between the places, so a line runs along the edge between two cells and says no more.
 */
export function mapDrawing(done, width, height) {
  const { variable: across, up, points, xs, ys, chosen } = done;
  const found = new Map(points.map((p) => [`${p.at[across.key]} ${p.at[up.key]}`, p]));
  const have = (i, j) => found.get(`${xs[i]} ${ys[j]}`);
  const [nx, ny] = [xs.length, ys.length];
  const left = 52, right = 10, top = 26, bottom = 34;
  const cw = (width - left - right) / nx;
  const ch = (height - top - bottom) / ny;
  const X = (i) => left + i * cw; // the left edge of a column
  const Y = (j) => height - bottom - (j + 1) * ch; // the upper edge of a row

  const cells = new Map(); // "i j" -> {low, name}
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      const v = node(have(i, j));
      if (!v) continue;
      const [name, low] = Object.entries(v).sort((a, b) => a[1] - b[1])[0];
      const at = { [across.key]: xs[i], [up.key]: ys[j] };
      // A search at one size holds for every cell of that size; one with no size, for all.
      const hit = (done.hit ?? []).some((v) => Object.entries(v).every(([k, x]) => at[k] === x));
      cells.set(`${i} ${j}`, { i, j, low, hit, name: low < 1 ? name.charAt(0).toLowerCase() + name.slice(1) : hit ? "parts run into each other" : HOLDS });
    }
  }

  let out = `<svg class="st-svg num" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">`;
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      const c = cells.get(`${i} ${j}`);
      const p = have(i, j);
      const at = `x="${n1(X(i))}" y="${n1(Y(j))}" width="${n1(cw)}" height="${n1(ch)}"`;
      out += `<rect class="${c ? "st-cell" : p?.gap ? "st-cell st-gap" : "st-cell st-empty-cell"}" ${at}${c ? ` style="fill:${paint(c.low)}"` : ""}/>`;
    }
  }

  // The lines, along the edges between cells: where 1× is passed, where 1.5× is, and where
  // only the failure that is nearest changes.
  const kinds = { one: [], goal: [], border: [] };
  const edge = (a, b, ends) => {
    if (!a || !b) return;
    if ((a.low < 1) !== (b.low < 1)) kinds.one.push(ends);
    else if ((a.low < 1.5) !== (b.low < 1.5)) kinds.goal.push(ends);
    else if (a.name !== b.name) kinds.border.push(ends);
  };
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      const c = cells.get(`${i} ${j}`);
      edge(c, cells.get(`${i + 1} ${j}`), [[X(i + 1), Y(j) + ch], [X(i + 1), Y(j)]]);
      edge(c, cells.get(`${i} ${j + 1}`), [[X(i), Y(j)], [X(i) + cw, Y(j)]]);
    }
  }
  for (const [kind, list] of Object.entries(kinds)) {
    const cls = { one: "st-contour", goal: "st-goal", border: "st-border" }[kind];
    if (list.length) out += `<path class="${cls}" d="${list.map((e) => path(e)).join("")}"/>`;
  }

  // The number in each cell.
  const small = ch < 30 || cw < 36;
  if (cw >= 28 && ch >= 13) {
    for (const c of cells.values()) {
      out += text(X(c.i) + cw / 2, Y(c.j) + (small ? ch / 2 + 4 : ch - 5), times(c.low), "st-number", "middle");
    }
  }

  // The name of each region, once, in its largest block of cells.
  const unplaced = [];
  const names = [...new Set([...cells.values()].map((c) => c.name))];
  // A cross on each cell where parts collide, under the names; none where all do, which the names say.
  if ([...cells.values()].some((c) => !c.hit)) {
    for (const c of cells.values()) {
      if (c.hit) out += `<path class="st-hit" d="M${n1(X(c.i) + cw - 11)} ${n1(Y(c.j) + 3)}l8 8m0 -8l-8 8"/>`;
    }
  }

  // A name stands within one row of cells, above the numbers there, so that it covers none.
  const lines = Math.floor((ch - 17) / 13);
  const marked = `${xs.indexOf(across.now)} ${ys.indexOf(up.now)}`; // says "now" where the name would go
  for (const name of names) {
    const own = new Set([...cells].filter(([k, c]) => c.name === name && !(cw >= 72 && k === marked)).map(([k]) => k));
    const spot = !small && lines > 0 && block(own, nx, ny, (w, h) => h === 1 && Boolean(wrap(name, w * cw, lines)));
    if (!spot) {
      unplaced.push(name);
      continue;
    }
    const x = X(spot.i) + (spot.w * cw) / 2;
    wrap(name, spot.w * cw, lines).forEach((row, k) => (out += text(x, Y(spot.j) + 12 + k * 13, row, "st-label st-strong", "middle")));
  }
  // The values, under each column and beside each row.
  const every = Math.ceil(44 / cw);
  xs.forEach((v, i) => i % every === 0 && (out += text(X(i) + cw / 2, height - bottom + 14, valueText(inchShown(v, across.unit), ""), v === across.now ? "st-strong" : "", "middle")));
  const skip = Math.ceil(14 / ch);
  ys.forEach((v, j) => j % skip === 0 && (out += text(left - 7, Y(j) + ch / 2 + 4, valueText(inchShown(v, up.unit), ""), v === up.now ? "st-strong" : "", "end")));
  out += text(width - right, height - 4, `${across.label}, ${UNITS[across.unit] ?? across.unit}`, "", "end");
  out += `<text transform="translate(12 ${top}) rotate(-90)" text-anchor="end">${esc(`${up.label}, ${UNITS[up.unit] ?? up.unit}`)}</text>`;

  // The key: the scale of colours, then what each line means.
  let kx = left;
  for (const [reserve, word] of [[0.9, "under 1×"], [1.2, "1×"], [2, "2×"], [4, "4×"], [10, "10×"]]) {
    out += `<rect x="${n1(kx)}" y="6" width="22" height="11" style="fill:${paint(reserve)}"/>` + text(kx + 26, 15.5, word);
    kx += 34 + fieldOf(word);
  }
  kx += 14;
  for (const [cls, word] of [["st-contour", "1× is passed"], ["st-goal", "1.5× is passed"], ["st-border", "another is nearest"]]) {
    if (kx + 30 + fieldOf(word) > width) break;
    out += `<path class="${cls}" d="M${n1(kx)} 11.5h20"/>` + text(kx + 25, 15.5, word);
    kx += 40 + fieldOf(word);
  }

  // The present design, and the place that is chosen.
  const [hi, hj] = [xs.indexOf(across.now), ys.indexOf(up.now)];
  if (hi >= 0 && hj >= 0) {
    out += `<rect class="st-here" x="${n1(X(hi) + 3)}" y="${n1(Y(hj) + 3)}" width="${n1(cw - 6)}" height="${n1(ch - 6)}"/>`;
    if (!small && cw >= 72) out += text(X(hi) + 7, Y(hj) + 14, "now", "st-number");
  }
  const [ci, cj] = chosen ? [xs.indexOf(chosen[across.key]), ys.indexOf(chosen[up.key])] : [-1, -1];
  if (ci >= 0 && cj >= 0) out += `<rect class="st-chosen" x="${n1(X(ci) + 1)}" y="${n1(Y(cj) + 1)}" width="${n1(cw - 2)}" height="${n1(ch - 2)}"/>`;
  out += `<g class="st-cross"></g></svg>`;

  const clamp = (v, n) => Math.min(n - 1, Math.max(0, v));
  return {
    svg: out,
    unplaced,
    title: `Map of ${across.label.toLowerCase()} against ${up.label.toLowerCase()}`,
    start: () => ({ i: Math.max(0, hi), j: Math.max(0, hj) }),
    move: (cursor, dx, dy) => ({ i: clamp((cursor.i ?? 0) + dx, nx), j: clamp((cursor.j ?? 0) + dy, ny) }),
    at(cursor) {
      const i = cursor.i ?? clamp(Math.floor((cursor.px - left) / cw), nx);
      const j = cursor.j ?? clamp(Math.floor((height - bottom - cursor.py) / ch), ny);
      const p = have(i, j);
      const cross = `<rect x="${n1(X(i))}" y="${n1(Y(j))}" width="${n1(cw)}" height="${n1(ch)}"/>`;
      const lowest = node(p) ? Object.entries(node(p)).sort((a, b) => a[1] - b[1]).slice(0, 3) : [];
      const body = !p ? "<p>Not worked out yet</p>" : p.gap ? `<p>${esc(p.gap)}</p>`
        : `<table class="num">${lowest.map(([name, r]) =>
          `<tr><th scope="row">${esc(name)}</th><td class="${r < 1 ? "fails" : ""}">${times(Number(r.toPrecision(5)))}</td></tr>`).join("")}</table>`;
      return {
        cursor: { i, j }, x: X(i) + cw / 2, y: Y(j) + ch / 2, cross, values: { [across.key]: xs[i], [up.key]: ys[j] },
        html: `<b>${esc(valueText(xs[i], across.unit))}, ${esc(valueText(ys[j], up.unit))}</b>${body}<p class="quiet">Click to choose these values</p>`,
      };
    },
  };
}

// ------------------------------------------------------------------ materials, side by side

/** One bar for each material: how far the lowest reserve reaches, and what sets it. */
export function barsDrawing(done, width, height) {
  const { rows, chosen } = done;
  const names = Math.min(120, Math.max(...rows.map((r) => fieldOf(r.material))) + 8);
  const top = 20, bottom = 4;
  const step = Math.min(30, (height - top - bottom) / rows.length);
  const bar = Math.max(6, Math.min(16, step - 4));
  const words = Math.min(330, width * 0.42);
  const x0 = names + 8, x1 = width - words - 10;
  const X = (r) => x0 + (Math.log(Math.min(10, Math.max(0.1, r)) / 0.1) / Math.log(100)) * (x1 - x0);
  let out = `<svg class="st-svg num" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">`;
  for (const level of [0.1, 0.3, 1, 3, 10]) {
    out += `<line class="${level === 1 ? "st-one" : "st-grid"}" x1="${n1(X(level))}" x2="${n1(X(level))}" y1="${top - 4}" y2="${n1(top + step * rows.length)}"/>`;
    out += text(X(level), 11, `${level}×`, level === 1 ? "st-strong" : "", "middle");
  }
  out += text(x1 + 28, 11, "Nearest to failing");
  rows.forEach((r, k) => {
    const y = top + k * step;
    const mid = y + step / 2 + 4;
    if (chosen === r.material) out += `<rect class="st-picked" x="0" y="${n1(y)}" width="${width}" height="${n1(step)}"/>`;
    out += text(names, mid, r.material, r.now ? "st-strong" : "", "end");
    if (r.reserve !== null) {
      out += `<rect x="${x0}" y="${n1(y + (step - bar) / 2)}" width="${n1(Math.max(2, X(r.reserve) - x0))}" height="${bar}" style="fill:${paint(r.reserve, 85)}"/>`;
      out += text(X(r.reserve) + (X(r.reserve) > x1 - 40 ? -5 : 5), mid, times(r.reserve), "st-label", X(r.reserve) > x1 - 40 ? "end" : "start");
    }
    let said = r.reserve === null ? r.note : `${r.by}${r.more ? `, and ${r.more} more not assessed` : ""}`;
    const most = Math.floor((words - 16) / 5.7);
    if (said.length > most) said = `${said.slice(0, most - 1)}…`;
    out += text(x1 + 12, mid, said, r.reserve !== null && r.reserve < 1 ? "st-bad" : "");
  });
  out += `<g class="st-cross"></g></svg>`;
  const clamp = (k) => Math.min(rows.length - 1, Math.max(0, k));
  return {
    svg: out,
    unplaced: [],
    title: "Lowest reserve with each material",
    start: () => ({ i: Math.max(0, rows.findIndex((r) => r.now)) }),
    move: (cursor, dx, dy) => ({ i: clamp((cursor.i ?? 0) + (dx || -dy)) }),
    at(cursor) {
      const i = clamp(cursor.i ?? Math.floor((cursor.py - top) / step));
      const r = rows[i];
      return {
        cursor: { i }, x: x0 + 40, y: top + i * step + step / 2,
        cross: `<rect x="0" y="${n1(top + i * step)}" width="${width}" height="${n1(step)}"/>`,
        values: { material: r.material },
        html: `<b>${esc(r.material)}</b><p>${r.reserve === null ? esc(r.note) : `${esc(r.by)}, ${times(r.reserve)}`}</p>${
          r.missed.length ? `<p>Not assessed: ${esc(r.missed.join("; "))}</p>` : ""}<p class="quiet">Click to choose</p>`,
      };
    },
  };
}
