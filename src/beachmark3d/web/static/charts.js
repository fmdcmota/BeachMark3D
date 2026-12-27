// Small chart helpers that return markup. Shapes are placed in percentages or in a stretched
// viewBox with non-scaling strokes, so they stay sharp at any width and pixel ratio, and every
// colour comes from a CSS class.

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** Three significant figures, with thousands separated. */
export function fmt(x) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "-";
  if (x === 0) return "0";
  if (Math.abs(x) >= 1e7 || Math.abs(x) < 1e-3) return x.toExponential(2);
  return Number(x.toPrecision(3)).toLocaleString("en-GB", { maximumFractionDigits: 6 });
}

export function percent(share) {
  if (share === null || share === undefined) return "-";
  if (share > 0 && share < 0.005) return "<1%";
  if (share < 1 && share > 0.995) return ">99%";
  return `${Math.round(share * 100)}%`;
}

const two = (x) => Number(x.toPrecision(2)).toLocaleString("en-GB");

/** Running time in the unit a person would use. */
export function duration(hours) {
  if (hours === null || hours === undefined || !Number.isFinite(hours)) return "never";
  if (hours <= 0) return "first cycle";
  const seconds = hours * 3600;
  if (seconds < 1) return "under 1 s";
  if (seconds < 59.5) return `${two(seconds)} s`;
  if (seconds < 3570) return `${two(seconds / 60)} min`;
  if (hours < 99.5) return `${two(hours)} h`;
  if (hours > 1e5) return "over 100,000 h";
  return `${fmt(hours)} h`;
}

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
  [1000, "1k h"],
  [1e4, "10k h"],
  [1e5, "100k h"],
  [1e6, "1M h"],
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

/** The reserve scale is the same on every card, so bars can be compared by eye. */
export const RESERVE_MIN = 0.1;
export const RESERVE_MAX = 10;
export const reserveAt = (x) => logPosition(x, RESERVE_MIN, RESERVE_MAX);

/** `reserve` is {low, median, high, unlimited:{...}}; `level` colours the band and mark. */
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
      : `<circle class="rb-was" cx="${pc(reserveAt(before))}" cy="9" r="3.5"/>`;
  return (
    `<svg class="rb ${level}" role="img" aria-label="${esc(tip)}. Below 1 fails.">` +
    `<title>${esc(tip)}</title>` +
    `<rect class="rb-track" x="0" y="6" width="100%" height="6" rx="3"/>` +
    `<rect class="rb-fail" x="0" y="6" width="${pc(reserveAt(1))}" height="6" rx="3"/>` +
    `<rect class="rb-band" x="${pc(at("low"))}" y="6" ` +
    `width="${pc(Math.max(at("high") - at("low"), 0.005))}" height="6" rx="3"/>` +
    `<line class="rb-one" x1="${pc(reserveAt(1))}" x2="${pc(reserveAt(1))}" y1="1" y2="17"/>` +
    ghost +
    (off || under
      ? `<svg x="${off ? "100%" : "0"}" y="9" overflow="visible"><path class="rb-mark" d="${
          off ? "M0 0l-7-5v10z" : "M0 0l7-5v10z"
        }"/></svg>`
      : `<circle class="rb-mark" cx="${pc(at("median"))}" cy="9" r="4.5"/>`) +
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

/** A line over one cycle. The cursor is moved later through `.strip-cursor` and `.strip-dot`. */
export function lineStrip({ values, limit, unit, label }) {
  const { lo, hi } = stripRange(values, limit);
  const y = (v) => (100 * (hi - v)) / (hi - lo);
  const n = values.length;
  let path = "";
  let pen = "M";
  values.forEach((v, i) => {
    if (!Number.isFinite(v)) {
      pen = "M";
      return;
    }
    path += `${pen}${(((i + 0.5) / n) * 1000).toFixed(1)} ${y(v).toFixed(2)}`;
    pen = "L";
  });
  const finite = values.filter((v) => Number.isFinite(v));
  const peak = finite.length ? Math.max(...finite.map(Math.abs)) : null;
  const limits = Number.isFinite(limit) ? (lo < 0 ? [limit, -limit] : [limit]) : [];
  const text =
    `${label} through one cycle, peak ${fmt(peak)} ${unit}` +
    (limits.length ? `, available ${fmt(limit)} ${unit}` : "");
  const line = (v, cls) =>
    `<line class="${cls}" x1="0" x2="1000" y1="${y(v)}" y2="${y(v)}"/>`;
  return (
    `<div class="strip" role="img" aria-label="${esc(text)}" data-lo="${lo}" data-hi="${hi}">` +
    `<div class="strip-head"><span>${esc(label)}</span>` +
    `<span class="num strip-value" data-unit="${esc(unit)}"></span></div>` +
    `<div class="strip-plot"><svg viewBox="0 0 1000 100" preserveAspectRatio="none">` +
    line(0, "strip-zero") +
    limits.map((v) => line(v, "strip-limit")).join("") +
    `<path class="strip-line" d="${path}"/></svg>` +
    (limits.length
      ? `<span class="strip-tag num" style="top:${y(limit)}%">available ${fmt(limit)}</span>`
      : "") +
    `<span class="strip-cursor"></span><span class="strip-dot"></span></div></div>`
  );
}

export function moveStrip(strip, values, t) {
  const v = sampleCycle(values, t);
  const lo = Number(strip.dataset.lo);
  const hi = Number(strip.dataset.hi);
  const readout = strip.querySelector(".strip-value");
  const dot = strip.querySelector(".strip-dot");
  strip.querySelector(".strip-cursor").style.left = `${t * 100}%`;
  readout.textContent = v === null ? "no value" : `${fmt(v)} ${readout.dataset.unit}`;
  dot.hidden = v === null;
  dot.style.left = `${t * 100}%`;
  if (v !== null) dot.style.top = `${(100 * (hi - v)) / (hi - lo)}%`;
}
