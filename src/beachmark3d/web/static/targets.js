// Targets: what "good" means for this design, typed once, kept in the setup, and answered at the
// top of the results with met, not met or can't say. The judging is the program's (targets.py).

import { esc } from "./text.js";

const STATE = { met: "Targets met", "not met": "Targets not met", "can't say": "Can't say whether the targets are met" };
const WORD = { met: "Met", "not met": "Not met", "can't say": "Can't say" };
const TONE = { "not met": "fails", "can't say": "quiet" };

/** The block at the top of the answer, or nothing where no targets are set. */
export function targetHtml(report) {
  const found = report.target;
  if (!found) return "";
  const rows = found.rows.map((r) =>
    `<li><span class="${TONE[r.state] ?? ""}">${WORD[r.state]}</span><span>${esc(r.what)}. ${esc(r.said)}</span></li>`).join("");
  return `<div class="targets" data-key="targets"><h3 class="${TONE[found.state] ?? ""}">${STATE[found.state]}</h3><ul>${rows}</ul></div>`;
}

const grams = (text) => {
  const found = /^\s*([\d.]+)\s*(k?g)\s*$/.exec(text ?? "");
  return found ? String(Number(found[1]) * (found[2] === "kg" ? 1000 : 1)) : "";
};

/** The [target] table that the four fields ask for, or a message that says what is wrong. */
export function targetOf({ reserve, share, printed, mass }) {
  const out = {};
  const number = (text, name) => {
    const value = Number(text);
    if (!(value > 0)) throw new Error(`${name} must be a number above zero.`);
    return value;
  };
  if (reserve.trim() || share.trim()) {
    if (!reserve.trim() || !share.trim()) throw new Error("Give both the reserve and the share of samples, or neither.");
    out.reserve = number(reserve, "The reserve");
    out.share = number(share, "The share");
    if (out.share > 100) throw new Error("The share is in per cent, at most 100.");
  }
  if (printed.trim()) out.printed_mass = `${number(printed, "The mass of the printed parts")} g`;
  if (mass.trim()) out.mass = `${number(mass, "The mass of all parts")} g`;
  return Object.keys(out).length ? out : undefined;
}

const row = (name, label, value, unit, hint) =>
  `<label class="tg-row"><span>${label}</span><span class="field tg-num"><input name="${name}" inputmode="decimal" autocomplete="off"
    value="${esc(value)}" placeholder="${hint}"><span class="unit">${unit}</span></span></label>`;

export function openTargets(app) {
  const now = app.state.loadcase?.target ?? {};
  const box = document.createElement("dialog");
  box.className = "save-dialog targets-dialog";
  box.setAttribute("aria-label", "Targets");
  box.innerHTML = `<form method="dialog" novalidate><h2>Targets</h2>
    <p class="quiet">Leave a field empty where there is no target. They are saved with the setup.</p>
    ${row("reserve", "Reserve at least", now.reserve ?? "", "×", "1.5")}
    ${row("share", "In this share of samples", now.share ?? "", "%", "90")}
    ${row("printed", "Printed parts at most", grams(now.printed_mass), "g", "")}
    ${row("mass", "All parts at most", grams(now.mass), "g", "")}
    <p class="tg-problem" role="alert"></p>
    <div class="actions"><button class="btn plain" value="">Cancel</button>
      <button class="btn primary" value="save">Set targets</button></div></form>`;
  const form = box.firstElementChild;
  const save = form.querySelector("[value=save]");
  let target;
  const read = () => {
    const field = (name) => form.elements[name].value;
    try {
      target = targetOf({ reserve: field("reserve"), share: field("share"), printed: field("printed"), mass: field("mass") });
      form.querySelector(".tg-problem").textContent = "";
      return true;
    } catch (error) {
      form.querySelector(".tg-problem").textContent = error.message;
      return false;
    }
  };
  save.addEventListener("click", (e) => !read() && e.preventDefault());
  form.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.target.tagName !== "INPUT") return;
    e.preventDefault();
    save.click();
  });
  box.addEventListener("close", () => {
    box.remove();
    if (box.returnValue !== "save") return;
    const tested = Boolean(app.state.result);
    app.change([{ path: ["target"], value: target }], "Targets");
    app.say(target ? "Targets set" : "Targets removed");
    if (tested) app.run();
  });
  document.body.append(box);
  box.showModal();
}

export function provideTargets(app) {
  app.provide("targets", { run: () => openTargets(app), can: () => (app.state.loadcase ? true : "Open a design first") });
}
