// Small chart helpers that return markup. Shapes are placed in percentages or in a stretched
// viewBox with non-scaling strokes, so they stay sharp at any width and pixel ratio, and every
// colour comes from a CSS class.

import { esc, fmt, percent, unit as printed } from "./text.js";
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

/**
 * Value of a periodic series sampled at the middle of equal steps, at cycle fraction `t`. A series
 * that climbs by `ramp` in every cycle, such as the angle of a shaft that turns on, carries on
 * across the seam in place of falling back.
 */
export function sampleCycle(values, t, ramp = 0) {
  const n = values.length;
  if (!n) return null;
  const x = (((t % 1) + 1) % 1) * n - 0.5;
  const i = Math.floor(x);
  const a = i < 0 ? values[n - 1] : values[i];
  const b = values[(i + 1) % n];
  if (a === null || b === null) return a ?? b;
  const from = i < 0 ? a - ramp : a;
  const to = i + 1 >= n ? b + ramp : b;
  return from + (to - from) * (x - i);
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

/** The multiples of a round step that lie from `lo` to `hi`, `most` at most. Angles go by 45°. */
function roundTicks(lo, hi, most, angle = false) {
  const turns = angle && hi - lo >= 90;
  for (let decade = turns ? 1 : 10 ** Math.floor(Math.log10((hi - lo) / most)); ; decade *= 10) {
    for (const step of (turns ? [45, 90, 180, 360, 720] : [1, 2, 2.5, 5]).map((m) => m * decade)) {
      const first = Math.ceil(lo / step - 1e-6);
      const count = Math.floor(hi / step + 1e-6) - first + 1;
      if (count <= most) return { step, ticks: Array.from({ length: count }, (_, i) => (first + i) * step) };
    }
  }
}

const pct = (u) => `${(u * 100).toFixed(2)}%`;

/** The line through the samples and the area between it and zero, in a 1000 by 100 box. */
function shapes(values, ramp, y) {
  const n = values.length;
  // The samples sit mid-step; the values where the cycle closes carry the line to both ends.
  const points = [
    [0, sampleCycle(values, 0, ramp)],
    ...values.map((v, i) => [(i + 0.5) / n, v]),
    [1, sampleCycle(values, 0, ramp) + ramp],
  ];
  const runs = [[]];
  for (const [at, v] of points) {
    if (Number.isFinite(v)) runs.at(-1).push(`${(at * 1000).toFixed(1)} ${y(v).toFixed(2)}`);
    else runs.push([]);
  }
  const drawn = runs.filter((run) => run.length);
  const line = drawn.map((run) => `M${run.join("L")}`).join("");
  const zero = y(0).toFixed(2);
  const area = drawn
    .map((run) => `M${run[0].split(" ")[0]} ${zero}L${run.join("L")}L${run.at(-1).split(" ")[0]} ${zero}Z`)
    .join("");
  return { line, area };
}

/**
 * A curve over one cycle of `period` seconds, with its axes. `limit` is what the motor can give,
 * and whatever lies beyond it is drawn as a failure. `head` replaces the label above the plot.
 * The playhead and the value are set later by `moveStrip`.
 */
export function lineStrip({ values, limit, unit, label, period, ramp = 0, peak = true, head }) {
  const range = stripRange(values, limit);
  const { lo } = range;
  const finite = values.filter((v) => Number.isFinite(v));
  const top = finite.length ? Math.max(...finite.map(Math.abs)) : null;
  const limited = Number.isFinite(limit);
  const limits = limited ? (lo < 0 ? [limit, -limit] : [limit]) : [];
  const over = limited && top > limit;
  // A curve that barely moves has no peak to point at: the value over the plot says it.
  const moves = finite.length > 0 && Math.max(...finite) - Math.min(...finite) >= 0.05 * (range.hi - lo);
  const marked = peak && top > 0 && (moves || over);
  // Room over the curve for the words at its peak, and over the limit for its own.
  let hi = marked ? range.hi + (range.hi - lo) * 0.12 : range.hi;
  if (limited) hi = Math.max(hi, (limit - 0.18 * lo) / 0.82);
  const y = (v) => (100 * (hi - v)) / (hi - lo);
  const u = printed(unit);
  const text =
    `${label} through one cycle` +
    (peak ? `, peak ${fmt(top)} ${u}` : "") +
    (limited ? `, available ${fmt(limit)} ${u}` : "") +
    (over ? ", more than is available" : "");
  const { line, area } = shapes(values, ramp, y);
  const flat = (v, cls) => `<line class="${cls}" x1="0" x2="1000" y1="${y(v)}" y2="${y(v)}"/>`;
  const up = roundTicks(lo, hi, 4, unit === "deg");
  const along = roundTicks(0, period, 6).ticks;
  // As many decimals as the axis can tell apart, so that the value keeps its width.
  const decimals = Math.min(4, Math.max(0, 1 - Math.floor(Math.log10(up.step))));
  const beyond = (v, from) =>
    `<rect x="0" width="1000" y="${from}" height="${Math.abs(y(v) - from)}"/>`;
  const red = over
    ? `<clipPath id="tm-over">${beyond(limit, 0)}` +
      (lo < 0 ? `<rect x="0" width="1000" y="${y(-limit)}" height="${100 - y(-limit)}"/>` : "") +
      `</clipPath><g clip-path="url(#tm-over)"><path class="tm-over-fill" d="${area}"/>` +
      `<path class="tm-over" d="${line}"/></g>`
    : "";
  let mark = "";
  if (marked) {
    const i = values.findIndex((v) => Math.abs(v) === top);
    const at = (i + 0.5) / values.length;
    const side = `${at > 0.7 ? " before" : ""}${values[i] < 0 ? " under" : ""}`;
    mark =
      `<span class="tm-peak${side}${over ? " fails" : ""}" style="left:${pct(at)};top:${y(values[i]).toFixed(2)}%">` +
      `<span class="num">peak ${esc(fmt(values[i]))}${over ? ", too much" : ""}</span></span>`;
  }
  return (
    `<div class="tm-plot" data-lo="${lo}" data-hi="${hi}" data-ramp="${ramp}" data-decimals="${decimals}">` +
    `<span class="tm-unit tiny">${esc(u)}</span>` +
    `<div class="tm-head">${head ?? `<span class="tm-what clip">${esc(label)}</span>`}` +
    `<span class="num tm-value" data-unit="${esc(u)}"></span></div>` +
    `<div class="tm-y tiny num" aria-hidden="true">` +
    up.ticks.map((v) => `<span style="top:${y(v).toFixed(2)}%">${fmt(v)}</span>`).join("") +
    `</div>` +
    `<div class="tm-area tm-slider" role="slider" tabindex="0" aria-valuemin="0" aria-valuemax="1000" ` +
    `aria-label="${esc(`Position in the cycle. ${text}`)}">` +
    `<svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">` +
    `<path class="tm-fill" d="${area}"/>` +
    up.ticks.map((v) => flat(v, "tm-grid")).join("") +
    flat(0, "tm-zero") +
    limits.map((v) => flat(v, "tm-limit")).join("") +
    `<path class="tm-line" d="${line}"/>${red}</svg>` +
    mark +
    `<span class="tm-dot"></span><span class="tm-cursor"></span>` +
    (limited ? `<span class="tm-say num" style="top:${y(limit).toFixed(2)}%">${esc(`${fmt(limit)} ${u} available`)}</span>` : "") +
    `</div>` +
    `<div class="tm-x tiny num" aria-hidden="true">` +
    along
      .map((s, i) => {
        const at = s / period;
        const end = at < 0.03 ? "first" : at > 0.97 ? "last" : "";
        return `<span class="${end}" style="left:${pct(at)}">${fmt(s)}${i === along.length - 1 ? " s" : ""}</span>`;
      })
      .join("") +
    `</div></div>`
  );
}

const reading = (plot, v) => {
  const { unit: u } = plot.querySelector(".tm-value").dataset;
  return v === null ? "no value" : `${v.toFixed(Number(plot.dataset.decimals))}${u === "°" ? "" : " "}${u}`;
};

/** The crosshair at cycle fraction `t`, with the time and the value there. Null takes it away. */
export function crossStrip(plot, values, t, period) {
  const v = t === null ? null : sampleCycle(values, t, Number(plot.dataset.ramp));
  placeCross(plot, t, () => `${(t * period).toFixed(2)} s, ${reading(plot, v)}`);
  placeDot(plot, plot.querySelector(".tm-there"), t, v);
}

/** The line of the crosshair in `root`, at `u` of its width, with the words that `say` gives. */
export function placeCross(root, u, say) {
  const cross = root.querySelector(".tm-cross");
  if (!cross) return;
  cross.hidden = u === null;
  if (u === null) return;
  cross.style.left = pct(u);
  cross.classList.toggle("before", u > 0.8);
  cross.firstElementChild.textContent = say();
}

function placeDot(plot, dot, t, v) {
  const [lo, hi] = [Number(plot.dataset.lo), Number(plot.dataset.hi)];
  dot.hidden = v === null;
  if (v !== null) Object.assign(dot.style, { left: pct(t), top: pct((hi - v) / (hi - lo)) });
}

export function moveStrip(plot, values, t) {
  const v = sampleCycle(values, t, Number(plot.dataset.ramp));
  const readout = plot.querySelector(".tm-value");
  plot.querySelector(".tm-cursor").style.left = `${t * 100}%`;
  const text =
    v === null ? "no value" : `${v.toFixed(Number(plot.dataset.decimals))}${readout.dataset.unit === "°" ? "" : " "}${readout.dataset.unit}`;
  if (readout.textContent !== text) readout.textContent = text;
  dot.hidden = v === null;
  dot.style.left = `${t * 100}%`;
  if (v !== null) dot.style.top = `${(100 * (hi - v)) / (hi - lo)}%`;
  clearPeak(plot, t);
}

/** The words at the peak go to its other side while the playhead stands in them. */
function clearPeak(plot, t) {
  const peak = plot.querySelector(".tm-peak");
  const area = peak?.offsetParent?.clientWidth;
  if (!area) return;
  const words = (peak.firstElementChild.offsetWidth + 10) / area; // as a share of the width
  const at = parseFloat(peak.style.left) / 100;
  const before = peak.dataset.before ?? (peak.dataset.before = String(peak.classList.contains("before")));
  const left = before === "true";
  const inside = left ? t > at - words && t < at : t > at && t < at + words;
  const fits = left ? at + words < 1 : at - words > 0;
  peak.classList.toggle("before", left !== (inside && fits));
}
