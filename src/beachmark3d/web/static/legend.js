// The scale at the left of the view: what the colours mean, and where the first failure stands on it.
// A saved picture has it lying at its foot, with what the arrows mean.

import { font } from "./picture.js";
import { rampCss, risk } from "./theme.js";
import { logValue, reserveAt, RESERVE_MAX, RESERVE_MIN } from "./charts.js";

const RAMP = 168; // px
const LIMIT = 0.85; // where 100% stands on the ramp of the whole-life view, with red past it
// The grey that material.js paints what has no figure: 0.42 in linear light.
const GREY = Math.round(255 * (1.055 * 0.42 ** (1 / 2.4) - 0.055));
export const PAINTED = 0.95; // how far up the ramp a part at its limit is painted in the whole-life view

const ARROWS = {
  load: { line: "M1 5H17", head: "M16 1.5 23 5 16 8.5z", width: 24, text: "load" },
  joint: { line: "M1 5H22M17 1.5 22.5 5 17 8.5", head: "", width: 24, text: "force at a joint" },
  torque: { line: "M2 8.5C2 0 12 0 12 6", head: "M9.5 5h5L12 9.5z", width: 16, text: "motor torque" },
};

const arrow = ({ line, head, width, text }) =>
  `<span><svg viewBox="0 0 ${width} 10" width="${width}" height="10" aria-hidden="true">` +
  `<path d="${line}"/>${head && `<path class="head" d="${head}"/>`}</svg>${text}</span>`;

/** The arrows drawn, for the tip of the button that shows them. */
export const arrowKey = () => `<span class="tip-arrows">${Object.values(ARROWS).map(arrow).join("")}</span>`;

/** A picture keeps arrows that need words. Loads alone do not: each has its figure beside it. */
export const needed = ({ painted, arrows }) => Boolean(painted) || arrows.some((kind) => kind !== "load");

/** Places along the ramp, from 0 to 1. Reserve runs as in the rows of the results: fails on the
 *  left, 1x in the middle. */
export const SCALES = {
  risk: {
    title: "",
    colour: (u) => rampCss(risk(logValue(u, RESERVE_MIN, RESERVE_MAX))),
    line: reserveAt(1),
    ticks: [[0, "fails"], [reserveAt(1), "1×"], [1, `${RESERVE_MAX}×`]],
    upright: [[1, `${RESERVE_MAX}× and over`], [reserveAt(3), "3×"], [reserveAt(1), "1×"], [0, "fails"]],
    name: "Reserve",
  },
  life: {
    title: "Share of limit used",
    colour: (u) => rampCss(Math.min(1, (u / LIMIT) * PAINTED)),
    line: LIMIT,
    ticks: [[0, "0%"], [LIMIT / 2, "50%"], [LIMIT, "100%"]],
    upright: [[1, "over"], [LIMIT, "100%"], [LIMIT / 2, "50%"], [0, "0%"]],
    name: "Share of limit used",
  },
};

const stops = ({ colour }) => Array.from({ length: 41 }, (_, i) => [i / 40, colour(i / 40)]);

/** Where a reserve, or the share of a limit that is used, stands on its scale, from 0 to 1. */
export const standsAt = (painted, value) =>
  Math.min(1, Math.max(0, painted === "life" ? value * LIMIT : reserveAt(value)));

/** `look` moves the view to the first failure. */
export function legend(root, look = () => {}) {
  const box = document.createElement("div");
  box.className = "legend";
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Scale of the colours");
  box.hidden = true;
  box.innerHTML = `
    <b class="lg-title"></b>
    <div class="lg-ramp num"><div class="lg-ticks"></div><button type="button" class="lg-first" hidden></button></div>
    <span class="lg-unknown"><i></i>not assessed</span>`;
  root.append(box);
  const $ = (s) => box.querySelector(s);
  $(".lg-unknown i").style.background = `rgb(${GREY}, ${GREY}, ${GREY})`;
  $(".lg-first").addEventListener("click", look);

  const down = (at) => `${((1 - at) * 100).toFixed(2)}%`;
  const scale = (of) => {
    $(".lg-title").textContent = of.name;
    $(".lg-ramp").style.background = `linear-gradient(0deg, ${stops(of).map(([at, c]) => `${c} ${at * 100}%`)})`;
    $(".lg-ticks").innerHTML = of.upright
      .map(([at, text]) => `<span${at === of.line ? ' class="limit"' : ""} style="top:${down(at)}">${text}</span>`).join("");
  };

  let state = { painted: null, arrows: [] };
  let measure = null;

  return {
    /** `painted` is "risk", "life" or null; `arrows` names the kinds of arrow now drawn; `first`
     *  is the first failure as {value, words}, or null. */
    show({ painted, arrows, first = null }) {
      if (painted && painted !== state.painted) scale(SCALES[painted]);
      state = { painted, arrows };
      box.hidden = !painted;
      const mark = $(".lg-first");
      mark.hidden = !painted || !first;
      if (mark.hidden) return;
      mark.style.top = down(standsAt(painted, first.value));
      mark.dataset.tip = first.words;
      mark.setAttribute("aria-label", first.words);
    },

    /** The corner that the lying key takes of a picture, as blocks that the model keeps out of. */
    room() {
      if (!needed(state)) return [];
      measure ??= document.createElement("canvas").getContext("2d");
      const { width, height } = layOut(measure, state);
      return [{ x: "left", y: "bottom", width: width + 20, height: height + 20 }];
    },

    /** The key on a picture. */
    paint(ctx, { height }) {
      if (!needed(state)) return;
      const size = layOut(ctx, state);
      paintKey(ctx, state, size, 12, height - 12 - size.height, getComputedStyle(root));
    },
  };
}

/** The size of the key on a picture, and where the parts of its first line begin. */
function layOut(ctx, { painted, arrows }) {
  const long = (text, size) => {
    ctx.font = font(size);
    return ctx.measureText(text).width;
  };
  let [scale, sep, width] = [14, 0, 0];
  if (painted) {
    const { title } = SCALES[painted];
    if (title) scale += long(title, 11) + 14;
    sep = scale + RAMP + 14;
    width = sep + 1 + 14 + 20 + long("not assessed", 11) + 14;
  }
  if (arrows.length) {
    const row = arrows.reduce((sum, kind) => sum + ARROWS[kind].width + 5 + long(ARROWS[kind].text, 11) + 10, 0);
    width = Math.max(width, row - 10 + 28);
  }
  return { width: Math.ceil(width), height: (painted ? 40 : 0) + (arrows.length ? 24 : 0), scale, sep };
}

function paintKey(ctx, { painted, arrows }, { width, height, scale, sep }, left, top, styles) {
  const colour = (name) => styles.getPropertyValue(name).trim();
  for (const [tone, out, corner] of [["--edge", 1, 5], ["--panel", 0, 4]]) {
    ctx.fillStyle = colour(tone);
    ctx.beginPath();
    ctx.roundRect(left - out, top - out, width + 2 * out, height + 2 * out, corner);
    ctx.fill();
  }
  ctx.textBaseline = "middle";
  const write = (text, at, mid, tone, align = "left") => {
    ctx.font = font(11);
    ctx.fillStyle = colour(tone);
    ctx.textAlign = align;
    ctx.fillText(text, at, mid);
    ctx.textAlign = "left";
  };
  const fill = (tone, x, y, w, h) => {
    ctx.fillStyle = tone;
    ctx.fillRect(x, y, w, h);
  };
  if (painted) {
    const of = SCALES[painted];
    const x = left + scale;
    if (of.title) write(of.title, left + 14, top + 20, "--text");
    const fade = ctx.createLinearGradient(x, 0, x + RAMP, 0);
    for (const [at, c] of stops(of)) fade.addColorStop(at, c);
    fill(fade, x, top + 10, RAMP, 6);
    fill(colour("--text"), x + of.line * RAMP, top + 8, 1, 10);
    for (const [at, text] of of.ticks) {
      write(text, x + at * RAMP, top + 26, "--text-2", at ? (at === 1 ? "right" : "center") : "left");
    }
    fill(colour("--hair"), left + sep, top + 11, 1, 18);
    fill(`rgb(${GREY}, ${GREY}, ${GREY})`, left + sep + 15, top + 17, 14, 6);
    write("not assessed", left + sep + 35, top + 20, "--text-2");
    top += 40;
    if (arrows.length) fill(colour("--hair"), left + 14, top, width - 28, 1);
  }
  let at = left + 14;
  for (const kind of arrows) {
    const { line, head, width: wide, text } = ARROWS[kind];
    ctx.save();
    ctx.translate(at, top + 7);
    ctx.strokeStyle = ctx.fillStyle = colour("--text");
    ctx.lineWidth = 1.25;
    ctx.stroke(new Path2D(line));
    if (head) ctx.fill(new Path2D(head));
    ctx.restore();
    write(text, at + wide + 5, top + 12, "--text");
    at += wide + 5 + ctx.measureText(text).width + 10;
  }
}
