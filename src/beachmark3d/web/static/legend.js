// The key at the bottom left of the view: what the colours and the arrows mean.

import { rampCss, risk } from "./theme.js";

const RAMP = 200; // px; the block for "fails" follows it
// The grey that material.js paints what has no figure: 0.42 in linear light.
const GREY = Math.round(255 * (1.055 * 0.42 ** (1 / 2.4) - 0.055));
export const PAINTED = 0.95; // how far up the ramp a part at its limit is painted in the whole-life view

const arrow = (d, head = "", width = 24) =>
  `<svg viewBox="0 0 ${width} 10" width="${width}" height="10" aria-hidden="true">` +
  `<path d="${d}"/>${head && `<path class="head" d="${head}"/>`}</svg>`;

const ARROWS = {
  load: [arrow("M1 5H17", "M16 1.5 23 5 16 8.5z"), "load"],
  joint: [arrow("M1 5H22M17 1.500 22.500 5 17 8.500"), "force at a joint"],
  torque: [arrow("M2 8.500C2 0 12 0 12 6", "M9.500 5h5L12 9.500z", 16), "motor torque"],
};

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

  return {
    /** `painted` is "risk", "life" or null; `arrows` names the kinds of arrow now drawn. */
    show({ painted, arrows }) {
      box.hidden = !painted && !arrows.length;
      $(".lg-scale").hidden = !painted;
      if (painted) scale(SCALES[painted]);
      $(".lg-arrows").hidden = !arrows.length;
      $(".lg-arrows").innerHTML = arrows
        .map((kind) => `<span>${ARROWS[kind].join("")}</span>`)
        .join("");
    },
  };
}
