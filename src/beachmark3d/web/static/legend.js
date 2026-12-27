// The key at the bottom left of the view: what the colours and the arrows mean.

import { font } from "./picture.js";
import { rampCss, risk } from "./theme.js";

const RAMP = 200; // px; the block for "fails" follows it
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

/** The key says nothing that the model does not show by itself: arrows that are only loads
 *  need no words, each has its figure beside it. */
export const needed = ({ painted, arrows }) => Boolean(painted) || arrows.some((kind) => kind !== "load");

/** Labels under the ramp, each where its value is painted. */
const SCALES = {
  risk: {
    title: "Reserve",
    ticks: [10, 3, 1.5, 1].map((x) => [risk(x), `${x}×`]),
    line: risk(1),
    over: "fails",
  },
  life: { title: "Share of limit used", ticks: [[0, "0%"], [PAINTED / 2, "50%"], [PAINTED, "100%"]], line: PAINTED, over: "" },
};

export function legend(root) {
  const box = document.createElement("div");
  box.className = "legend";
  box.setAttribute("role", "note");
  box.setAttribute("aria-label", "Key");
  box.hidden = true;
  box.innerHTML = `
    <div class="lg-scale">
      <div class="lg-title"></div>
      <div class="lg-ramp"><i class="lg-past"></i><i class="lg-limit"></i></div>
      <div class="lg-ticks num"></div>
      <div class="lg-unknown-key"><i></i>not assessed</div>
    </div>
    <div class="lg-arrows"></div>`;
  root.append(box);
  const $ = (s) => box.querySelector(s);

  const stops = Array.from({ length: 11 }, (_, i) => `${rampCss(i / 10)} ${(i / 10) * RAMP}px`);
  $(".lg-ramp").style.background = `linear-gradient(90deg, ${stops}) no-repeat 0 0 / ${RAMP}px 100%`;
  $(".lg-past").style.background = rampCss(1);
  $(".lg-unknown-key i").style.background = `rgb(${GREY}, ${GREY}, ${GREY})`;

  const scale = ({ title, ticks, line, over }) => {
    $(".lg-title").textContent = title;
    $(".lg-limit").style.left = `${line * RAMP}px`;
    $(".lg-past").style.left = `${line * RAMP}px`;
    $(".lg-ticks").innerHTML = ticks
      .map(([at, text]) => `<span style="left:${at * RAMP}px">${text}</span>`)
      .join("") + (over && `<span class="lg-over">${over}</span>`);
  };

  let state = { painted: null, arrows: [] };
  let size = null; // of the key as it stands on the page

  return {
    /** `painted` is "risk", "life" or null; `arrows` names the kinds of arrow now drawn. */
    show({ painted, arrows }) {
      state = { painted, arrows };
      box.hidden = !needed(state);
      $(".lg-scale").hidden = !painted;
      if (painted) scale(SCALES[painted]);
      $(".lg-arrows").hidden = !arrows.length;
      $(".lg-arrows").innerHTML = arrows.map((kind) => arrow(ARROWS[kind])).join("");
      if (!box.hidden && box.offsetWidth) size = [box.offsetWidth, box.offsetHeight];
    },

    /** The corner that the key takes of a picture, as blocks that the model keeps out of. */
    room() {
      if (!needed(state) || !size) return [];
      return [{ x: "left", y: "bottom", width: size[0] + 20, height: size[1] + 20 }];
    },

    /** The key on a picture, laid out as on the page. */
    paint(ctx, { height }) {
      if (needed(state) && size) paintKey(ctx, state, size, 12, height - 12 - size[1], getComputedStyle(root));
    },
  };
}

function paintKey(ctx, { painted, arrows }, [width, height], left, top, styles) {
  const colour = (name) => styles.getPropertyValue(name).trim();
  ctx.save();
  ctx.shadowColor = "rgba(0, 0, 0, 0.3)";
  ctx.shadowBlur = 14;
  ctx.shadowOffsetY = 3;
  ctx.fillStyle = colour("--raised");
  ctx.beginPath();
  ctx.roundRect(left, top, width, height, 8);
  ctx.fill();
  ctx.restore();
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  const x = left + 14;
  let y = top + 8;
  const write = (text, at, mid, size, weight, tone, align = "left") => {
    ctx.font = font(size, weight);
    ctx.fillStyle = colour(tone);
    ctx.textAlign = align;
    ctx.fillText(text, at, mid);
    ctx.textAlign = "left";
  };
  if (painted) {
    const { title, ticks, line, over } = SCALES[painted];
    write(title, x, y + 8, 12, 600, "--text");
    y += 24;
    const fade = ctx.createLinearGradient(x, 0, x + RAMP, 0);
    for (let i = 0; i <= 10; i++) fade.addColorStop(i / 10, rampCss(i / 10));
    ctx.fillStyle = fade;
    ctx.fillRect(x, y, RAMP, 6);
    ctx.fillStyle = rampCss(1);
    ctx.fillRect(x + line * RAMP, y, 244 - line * RAMP, 6);
    ctx.fillStyle = colour("--text");
    ctx.fillRect(x + line * RAMP, y - 3, 1, 12);
    y += 18;
    ticks.forEach(([at, text], i) => write(text, x + at * RAMP, y, 11, 500, "--text-2", i ? "center" : "left"));
    if (over) write(over, x + 244, y, 11, 600, "--bad", "right");
    y += 13;
    ctx.fillStyle = `rgb(${GREY}, ${GREY}, ${GREY})`;
    ctx.fillRect(x, y + 4, 14, 6);
    write("not assessed", x + 20, y + 7, 11, 500, "--text-2");
    y += 14;
    if (arrows.length) {
      ctx.fillStyle = colour("--hair");
      ctx.fillRect(x, y + 8, 244, 1);
      y += 16;
    }
  }
  let at = x;
  for (const kind of arrows) {
    const { line, head, width: wide, text } = ARROWS[kind];
    ctx.font = font(11);
    const long = wide + 5 + ctx.measureText(text).width;
    if (at > x && at + long > left + width - 10) [at, y] = [x, y + 16];
    ctx.save();
    ctx.translate(at, y + 2);
    ctx.strokeStyle = ctx.fillStyle = colour("--text");
    ctx.lineWidth = 1.25;
    ctx.stroke(new Path2D(line));
    if (head) ctx.fill(new Path2D(head));
    ctx.restore();
    write(text, at + wide + 5, y + 7, 11, 500, "--text");
    at += long + 10;
  }
}
