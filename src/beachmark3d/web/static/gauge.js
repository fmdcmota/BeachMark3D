// The reserve gauge: the figure that decides, and a brick for every failure on the scale of the
// rows. Both `place` and `gaugeHtml` are pure; the results draw it as part of themselves.

import { logPosition, RESERVE_MAX, RESERVE_MIN } from "./charts.js";
import { unassessed } from "./compare.js";
import { duration, esc, nice, percent, times } from "./text.js";
import { rampCss, risk, stateClass } from "./theme.js";

export const HEIGHT = 76;
const BASE = 52; // the rule
const STACK = 40; // the room above it for bricks
const GAP = 8; // between the scale and the block of everything above it
const NEAR = 3; // columns a full stack may spill over before all bricks shrink

/**
 * Where the bricks go for `reserves` (Infinity for no limit), the first failure first. Full
 * stacks spill into the next column on the same side of 1×, so that no brick crosses the line.
 * Bricks come smaller only when they would not fit.
 */
export function place(reserves, width) {
  for (const pitch of [5, 4, 3, 2]) {
    const found = attempt(reserves, width, pitch);
    if (found) return found;
  }
  return attempt(reserves, width, 2, Infinity);
}

function attempt(reserves, width, pitch, near = NEAR) {
  const rows = Math.floor(STACK / pitch);
  const over = reserves.filter((r) => r >= RESERVE_MAX).length;
  const block = Math.max(36, Math.ceil(over / rows) * pitch);
  if (block > Math.max(36, width / 4) && pitch > 2) return null;
  const scale = width - GAP - block;
  const line = Math.floor(scale / 2); // the pixel of the 1× line
  const at = (r) => scale * logPosition(r, RESERVE_MIN, RESERVE_MAX);
  const count = [Math.floor(line / pitch), Math.floor((scale - line - 2) / pitch)];
  const left = (side, k) => (side ? line + 2 + k * pitch : line - (k + 1) * pitch);
  const column = (r) => {
    const side = r < 1 ? 0 : 1;
    const k = Math.floor(Math.abs(at(r) - line) / pitch);
    return [side, Math.min(count[side] - 1, k)];
  };
  const stacks = new Map();
  let beyond = 0;
  const bricks = [];
  for (const r of reserves) {
    if (r >= RESERVE_MAX) {
      const [c, k] = [Math.floor(beyond / rows), beyond % rows];
      beyond++;
      bricks.push({ x: scale + GAP + c * pitch, y: BASE - (k + 1) * pitch });
      continue;
    }
    const [side, want] = column(r);
    let k = want;
    for (let d = 1; (stacks.get(`${side} ${k}`) ?? 0) >= rows; d++) {
      if (d > 2 * Math.min(near, count[side])) return null;
      const next = want + (d % 2 ? (d + 1) / 2 : -d / 2);
      if (next >= 0 && next < count[side]) k = next;
    }
    const n = stacks.get(`${side} ${k}`) ?? 0;
    stacks.set(`${side} ${k}`, n + 1);
    bricks.push({ x: left(side, k), y: BASE - (n + 1) * pitch });
  }
  const size = pitch - 1;
  /** Over the stack that stands where `r` would: where a pointer to it points. */
  const over_ = (r, brick) => {
    const x = brick?.x ?? (r >= RESERVE_MAX ? scale + GAP : left(...column(r)));
    // The pointer is wider than a column, so it clears the neighbours too.
    const top = Math.min(BASE, ...bricks.filter((b) => Math.abs(b.x - x) <= pitch).map((b) => b.y));
    return { x: x + size / 2, y: top - 2 };
  };
  return { scale, line: line + 0.5, at, pitch, size, bricks, pointer: over_ };
}

const reserveOf = (row) => (row.reserve.unlimited?.median ? Infinity : row.reserve.median);

/** The word for a reserve. Very small ones are not written out, and no limit has no number. */
export function reserveText(r) {
  if (!Number.isFinite(r)) return "no limit";
  return r > 0 && r < 0.01 ? "<0.01×" : times(r);
}

/** The failures on the scale. A mechanism whose parts collide has no first failure, and none. */
export function failures(report) {
  const rows = report?.ranking ?? [];
  return rows[0]?.kind === "clash" ? [] : rows.filter((row) => row.kind !== "clash");
}

/** The one sentence for a screen reader. */
export function sentence({ report, before, testing, stale }) {
  const rows = failures(report);
  if (testing) {
    const share = Number.isFinite(testing.share) ? ` ${percent(testing.share)}` : "";
    return `Reserve scale, testing${share}.`;
  }
  if (!report) return "Reserve scale, not tested yet.";
  if (!rows.length) return "Reserve scale, empty: there is no first failure.";
  const below = rows.filter((row) => reserveOf(row) < 1).length;
  const [was] = failures(before?.report);
  return (
    `${stale ? "From an earlier setup: " : ""}${rows.length} failure${rows.length > 1 ? "s" : ""} ` +
    `on the reserve scale, ${below || "none"} below 1×, first ${nice(rows[0].name)} at ${reserveText(reserveOf(rows[0]))}` +
    (was ? `, and in ${before.label} ${nice(was.name)} at ${reserveText(reserveOf(was))}` : "") +
    "."
  );
}

/** The mark of the test compared with. */
export const HOLLOW = '<svg class="g-key" viewBox="0 0 9 7" aria-hidden="true"><path d="M1 .5h7L4.5 5.5z"/></svg>';

/** The figure and its facts. `bare` leaves both out, but never what was not assessed. */
function readingHtml({ report, before, stale, bare }, row) {
  const missing = unassessed(report).length;
  const unseen = [String(missing), '<button type="button" class="link" data-goto="unassessed" data-key="goto">not assessed</button>'];
  if (bare) {
    return missing
      ? `<ul class="g-facts" data-key="facts"><li><strong>${unseen[0]}</strong><span>${unseen[1]}</span></li></ul>`
      : "";
  }
  const r = reserveOf(row);
  const facts = [];
  const life = duration(report.life_wanted.value);
  if (report.confidence === "nominal values only") {
    facts.push(["", `${report.survive_share > 0.5 ? "Nothing" : "Something"} fails within ${life}`]);
    facts.push(["", "Typical values only"]);
  } else facts.push([percent(1 - report.survive_share), `fail within ${life}`]);
  if (missing) facts.push(unseen);
  const [was] = failures(before?.report);
  if (was) {
    // A mark for a difference that the figures do not show would only puzzle.
    facts.push(reserveText(reserveOf(was)) === reserveText(r)
      ? ["", `The same reserve in ${esc(before.label)}`]
      : [reserveText(reserveOf(was)), `${HOLLOW}in ${esc(before.label)}`]);
  }
  const items = facts.map(([figure, words]) =>
    figure ? `<li><strong>${esc(figure)}</strong><span>${words}</span></li>` : `<li><span class="g-wide">${words}</span></li>`);
  const state = stale ? "" : stateClass(Number.isFinite(r) ? r : null);
  return (
    `<div class="g-reading num" data-key="reading">` +
    `<p class="g-value"><span class="g-figure ${state}">${esc(reserveText(r))}</span><small>reserve</small></p>` +
    `<ul>${items.join("")}</ul></div>`
  );
}

function svgHtml(input, rows, width) {
  const { report, before, testing, stale, key = 0 } = input;
  const at = place(rows.map(reserveOf), width);
  const n = (x) => Number(x.toFixed(1));
  const tick = (r, long) => `M${Math.floor(at.at(r)) + 0.5} ${BASE}v${long}`;
  const ticks =
    [0.1, 0.3, 3, 10].map((r) => tick(r, 6)).join("") +
    [0.2, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 2, 4, 5, 6, 7, 8, 9].map((r) => tick(r, 3)).join("");
  const word = (x, text, anchor = "middle", cls = "") =>
    `<text${cls ? ` class="${cls}"` : ""} x="${n(x)}" y="${BASE + 18}" text-anchor="${anchor}">${text}</text>`;
  const bricks = at.bricks.map(({ x, y }, i) => {
    const row = rows[i];
    const r = reserveOf(row);
    const tip = `${nice(row.name)}, ${Number.isFinite(r) ? `reserve ${reserveText(r)}` : "no limit from load"}`;
    return (
      `<rect class="g-brick" data-key="${esc(row.mode)}" data-mode="${esc(row.mode)}" data-tip="${esc(tip)}" ` +
      `x="${x}" y="${y}" width="${at.size}" height="${at.size}" fill="${rampCss(risk(Number.isFinite(r) ? r : null))}" ` +
      `style="--d:${Math.round((240 * x) / width)}ms"/>`
    );
  });
  const triangle = ({ x, y }, cls, tip) =>
    `<path class="${cls}" data-key="${cls}" data-tip="${esc(tip)}" d="M${n(x)} ${y}l-4.5 -6h9z"/>`;
  let pointers = "";
  const [was] = failures(before?.report);
  if (was && rows.length) {
    pointers += triangle(at.pointer(reserveOf(was)), "g-was", `${before.label}: ${nice(was.name)}, ${reserveText(reserveOf(was))}`);
  }
  if (rows.length) {
    const first = at.pointer(reserveOf(rows[0]), at.bricks[0]);
    pointers += triangle(first, "g-first", `First: ${nice(rows[0].name)}, ${reserveText(reserveOf(rows[0]))}`);
  }
  let moving = "";
  if (testing) {
    moving = Number.isFinite(testing.share)
      ? `<rect class="g-share" data-key="share" y="${BASE - 0.5}" width="${width}" height="2" style="transform:scaleX(${testing.share})"/>`
      : `<rect class="g-mark" data-key="mark" y="${BASE - 0.5}" x="0" width="90" height="2" style="--run:${width - 90}px"/>`;
  }
  return (
    `<svg class="g-scale num${stale || testing ? " g-old" : ""}" data-key="scale" width="${width}" height="${HEIGHT}" ` +
    `viewBox="0 0 ${width} ${HEIGHT}" role="img" aria-label="${esc(sentence(input))}">` +
    `<path class="g-rule" d="M0 ${BASE + 0.5}H${at.scale}M${at.scale + GAP} ${BASE + 0.5}H${width}${ticks}"/>` +
    `<path class="g-one" d="M${at.line} 8V${BASE + 6}"/>` +
    `<g data-key="bricks-${key}">${bricks.join("")}</g>` +
    word(0, "fails", "start", "g-end") +
    word(at.at(0.3), "0.3×") +
    word(at.line, "1×", "middle", "g-end") +
    word(at.at(3), "3×") +
    word(width, "&gt;10×", "end", report && rows.length ? "g-end" : "") +
    moving +
    pointers +
    `</svg>`
  );
}

/**
 * The gauge as markup, `width` pixels wide. `input` is {report, before: {report, label},
 * testing: {share}, stale, key, bare}; all may be left out. A report without a first failure gives
 * the bare scale, and `bare` leaves out the figure. A new `key` lets the bricks come in again.
 */
export function gaugeHtml(input, width) {
  const rows = failures(input.report);
  return (
    (rows.length ? readingHtml(input, rows[0]) : "") +
    svgHtml(input, rows, width) +
    (input.report ? "" : `<p class="quiet small" data-key="note">Every failure that the test finds is put on this scale.</p>`)
  );
}

