// Play at the output: how loose the machine is, new and after so many hours, from the clearance of
// each joint and its wear. A panel beside the model; nothing is worked out until it is asked for.

import { cap, esc, nice } from "./text.js";

const WIDE = 360;
const HIGH = 120;
const LEFT = 44;
const FOOT = 18;

const figure = (x) => String(Number(x.toPrecision(2)));
const named = (name) => cap(nice(name));
const unitWord = (found) => (found.unit === "mm" ? "mm" : "degrees");

/** The play through the cycle. Where it cannot be said the line breaks off. */
export function chart(found) {
  const top = Math.max(...found.worst.filter((v) => v !== null)) * 1.15 || 1;
  const x = (share) => LEFT + share * (WIDE - LEFT - 6);
  const y = (v) => 6 + (1 - v / top) * (HIGH - FOOT - 6);
  const runs = [[]];
  found.at.forEach((share, i) => {
    if (found.worst[i] === null) runs.push([]);
    else runs.at(-1).push(`${x(share).toFixed(1)},${y(found.worst[i]).toFixed(1)}`);
  });
  const tick = (v) => `<line class="jam-rule" x1="${LEFT}" x2="${WIDE - 6}" y1="${y(v)}" y2="${y(v)}"/>` +
    `<text x="${LEFT - 4}" y="${y(v) + 3}" text-anchor="end">${figure(v)}</text>`;
  return `<svg class="jam-chart" viewBox="0 0 ${WIDE} ${HIGH}" role="img" aria-label="Play through the cycle, ${unitWord(found)}">` +
    tick(0) + tick(top / 2) + tick(top) +
    runs.filter((r) => r.length).map((r) => `<polyline class="jam-line" points="${r.join(" ")}"/>`).join("") +
    `<text x="${LEFT}" y="${HIGH - 4}">start of cycle</text><text x="${WIDE - 6}" y="${HIGH - 4}" text-anchor="end">end</text>` +
    `<line class="jam-now" x1="-9" x2="-9" y1="6" y2="${HIGH - FOOT}"/></svg>`;
}

/** What is counted and what is not. */
export function limits(found) {
  const out = [];
  const counted = new Set(found.rows.filter((r) => r.play === null).map((r) => r.joint));
  const missing = found.unknown.filter((name) => !counted.has(name));
  if (counted.size) out.push(`Clearance not known, so only the wear counts: ${[...counted].map(named).join(", ")}.`);
  if (missing.length) out.push(`Not counted, as no clearance is known: ${missing.map(named).join(", ")}.`);
  if (found.gears.length) out.push("Backlash between gear teeth is not counted.");
  if (found.screws.length) out.push("The play of a nut on its screw is not counted.");
  if (found.bearings.length) out.push(`The play inside rolling bearings is not counted: ${found.bearings.map(named).join(", ")}.`);
  const unworn = found.rows.filter((r) => !r.wear_checked).map((r) => named(r.joint));
  if (unworn.length) out.push(`Wear is not known, so only the clearance counts: ${unworn.join(", ")}.`);
  if (found.refused) out.push("The line breaks off near a dead point, where play does not add up like this.");
  out.push("Drawn clearances less what printing usually takes off. Wear is taken to deepen each hole on one side, so a load that turns round can give more. Flex is not counted.");
  return out;
}

export function page(found) {
  const rows = found.rows.map((row) =>
    `<tr><th scope="row">${esc(named(row.joint))}<span>${row.play === null ? "clearance not known" : `${figure(row.play)} mm of play`}, ${figure(row.worn)} mm worn</span></th>` +
    `<td>${figure(row.gives)}</td><td>${Math.round(100 * row.share)}%</td></tr>`).join("");
  return `<p class="jam-answer">${esc(found.sentence)}</p>` +
    `<p class="jam-key">Most it can be, through the cycle, in ${unitWord(found)}. Click to see the machine at that moment.</p>` +
    chart(found) +
    `<table class="jam-table"><thead><tr><th>Joint, at the loosest moment</th><th>Gives</th><th>Share</th></tr></thead><tbody>${rows}</tbody></table>` +
    limits(found).map((text) => `<p class="jam-note">${esc(text)}</p>`).join("");
}

const panels = new WeakMap();

function make(app) {
  const box = document.createElement("dialog");
  box.className = "jam-panel";
  box.setAttribute("aria-label", "Play at the output");
  box.innerHTML = `<div class="pane-head"><h2 class="grow">Play at the output</h2>
      <button type="button" class="btn plain" data-close>Close</button></div>
    <form class="broke-form">
      <label>After <input class="input" name="hours" type="number" min="0" step="any" placeholder="the running time"></label>
      <label>&nbsp;<span>hours of running</span></label>
      <button type="submit" class="btn primary">Work it out</button>
    </form>
    <div class="scroll jam-body" tabindex="-1" aria-live="polite"></div>`;
  document.body.append(box);
  const [form, body] = [box.querySelector("form"), box.querySelector(".jam-body")];
  let found = null;
  let turn = 0;

  const work = async () => {
    const mine = ++turn;
    found = null;
    body.innerHTML = `<p class="jam-note">Moving each joint by its play\u2026</p>`;
    const hours = form.hours.value === "" ? null : Number(form.hours.value);
    const answer = await app.whatif("play", { hours }).catch((error) => ({ ok: false, error: error.message }));
    if (mine !== turn) return;
    found = answer.play ?? null;
    body.innerHTML = found ? page(found)
      : `<p class="jam-note">${esc([answer.error, ...(answer.problems ?? [])].join(" "))}</p>`;
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    work();
  });
  app.on("design", () => box.close());
  box.addEventListener("keydown", (event) => event.key === "Escape" && box.close());
  box.addEventListener("click", (event) => {
    if (event.target.closest("[data-close]")) return box.close();
    const drawing = event.target.closest(".jam-chart");
    if (drawing && found) {
      const where = drawing.getBoundingClientRect();
      const x = ((event.clientX - where.left) / where.width) * WIDE;
      const share = Math.min(1, Math.max(0, (x - LEFT) / (WIDE - LEFT - 6)));
      app.clock.set({ mode: "cycle", playing: false, t: share });
      const mark = body.querySelector(".jam-now");
      for (const end of ["x1", "x2"]) mark.setAttribute(end, LEFT + share * (WIDE - LEFT - 6));
    }
  });
  return {
    open() {
      if (!box.open) {
        for (const other of document.querySelectorAll("dialog.jam-panel[open]")) other.close();
        box.show();
        work();
      }
      form.hours.focus();
    },
  };
}

/** Put the command in the program's table of what it can do. */
export function provide(app) {
  app.provide("slack", () => {
    if (!panels.has(app)) panels.set(app, make(app));
    panels.get(app).open();
  });
}
