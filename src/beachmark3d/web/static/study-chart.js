// The two drawings of the Study workspace, as SVG text: curves of reserve against one value, and
// a map of two. No DOM: each gives {svg, title, at(cursor), move(cursor, dx, dy), start()} for
// the crosshair. Lines are ink and greys told apart by dash and by the name on them; red is
// what fails.

import { esc, times } from "./text.js";
import { ramp } from "./theme.js";

const UNITS = { degC: "°C", "N*m": "N·m" };

export function valueText(x, unit) {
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
  ticks.forEach((t) => (out += text(X(t), inner.y1 + 14, valueText(t, ""), "", "middle")));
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
        html: `<b>${esc(valueText(xs[i], variable.unit))}</b>${read.gaps[i] ? `<p>${esc(read.gaps[i])}</p>` : `<table class="num">${rows}</table>`}<p class="quiet">Click to use this value</p>`,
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

/** The reserves at each place of the net: {key: log of reserve}, copies as one. */
function node(p) {
  if (!p || p.gap) return null;
  const v = {};
  for (const { reserve, title } of Object.values(p.results)) {
    const name = title.replace(/ \d+\b/g, "").replace(/\b(\w+) \1\b/gi, "$1").replace(" past its limit", " out");
    const log = Math.log(Math.max(reserve, 1e-3));
    if (!(name in v) || log < v[name]) v[name] = log;
  }
  return Object.keys(v).length ? v : null;
}

/** Keep the part of a polygon where f <= 0, f being straight across it. */
function cut(polygon, f) {
  const out = [];
  polygon.forEach((a, i) => {
    const b = polygon[(i + 1) % polygon.length];
    const [fa, fb] = [f(a), f(b)];
    if (fa <= 0) out.push(a);
    if ((fa < 0 && fb > 0) || (fa > 0 && fb < 0)) {
      const t = fa / (fa - fb);
      const v = {};
      for (const k in a.v) v[k] = a.v[k] + (b.v[k] - a.v[k]) * t;
      out.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, v });
    }
  });
  return out;
}

export const BANDS = [
  { to: 0.7, ramp: 1, alpha: 0.62, word: "under 0.7×" },
  { to: 1, ramp: 1, alpha: 0.36, word: "0.7 to 1×" },
  { to: 1.5, ramp: 0.74, alpha: 0.42, word: "1 to 1.5×" },
  { to: 3, ramp: 0.56, alpha: 0.28, word: "1.5 to 3×" },
  { to: Infinity, ramp: 0.05, alpha: 0.34, word: "over 3×" },
];
// Opaque, mixed with the panel, so that pieces can be edged to hide the seams between them.
const paint = (band) => `color-mix(in srgb, rgb(${ramp(band.ramp).map(Math.round).join(",")}) ${band.alpha * 100}%, var(--panel))`;

/** The blocks of the net that can be drawn: fine where all of it is known, else coarse. */
export function quads(xs, ys, have) {
  const mid = (n) => Math.floor((n - 1) / 2);
  const spans = (n) => [[0, mid(n)], [mid(n), n - 1]];
  const out = [];
  for (const [i0, i1] of spans(xs.length)) {
    for (const [j0, j1] of spans(ys.length)) {
      let all = true;
      for (let i = i0; i <= i1; i++) for (let j = j0; j <= j1; j++) all &&= have(i, j) !== undefined;
      if (all) {
        for (let i = i0; i < i1; i++) for (let j = j0; j < j1; j++) out.push([i, i + 1, j, j + 1]);
      } else if ([[i0, j0], [i1, j0], [i1, j1], [i0, j1]].every(([i, j]) => have(i, j) !== undefined)) out.push([i0, i1, j0, j1]);
    }
  }
  return out;
}

export function mapDrawing(done, width, height) {
  const { variable: across, up, points, xs, ys } = done;
  const found = new Map(points.map((p) => [`${p.at[across.key]} ${p.at[up.key]}`, p]));
  const have = (i, j) => found.get(`${xs[i]} ${ys[j]}`);
  const left = 44, right = 14, top = 24, bottom = 32;
  const inner = { x0: left, x1: width - right, y0: top, y1: height - bottom };
  const X = (v) => inner.x0 + ((v - xs[0]) / (xs.at(-1) - xs[0])) * (inner.x1 - inner.x0);
  const Y = (v) => inner.y1 - ((v - ys[0]) / (ys.at(-1) - ys[0])) * (inner.y1 - inner.y0);

  const triangles = [];
  for (const [i0, i1, j0, j1] of quads(xs, ys, have)) {
    const corners = [[i0, j0], [i1, j0], [i1, j1], [i0, j1]].map(([i, j]) => ({ x: X(xs[i]), y: Y(ys[j]), v: node(have(i, j)) }));
    if (corners.some((c) => !c.v)) continue;
    const keys = Object.keys(corners[0].v).filter((k) => corners.every((c) => k in c.v));
    if (!keys.length) continue;
    for (const c of corners) c.v = Object.fromEntries(keys.map((k) => [k, c.v[k]]));
    const middle = {
      x: (corners[0].x + corners[2].x) / 2, y: (corners[0].y + corners[2].y) / 2,
      v: Object.fromEntries(keys.map((k) => [k, corners.reduce((s, c) => s + c.v[k], 0) / 4])),
    };
    corners.forEach((c, i) => triangles.push([c, corners[(i + 1) % 4], middle]));
  }

  let out = `<svg class="st-svg num" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">`;
  let contour = "", goal = "", borders = "";
  const fills = BANDS.map(() => "");
  const near = (a, b) => Math.abs(a - b) < 1e-9;
  for (const triangle of triangles) {
    for (const key of Object.keys(triangle[0].v)) {
      // The part of the triangle where this failure is the lowest.
      let ruled = triangle;
      for (const other of Object.keys(triangle[0].v)) {
        if (other !== key && ruled.length) ruled = cut(ruled, (p) => p.v[key] - p.v[other] - (other < key ? -1e-12 : 1e-12));
      }
      if (ruled.length < 3) continue;
      let from = -Infinity;
      BANDS.forEach((band, b) => {
        const to = Math.log(band.to);
        let piece = ruled;
        if (from > -Infinity) piece = cut(piece, (p) => from - p.v[key]);
        if (to < Infinity && piece.length) piece = cut(piece, (p) => p.v[key] - to);
        if (piece.length > 2) fills[b] += `${path(piece.map((p) => [p.x, p.y]))}Z`;
        from = to;
      });
      ruled.forEach((a, i) => {
        const b = ruled[(i + 1) % ruled.length];
        const twin = Object.keys(a.v).some((o) => o !== key && Math.abs(a.v[o] - a.v[key]) < 1e-7 && Math.abs(b.v[o] - b.v[key]) < 1e-7);
        if (twin && (a.v[key] < 0 || b.v[key] < 0)) borders += path([[a.x, a.y], [b.x, b.y]]);
      });
      for (const [level, keep] of [[0, "one"], [Math.log(1.5), "goal"]]) {
        const piece = cut(ruled, (p) => p.v[key] - level);
        piece.forEach((a, i) => {
          const b = piece[(i + 1) % piece.length];
          if (near(a.v[key], level) && near(b.v[key], level)) {
            const d = path([[a.x, a.y], [b.x, b.y]]);
            if (keep === "one") contour += d;
            else goal += d;
          }
        });
      }
    }
  }
  fills.forEach((d, b) => d && (out += `<path style="fill:${paint(BANDS[b])};stroke:${paint(BANDS[b])};stroke-width:0.8" d="${d}"/>`));
  out += `<path class="st-border" d="${borders}"/><path class="st-goal" d="${goal}"/><path class="st-contour" d="${contour}"/>`;
  out += `<rect class="st-frame" x="${inner.x0}" y="${inner.y0}" width="${inner.x1 - inner.x0}" height="${inner.y1 - inner.y0}"/>`;

  // The key to the colours.
  let kx = inner.x0;
  for (const band of BANDS) {
    if (kx + 16 + fieldOf(band.word) > inner.x1) break;
    out += `<rect x="${n1(kx)}" y="4" width="11" height="11" style="fill:${paint(band)}"/>` + text(kx + 15, 13.5, band.word);
    kx += 27 + fieldOf(band.word);
  }

  for (const t of axis(xs[0], xs.at(-1), Math.floor((inner.x1 - inner.x0) / 70))) out += text(X(t), inner.y1 + 14, valueText(t, ""), "", "middle");
  for (const t of axis(ys[0], ys.at(-1), Math.floor((inner.y1 - inner.y0) / 36))) out += text(inner.x0 - 6, Y(t) + 4, valueText(t, ""), "", "end");
  out += text(inner.x1, height - 4, `${across.label}, ${UNITS[across.unit] ?? across.unit}`, "", "end");
  out += `<text transform="translate(11 ${inner.y0}) rotate(-90)" text-anchor="end">${esc(`${up.label}, ${UNITS[up.unit] ?? up.unit}`)}</text>`;

  // The present design.
  const taken = [];
  const here = across.now >= xs[0] && across.now <= xs.at(-1) && up.now >= ys[0] && up.now <= ys.at(-1);
  if (here) {
    const [x, y] = [X(across.now), Y(up.now)];
    out += `<path class="st-here" d="M${n1(x - 6)} ${n1(y)}H${n1(x + 6)}M${n1(x)} ${n1(y - 6)}V${n1(y + 6)}"/>`;
    out += text(x + 6, y - 5, "now", "st-label st-strong");
    taken.push({ x0: x - 8, x1: x + 8 + fieldOf("now"), y0: y - 18, y1: y + 8 });
  }
  const named = regionLabels(triangles, inner, taken);
  for (const { x, y, rows } of named.placed) {
    rows.forEach((words, i) => (out += text(x, y + i * 13, words, "st-label st-strong", "middle")));
  }
  out += `<g class="st-cross"></g></svg>`;

  const clamp = (v, n) => Math.min(n - 1, Math.max(0, v));
  const nearest = (list, scale, at) => list.reduce((best, v, i) => (Math.abs(scale(v) - at) < Math.abs(scale(list[best]) - at) ? i : best), 0);
  return {
    svg: out,
    unplaced: named.unplaced,
    title: `Map of ${across.label.toLowerCase()} against ${up.label.toLowerCase()}`,
    start: () => ({ i: nearest(xs, X, X(across.now)), j: nearest(ys, Y, Y(up.now)) }),
    move: (cursor, dx, dy) => ({ i: clamp((cursor.i ?? 0) + dx, xs.length), j: clamp((cursor.j ?? 0) + dy, ys.length) }),
    at(cursor) {
      const i = cursor.i ?? nearest(xs, X, cursor.px);
      const j = cursor.j ?? nearest(ys, Y, cursor.py);
      const [x, y] = [X(xs[i]), Y(ys[j])];
      const p = have(i, j);
      const cross = `<line x1="${n1(x)}" x2="${n1(x)}" y1="${inner.y0}" y2="${inner.y1}"/><line x1="${inner.x0}" x2="${inner.x1}" y1="${n1(y)}" y2="${n1(y)}"/><circle cx="${n1(x)}" cy="${n1(y)}" r="4"/>`;
      const lowest = node(p) ? Object.entries(node(p)).sort((a, b) => a[1] - b[1]).slice(0, 3) : [];
      const body = !p ? "<p>Not worked out yet</p>" : p.gap ? `<p>${esc(p.gap)}</p>`
        : `<table class="num">${lowest.map(([name, log]) => {
          const r = Math.exp(log);
          return `<tr><th scope="row">${esc(name)}</th><td class="${r < 1 ? "fails" : ""}">${times(Number(r.toPrecision(5)))}</td></tr>`;
        }).join("")}</table>`;
      return {
        cursor: { i, j }, x, y, cross, values: { [across.key]: xs[i], [up.key]: ys[j] },
        html: `<b>${esc(valueText(xs[i], across.unit))}, ${esc(valueText(ys[j], up.unit))}</b>${body}<p class="quiet">Click to use these values</p>`,
      };
    },
  };
}

/** What is at a place of the drawing: the lowest failure there, or that nothing fails. */
function regionAt(triangles, x, y) {
  for (const [a, b, c] of triangles) {
    const d = (b.y - c.y) * (a.x - c.x) + (c.x - b.x) * (a.y - c.y);
    const u = ((b.y - c.y) * (x - c.x) + (c.x - b.x) * (y - c.y)) / d;
    const v = ((c.y - a.y) * (x - c.x) + (a.x - c.x) * (y - c.y)) / d;
    const w = 1 - u - v;
    if (u < -1e-6 || v < -1e-6 || w < -1e-6) continue;
    let low = null, by = "";
    for (const k in a.v) {
      const value = u * a.v[k] + v * b.v[k] + w * c.v[k];
      if (low === null || value < low) [low, by] = [value, k];
    }
    return low < 0 ? by : "all that was checked holds";
  }
  return null;
}

/** The name of each region, in the middle of the widest place that holds it. */
function regionLabels(triangles, inner, taken) {
  const nx = 48, ny = 32;
  const cells = [];
  for (let i = 0; i <= nx; i++) {
    for (let j = 0; j <= ny; j++) {
      const x = inner.x0 + 1 + ((inner.x1 - inner.x0 - 2) * i) / nx;
      const y = inner.y0 + 1 + ((inner.y1 - inner.y0 - 2) * j) / ny;
      cells.push({ x, y, is: regionAt(triangles, x, y) });
    }
  }
  const size = new Map();
  for (const c of cells) if (c.is) size.set(c.is, (size.get(c.is) ?? 0) + 1);
  const placed = [], unplaced = [];
  for (const [name] of [...size].sort((a, b) => b[1] - a[1])) {
    const words = name.charAt(0).toLowerCase() + name.slice(1);
    const split = words.split(" ");
    const half = Math.ceil(split.length / 2);
    const forms = [[words], ...(split.length > 2 ? [[split.slice(0, half).join(" "), split.slice(half).join(" ")]] : [])];
    const others = cells.filter((c) => c.is !== name);
    let best = null;
    for (const rows of forms) {
      const w = Math.max(...rows.map(fieldOf)) + 6;
      const h = rows.length * 13 + 3;
      for (const c of cells) {
        if (c.is !== name) continue;
        const box = { x0: c.x - w / 2, x1: c.x + w / 2, y0: c.y - h / 2, y1: c.y + h / 2 };
        if (box.x0 < inner.x0 || box.x1 > inner.x1 || box.y0 < inner.y0 || box.y1 > inner.y1 || taken.some((t) => overlap(t, box))) continue;
        const inside = [box.x0, c.x, box.x1].every((x) => [box.y0, c.y, box.y1].every((y) => regionAt(triangles, x, y) === name));
        if (!inside) continue;
        let room = Math.min(c.x - inner.x0 - w / 2, inner.x1 - c.x - w / 2) / 2 + Math.min(c.y - inner.y0 - h / 2, inner.y1 - c.y - h / 2) / 2;
        for (const o of others) {
          room = Math.min(room, Math.hypot(Math.max(0, Math.abs(o.x - c.x) - w / 2), Math.max(0, Math.abs(o.y - c.y) - h / 2)));
        }
        if (!best || room > best.room + (rows.length > best.rows.length ? 14 : 0)) best = { room, rows, box, x: c.x, y: box.y0 + 11 };
      }
    }
    if (best) {
      taken.push(best.box);
      placed.push(best);
    } else if (size.get(name) > 6) unplaced.push(words);
  }
  return { placed, unplaced };
}
