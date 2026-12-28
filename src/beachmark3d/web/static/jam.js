// If it jams: what the motor can push with when something blocks the output, and what that breaks.
// A what-if beside the model. It is never part of the verdict, and nothing is worked out until asked.

import { cap, esc, nice } from "./text.js";

const WIDE = 360;
const HIGH = 130;
const LEFT = 44;
const FOOT = 18;

const figure = (x) => (x >= 1000 ? Math.round(x).toString() : String(Number(x.toPrecision(3))));
const unitOf = (found) => found.unit.replace("N*m", "N·m");
const times = (x) => (x === null ? "over 100" : x >= 10 ? Math.round(x).toString() : x.toFixed(2));
const failing = (x) => x !== null && x < 1;

/** The force through the cycle. Steps beyond what is printed run along the top, dashed. */
export function chart(found) {
  const { at, force, capped } = found;
  const free = force.filter((_, i) => !capped[i]);
  const top = (free.length ? Math.max(...free) : Math.max(...force)) * 1.15 || 1;
  const x = (share) => LEFT + share * (WIDE - LEFT - 6);
  const y = (f) => 6 + (1 - Math.min(f, top) / top) * (HIGH - FOOT - 6);
  const runs = [];
  at.forEach((share, i) => {
    const point = `${x(share).toFixed(1)},${y(capped[i] ? top : force[i]).toFixed(1)}`;
    if (!runs.length || runs.at(-1).capped !== capped[i]) {
      const join = runs.length ? [runs.at(-1).points.at(-1)] : [];
      runs.push({ capped: capped[i], points: [...join, point] });
    } else runs.at(-1).points.push(point);
  });
  const line = (run) => `<polyline class="jam-line${run.capped ? " jam-over" : ""}" points="${run.points.join(" ")}"/>`;
  const tick = (value) => `<line class="jam-rule" x1="${LEFT}" x2="${WIDE - 6}" y1="${y(value)}" y2="${y(value)}"/>` +
    `<text x="${LEFT - 4}" y="${y(value) + 3}" text-anchor="end">${figure(Number((value).toPrecision(2)))}</text>`;
  return `<svg class="jam-chart" viewBox="0 0 ${WIDE} ${HIGH}" role="img" aria-label="Force the motor pushes with through the cycle, ${esc(unitOf(found))}">` +
    tick(0) + tick(top / 2) + tick(top) + runs.map(line).join("") +
    `<text x="${LEFT}" y="${HIGH - 4}">start of cycle</text><text x="${WIDE - 6}" y="${HIGH - 4}" text-anchor="end">end</text>` +
    `<line class="jam-now" x1="-9" x2="-9" y1="6" y2="${HIGH - FOOT}"/></svg>`;
}

/** A failure with its place, each said once. */
function named({ where, title }) {
  const place = cap(nice(where));
  return where === "drive" || title.toLowerCase().startsWith(`${place.toLowerCase()} `) ? title : `${place}: ${title}`;
}

/** The sentences that say what the figures do and do not count. */
export function limits(found) {
  const out = [];
  const energy = found.energy === null ? ""
    : ` The moving parts carry up to ${figure(found.energy >= 1 ? found.energy : found.energy * 1000)} ${found.energy >= 1 ? "J" : "mJ"} at speed.`;
  out.push(`Pushing only. A blow at speed is not counted.${energy}`);
  if (found.friction === "low") out.push("Friction is taken at the low end of its range, as the better it is oiled the harder it jams.");
  if (found.given === null) out.push(`No load on the output was given, so the block stands against the motion at ${cap(nice(found.output))}.`);
  out.push("A flexing frame, backlash and a motor's current limit make it kinder than shown. Wear, heat and cracking are not looked at.");
  if (found.unlooked.length) out.push(`Not everything about strength is checked at: ${found.unlooked.map((name) => cap(nice(name))).join(", ")}.`);
  return out;
}

export function page(found) {
  const rows = found.rows.slice(0, 12).map((row, i) =>
    `<tr><th scope="row"><button type="button" class="link" data-row="${i}">${esc(named(row))}</button></th>` +
    `<td>${times(row.usual)}</td><td class="${failing(row.reserve) ? "jam-fail" : ""}">${times(row.reserve)}${found.cut && row.reserve !== null && !failing(row.reserve) ? " at most" : ""}</td></tr>`).join("");
  return `<p class="jam-answer">${esc(found.sentence)}</p>` +
    `<p class="jam-key">Force at the output when blocked there, ${esc(unitOf(found))}. Click to see the machine at that moment.${found.cut ? ` Dashed: more than ${figure(found.most)} ${esc(unitOf(found))}.` : ""}</p>` +
    chart(found) +
    (rows ? `<table class="jam-table"><thead><tr><th>Failure</th><th>In use</th><th>Jammed</th></tr></thead><tbody>${rows}</tbody></table>` +
      `<p class="jam-key">Reserves: how many times more it would take. Below 1 it gives way.${found.cut
        ? " The force is cut where the dashed line runs, so a reserve above 1 is not a pass." : ""}</p>` : "") +
    limits(found).map((text) => `<p class="jam-note">${esc(text)}</p>`).join("");
}

const panels = new WeakMap();

function make(app) {
  const box = document.createElement("dialog");
  box.className = "jam-panel";
  box.setAttribute("aria-label", "If it jams");
  box.innerHTML = `<div class="pane-head"><h2 class="grow">If it jams</h2>
      <button type="button" class="btn plain" data-close>Close</button></div>
    <p class="jam-stale" hidden>The setup has changed. <button type="button" class="link" data-again>Work it out again</button></p>
    <div class="scroll jam-body" tabindex="-1" aria-live="polite"></div>`;
  document.body.append(box);
  const [stale, body] = [box.querySelector(".jam-stale"), box.querySelector(".jam-body")];
  let found = null;
  let turn = 0;

  const show = (share) => {
    app.clock.set({ mode: "cycle", playing: false, t: share });
    const mark = body.querySelector(".jam-now");
    const x = LEFT + share * (WIDE - LEFT - 6);
    mark?.setAttribute("x1", x);
    mark?.setAttribute("x2", x);
  };
  const work = async () => {
    const mine = ++turn;
    found = null;
    stale.hidden = true;
    body.innerHTML = `<p class="jam-note">Blocking it at each step of the cycle\u2026</p>`;
    const answer = await app.whatif("jam").catch((error) => ({ ok: false, error: error.message }));
    if (mine !== turn) return;
    found = answer.jam ?? null;
    body.innerHTML = found ? page(found)
      : `<p class="jam-answer">${esc(answer.error)}</p>` + (answer.problems ?? []).map((p) => `<p class="jam-note">${esc(p)}</p>`).join("");
  };
  const old = () => {
    if (box.open && found) stale.hidden = false;
  };
  app.on("loadcase", old);
  app.on("design", () => box.close());
  box.addEventListener("keydown", (event) => event.key === "Escape" && box.close());
  box.addEventListener("click", (event) => {
    if (event.target.closest("[data-close]")) return box.close();
    if (event.target.closest("[data-again]")) return work();
    const row = event.target.closest("[data-row]");
    if (row && found) {
      const { at, id } = found.rows[Number(row.dataset.row)];
      if (app.state.result?.report.ranking.some((r) => r.mode === id)) app.select({ kind: "mode", name: id });
      return show(at);
    }
    const drawing = event.target.closest(".jam-chart");
    if (drawing && found) {
      const where = drawing.getBoundingClientRect();
      const x = ((event.clientX - where.left) / where.width) * WIDE;
      show(Math.min(1, Math.max(0, (x - LEFT) / (WIDE - LEFT - 6))));
    }
  });
  return {
    open() {
      if (!box.open) box.show();
      box.querySelector("[data-close]").focus();
      work();
    },
  };
}

/** Put the command in the program's table of what it can do. */
export function provide(app) {
  app.provide("jam", () => {
    if (!panels.has(app)) panels.set(app, make(app));
    panels.get(app).open();
  });
}
