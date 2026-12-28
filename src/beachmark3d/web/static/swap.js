// A file that is to be drawn in place of a part: what about it looks wrong, and the question.

import { cap, esc, fmt, nice } from "./text.js";

const sides = ({ bounds: { min, max } }) => max.map((v, k) => v - min[k]);
const middle = ({ bounds: { min, max } }) => max.map((v, k) => (v + min[k]) / 2);
const size = (solid) => `${sides(solid).map((v) => fmt(v)).join(" × ")} mm`;

/** What is doubtful about `given` in place of the part as drawn, `now`: sentences, or none. */
export function doubts(now, given) {
  const out = [];
  if (!given.watertight) out.push("Its surface is not closed, so the part could not be weighed.");
  if (!now) return out;
  const [was, is] = [sides(now), sides(given)];
  if (was.some((v, k) => Math.abs(v - is[k]) > Math.max(1, 0.2 * Math.max(v, is[k])))) {
    out.push(`It measures ${size(given)}. The part is drawn as ${size(now)}.`);
    return out; // where it lies says little about a shape of another size
  }
  const [from, to] = [middle(now), middle(given)];
  const off = Math.hypot(...from.map((v, k) => to[k] - v));
  if (off > Math.max(1, 0.1 * Math.max(...was))) out.push(`It lies ${fmt(off)} mm from where the part is drawn.`);
  return out;
}

/** Whether to draw the parts from their files after all. `asked` is [{name, why: [sentence]}]. */
export const askSwap = (asked) => new Promise((done) => {
  const box = document.createElement("dialog");
  box.className = "save-dialog";
  const one = asked.length === 1;
  const title = one ? `Draw ${nice(asked[0].name)} from this file?` : `Draw ${asked.length} parts from these files?`;
  box.setAttribute("aria-label", title);
  box.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${asked.map(({ name, why }) =>
    `<p>${one ? "" : `<strong>${esc(cap(nice(name)))}.</strong> `}${esc(why.join(" "))}</p>`).join("")}
    <div class="actions"><button class="btn plain" value="use">Use the file${one ? "" : "s"}</button>
      <button class="btn primary" value="">Keep the drawing</button></div></form>`;
  box.addEventListener("close", () => {
    box.remove();
    done(box.returnValue === "use"); // Escape keeps the drawing
  });
  document.body.append(box);
  box.showModal();
  box.querySelector(".primary").focus();
});
