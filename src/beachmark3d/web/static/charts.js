// Small chart helpers that return markup. Shapes are placed in percentages or in a stretched
// viewBox with non-scaling strokes, so they stay sharp at any width and pixel ratio, and every
// colour comes from a CSS class.

import { esc, fmt, percent, duration, unit as printed } from "./text.js";
import { rampCss, risk } from "./theme.js";

/** Where `x` sits between `lo` and `hi` on a log scale, 0 to 1, held inside the ends. */
export function logPosition(x, lo, hi) {
  if (!(x > lo)) return 0;
  return Math.min(1, Math.log(x / lo) / Math.log(hi / lo));
}

export const logValue = (u, lo, hi) => lo * (hi / lo) ** u;

const TIME_TICKS = [
  [1 / 3600, "1 s"],
  [10 / 3600, "10 s"],
  [1 / 60, "1 min"],
  [1 / 6, "10 min"],
  [1, "1 h"],
  [10, "10 h"],
  [100, "100 h"],
  [1000, "1,000 h"],
  [1e4, "10,000 h"],
  [1e5, "100,000 h"],
  [1e6, "1,000,000 h"],
];

/** Labelled ticks of a log time axis in hours; labels closer than `gap` (0..1) are left blank. */
export function timeTicks(lo, hi, gap = 0) {
  let last = -Infinity;
  return TIME_TICKS.filter(([h]) => h >= lo * 0.999 && h <= hi * 1.001).map(([h, label]) => {
    const at = logPosition(h, lo, hi);
    const show = at - last >= gap;
    if (show) last = at;
    return { value: h, at, label: show ? label : "" };
  });
}

/** The reserve scale is the same on every row, so bars can be compared by eye. */
export const RESERVE_MIN = 0.1;
export const RESERVE_MAX = 10;
export const reserveAt = (x) => logPosition(x, RESERVE_MIN, RESERVE_MAX);

const share = (u) => `${(u * 100).toFixed(2)}%`;

/** The line at 1x, reaching past the drawing so that it joins those of the rows above and below. */
const one = (from, to) =>
  `<line class="rb-one" x1="${share(reserveAt(1))}" x2="${share(reserveAt(1))}" y1="${from}" y2="${to}"/>`;

/**
 * A gradient with the heat colours of the stretch of the scale from `a` to `b` (0 to 1), and its
 * name. Bars of the same stretch share the name and the colours.
 */
function heat(a, b) {
  const id = `rb-heat-${Math.round(a * 1000)}-${Math.round(b * 1000)}`;
  const stops = Array.from({ length: 9 }, (_, i) => {
    const colour = rampCss(risk(logValue(a + ((b - a) * i) / 8, RESERVE_MIN, RESERVE_MAX)));
    return `<stop offset="${share(i / 8)}" stop-color="${colour}"/>`;
  });
  return { id, html: `<linearGradient id="${id}">${stops.join("")}</linearGradient>` };
}

/**
 * The 5 to 95 range as a band in the heat colours and the median as a tick, against an upright
 * line at 1x. `reserve` is {low, median, high, unlimited:{...}} and `before` the median of the
 * test before.
 */
export function reserveBar(reserve, level, before) {
  const at = (key) => (reserve.unlimited?.[key] ? 1 : reserveAt(reserve[key] ?? 0));
  const word = (key) => (reserve.unlimited?.[key] ? "no limit" : fmt(reserve[key]));
  const was = before ?? null;
  const tip =
    `Reserve ${word("median")}, 5 to 95 range ${word("low")} to ${word("high")}` +
    (was === null ? "" : `, ${Number.isFinite(was) ? fmt(was) : "no limit"} before`);
  const off = reserve.unlimited?.median || reserve.median > RESERVE_MAX;
  const under = !reserve.unlimited?.median && reserve.median < RESERVE_MIN;
  const low = Math.min(at("low"), 0.985);
  const high = Math.max(at("high"), low + 0.015);
  const band = heat(low, high);
  return (
    `<svg class="rb ${level}" role="img" aria-label="${esc(tip)}. Below 1 fails.">` +
    `<title>${esc(tip)}</title>` +
    band.html +
    one(-80, 90) +
    `<rect class="rb-track" x="0" y="7" width="100%" height="4" rx="2"/>` +
    `<rect class="rb-band" fill="url(#${band.id})" x="${share(low)}" y="6" ` +
    `width="${share(high - low)}" height="6" rx="2"/>` +
    (was === null ? "" : `<svg x="${share(reserveAt(was))}" overflow="visible">` +
      `<rect class="rb-was" x="-1" y="2" width="2" height="14"/></svg>`) +
    (off || under
      ? `<svg x="${off ? "100%" : "0"}" y="9" overflow="visible"><path class="rb-mark" d="${
          off ? "M0 0l-7-6v12z" : "M0 0l7-6v12z"
        }"/></svg>`
      : `<svg x="${share(at("median"))}" overflow="visible">` +
        `<rect class="rb-mark" x="-1.5" y="1" width="3" height="16" rx="1"/></svg>`) +
    `</svg>`
  );
}

/** A small arrow on the same scale, from the reserve now to the reserve after a change. */
export function reserveMove(from, to) {
  const [a, b] = [from, to].map(reserveAt);
  const back = b < a ? "-" : "";
  return (
    `<svg class="rb rb-move" aria-hidden="true">${one(2, 16)}` +
    `<rect class="rb-track" x="0" y="8" width="100%" height="2" rx="1"/>` +
    `<line class="rb-way" x1="${share(a)}" x2="${share(b)}" y1="9" y2="9"/>` +
    `<svg x="${share(a)}" overflow="visible"><circle class="rb-from" cy="9" r="3"/></svg>` +
    `<svg x="${share(b)}" y="9" overflow="visible"><path class="rb-head" d="M${back}1 0l${back ? "" : "-"}6-4v8z"/></svg>` +
    `</svg>`
  );
}

/** Value of a periodic series sampled at the middle of equal steps, at cycle fraction `t`. */
export function sampleCycle(values, t) {
  const n = values.length;
  if (!n) return null;
  const x = (((t % 1) + 1) % 1) * n - 0.5;
  const i = Math.floor(x);
  const a = values[(i + n) % n];
  const b = values[(i + 1) % n];
  if (a === null || b === null) return a ?? b;
  return a + (b - a) * (x - i);
}

/** Range of a line strip: always holds zero, and the limit when there is one. */
export function stripRange(values, limit) {
  const all = values.filter((v) => Number.isFinite(v));
  const signed = all.some((v) => v < 0);
  if (Number.isFinite(limit)) all.push(limit, signed ? -limit : 0);
  let lo = Math.min(0, ...all);
  let hi = Math.max(0, ...all);
  if (hi === lo) hi = lo + 1;
  const pad = (hi - lo) * 0.08;
  return { lo: lo < 0 ? lo - pad : 0, hi: hi + pad };
}

/** The multiples of a round step that lie from `lo` to `hi`: two or more, and `most` at most. */
function roundTicks(lo, hi, most) {
  for (let decade = 10 ** Math.floor(Math.log10((hi - lo) / most)); ; decade *= 10) {
    for (const step of [1, 2, 2.5, 5].map((m) => m * decade)) {
      const first = Math.ceil(lo / step - 1e-6);
      const count = Math.floor(hi / step + 1e-6) - first + 1;
      if (count <= most) return { step, ticks: Array.from({ length: count }, (_, i) => (first + i) * step) };
    }
  }
}

const pct = (u) => `${(u * 100).toFixed(2)}%`;

/**
 * A line over one cycle of `period` seconds, with its axes. The cursor and the value in the
 * heading are set later by `moveStrip`.
 */
export function lineStrip({ values, limit, unit, label, period }) {
  const { lo, hi } = stripRange(values, limit);
  const y = (v) => (100 * (hi - v)) / (hi - lo);
  const n = values.length;
  let path = "";
  let pen = "M";
  // The samples sit mid-step; the value where the cycle closes carries the line to both ends.
  const seam = sampleCycle(values, 0);
  const points = [[0, seam], ...values.map((v, i) => [(i + 0.5) / n, v]), [1, seam]];
  for (const [at, v] of points) {
    if (!Number.isFinite(v)) {
      pen = "M";
      continue;
    }
    path += `${pen}${(at * 1000).toFixed(1)} ${y(v).toFixed(2)}`;
    pen = "L";
  }
  const finite = values.filter((v) => Number.isFinite(v));
  const peak = finite.length ? Math.max(...finite.map(Math.abs)) : null;
  const limits = Number.isFinite(limit) ? (lo < 0 ? [limit, -limit] : [limit]) : [];
  const u = printed(unit);
  const text =
    `${label} through one cycle, peak ${fmt(peak)} ${u}` +
    (limits.length ? `, available ${fmt(limit)} ${u}` : "");
  const line = (v, cls) => `<line class="${cls}" x1="0" x2="1000" y1="${y(v)}" y2="${y(v)}"/>`;
  const up = roundTicks(lo, hi, 4);
  const along = roundTicks(0, period, 6).ticks;
  // As many decimals as the axis can tell apart, so that the value keeps its width.
  const decimals = Math.min(4, Math.max(0, 1 - Math.floor(Math.log10(up.step))));
  // The limit is named at the end where the line leaves it more room.
  const reach = (part) => Math.max(0, ...part.filter((v) => Number.isFinite(v)));
  const side = reach(values.slice(0, n / 4)) < reach(values.slice((3 * n) / 4)) ? "start" : "end";
  return (
    `<div class="tm-plot" data-lo="${lo}" data-hi="${hi}" data-decimals="${decimals}">` +
    `<span class="tm-unit">${esc(u)}</span>` +
    `<div class="tm-head"><span class="clip">${esc(label)}</span>` +
    `<span class="num tm-value" data-unit="${esc(u)}"></span></div>` +
    `<div class="tm-y num" aria-hidden="true">` +
    up.ticks.map((v) => `<span style="top:${y(v).toFixed(2)}%">${fmt(v)}</span>`).join("") +
    `</div>` +
    `<div class="tm-area" role="img" aria-label="${esc(text)}">` +
    `<svg viewBox="0 0 1000 100" preserveAspectRatio="none">` +
    up.ticks.map((v) => line(v, "tm-rule")).join("") +
    (lo < 0 ? line(0, "tm-zero") : "") +
    limits.map((v) => line(v, "tm-limit")).join("") +
    `<path class="tm-line" d="${path}"/></svg>` +
    (limits.length
      ? `<span class="tm-tag num ${side}${y(limit) < 20 ? " under" : ""}" style="top:${y(limit).toFixed(2)}%">` +
        `${esc(`${fmt(limit)} ${u}`)} available</span>`
      : "") +
    `<span class="tm-cursor"></span><span class="tm-dot"></span></div>` +
    `<div class="tm-x num" aria-hidden="true">` +
    along
      .map((s, i) => {
        const at = s / period;
        const end = at < 0.03 ? "start" : at > 0.97 ? "end" : "";
        return `<span class="${end}" style="left:${pct(at)}">${fmt(s)}${i === along.length - 1 ? " s" : ""}</span>`;
      })
      .join("") +
    `</div></div>`
  );
}

export function moveStrip(plot, values, t) {
  const v = sampleCycle(values, t);
  const lo = Number(plot.dataset.lo);
  const hi = Number(plot.dataset.hi);
  const readout = plot.querySelector(".tm-value");
  const dot = plot.querySelector(".tm-dot");
  plot.querySelector(".tm-cursor").style.left = `${t * 100}%`;
  readout.textContent =
    v === null ? "no value" : `${v.toFixed(Number(plot.dataset.decimals))} ${readout.dataset.unit}`;
  dot.hidden = v === null;
  dot.style.left = `${t * 100}%`;
  if (v !== null) dot.style.top = `${(100 * (hi - v)) / (hi - lo)}%`;
}
