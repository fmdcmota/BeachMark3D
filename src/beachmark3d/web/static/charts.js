// Small chart helpers that return markup. Shapes are placed in percentages or in a stretched
// viewBox with non-scaling strokes, so they stay sharp at any width and pixel ratio, and every
// colour comes from a CSS class.

import { esc, fmt, percent, duration, unit as printed } from "./text.js";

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

/**
 * The 5 to 95 range as a line and the median as a tick, against an upright line at 1x.
 * `reserve` is {low, median, high, unlimited:{...}} and `level` colours the tick. The line at 1x
 * reaches up past the drawing, so that it joins the one of the row above.
 */
export function reserveBar(reserve, level, before) {
  const at = (key) => (reserve.unlimited?.[key] ? 1 : reserveAt(reserve[key] ?? 0));
  const pc = (u) => `${(u * 100).toFixed(2)}%`;
  const word = (key) => (reserve.unlimited?.[key] ? "no limit" : fmt(reserve[key]));
  const tip = `Reserve ${word("median")}, 5 to 95 range ${word("low")} to ${word("high")}`;
  const off = reserve.unlimited?.median || reserve.median > RESERVE_MAX;
  const under = !reserve.unlimited?.median && reserve.median < RESERVE_MIN;
  const ghost =
    before === undefined || before === null
      ? ""
      : `<circle class="rb-was" cx="${pc(reserveAt(before))}" cy="9" r="3"/>`;
  return (
    `<svg class="rb ${level}" role="img" aria-label="${esc(tip)}. Below 1 fails.">` +
    `<title>${esc(tip)}</title>` +
    `<line class="rb-one" x1="${pc(reserveAt(1))}" x2="${pc(reserveAt(1))}" ` +
    `y1="-22" y2="20"/>` +
    `<rect class="rb-band" x="${pc(at("low"))}" y="7.5" ` +
    `width="${pc(Math.max(at("high") - at("low"), 0.005))}" height="3"/>` +
    ghost +
    (off || under
      ? `<svg x="${off ? "100%" : "0"}" y="9" overflow="visible"><path class="rb-mark" d="${
          off ? "M0 0l-6-5v10z" : "M0 0l6-5v10z"
        }"/></svg>`
      : `<svg x="${pc(at("median"))}" y="9" overflow="visible">` +
        `<rect class="rb-mark" x="-1.5" y="-6" width="3" height="12"/></svg>`) +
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
