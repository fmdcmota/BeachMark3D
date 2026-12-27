// The panel under the model: one cycle of the motion, or the whole life on a log time axis.

import { lineStrip, logPosition, logValue, moveStrip, timeTicks } from "./charts.js";
import { modeName } from "./results.js";
import { icon } from "./icons.js";
import { duration, esc, nice, percent } from "./text.js";

export const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 4];
const SWEEP_MS = 12000;
const FIRST = 1 / 3600; // the life axis starts at one second, in hours
const HEAT_S = 600; // the report takes about 10 minutes to get fully hot

/** Real time, unless a cycle would flash by (under 1.5 s) or drag on (over 12 s). */
export function defaultSpeed(period) {
  if (!(period > 0)) return 1;
  if (period < 1) return SPEEDS.findLast((s) => period / s >= 1.5) ?? SPEEDS[0];
  if (period > 12) return SPEEDS.find((s) => period / s <= 12) ?? SPEEDS.at(-1);
  return 1;
}

/**
 * How far a failure has come after `hours` of running, taken from the median estimate:
 * 0 is untouched and 1 is at its limit. `mode` is a row of the ranking, and `wanted` the
 * life that its reserve was worked out for, in hours.
 */
export function damageAt(mode, hours, wanted = Infinity) {
  const { kind, life, reserve } = mode;
  const load = reserve.unlimited?.median ? 0 : 1 / reserve.median;
  if (kind === "wear" || kind === "fatigue") {
    if (life.high === 0 || life.median === 0) return 1;
    return life.median > 0 ? hours / life.median : 0;
  }
  if (kind === "heat") {
    const warmth = (h) => -Math.expm1((-3 * h * 3600) / HEAT_S);
    return (load * warmth(hours)) / warmth(wanted);
  }
  return load;
}

/** The share of its limit that a failure has reached, as the table says it. */
export const stateText = (x) => (x >= 1 ? "past its limit" : percent(x));

export const lifeEnd = (report) => Math.max(report.life_wanted.value * 3, 1);

/** The failures worth a marker: at least 1 sample in 20, with a median time on the axis. */
export function lifeMarks(report) {
  const end = lifeEnd(report);
  return report.ranking
    .filter((r) => r.fail_share >= 0.05 && !r.life.never.median && r.life.median !== null)
    .filter((r) => r.life.median <= end)
    .slice(0, 6)
    .map((row) => {
      const at = logPosition(row.life.median, FIRST, end);
      return {
        row,
        at,
        low: logPosition(row.life.low ?? end, FIRST, end),
        high: row.life.never.high ? 1 : logPosition(row.life.high, FIRST, end),
      };
    })
    .sort((a, b) => a.at - b.at)
    .map(spread);
}

const APART = 0.035; // of the axis: room for one rank number beside the next

/** Puts `number`, where a mark's rank is written, clear of its neighbours and of the ends. */
function spread(mark, i, marks) {
  const least = i ? marks[i - 1].number + APART : 0.01;
  const most = 0.99 - (marks.length - 1 - i) * APART;
  mark.number = Math.min(most, Math.max(least, mark.at));
  return mark;
}

/** The load at what is selected, or null where the motor's own effort is the thing to plot. */
export function selectedLoad(result, selected) {
  if (!result?.loads || !selected) return null;
  const ref = selected.kind === "mode" ? result.places?.[selected.name] : selected;
  if (!ref) return null;
  const joint = ref.kind === "joint" && result.loads.joints?.[ref.name];
  if (joint) {
    const values = joint.force.map((f) => Math.hypot(...f));
    return { values, unit: "N", label: `Force at ${nice(ref.name)}` };
  }
  const mesh = ref.kind === "mesh" && result.loads.meshes?.[ref.name];
  if (mesh) return { values: mesh.size, unit: "N", label: `Tooth force at ${nice(ref.name)}` };
  return null;
}

// icons.js has no pause.
const PAUSE = '<svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 5v10M12.5 5v10"/></svg>';

const FRAME = `
<div class="tm">
  <div class="tm-bar">
    <div class="tm-views" role="group" aria-label="Timeline view">
      <button type="button" class="tool" data-view="cycle">One cycle</button>
      <button type="button" class="tool" data-view="life">Whole life</button>
    </div>
    <button type="button" class="btn square tm-play"></button>
    <input type="range" class="tm-scrub" min="0" max="1000" step="1" aria-label="Position in time">
    <span class="tm-time num"></span>
    <select class="select tm-speed" aria-label="Playback speed">
      ${SPEEDS.map((s) => `<option value="${s}">${s}×</option>`).join("")}
    </select>
  </div>
  <div class="tm-body"></div>
</div>`;

const percentAt = (u) => `${(u * 100).toFixed(2)}%`;
const OLD = '<span class="tm-old quiet small">From the test before the last change</span>';

function axisHtml(report) {
  const end = lifeEnd(report);
  const wanted = report.life_wanted.value;
  const ticks = timeTicks(FIRST, end, 0.12)
    .map(({ at, label }) => {
      const side = at < 0.03 ? " start" : at > 0.95 ? " end" : "";
      return `<span class="tm-tick${side}" style="left:${percentAt(at)}">${esc(label)}</span>`;
    })
    .join("");
  const found = lifeMarks(report);
  // How far apart the 5 and 95 percent lives lie, for the failure that leads.
  const lead = found.find((m) => m.row === report.ranking[0]);
  const range = lead
    ? `<span class="tm-range" style="left:${percentAt(lead.low)};width:${percentAt(lead.high - lead.low)}"></span>`
    : "";
  const marks = found
    .map(({ row, at, number }) => {
      const tip = `${row.rank}. ${modeName(row)}: ${duration(row.life.median)}, 5 to 95 range ` +
        `${duration(row.life.low)} to ${row.life.never.high ? "never" : duration(row.life.high)}`;
      return (
        `<span class="tm-at" data-mode="${esc(row.mode)}" style="left:${percentAt(at)}"></span>` +
        `<button type="button" class="tm-mark num" style="left:${percentAt(number)}" ` +
        `data-mode="${esc(row.mode)}" title="${esc(tip)}" aria-label="${esc(tip)}">${row.rank}</button>`
      );
    })
    .join("");
  const none = marks ? "" : '<span class="tm-none quiet">No likely failure on this time scale</span>';
  return (
    `<div class="tm-axis small"><div class="tm-track">` +
    `<span class="tm-wanted" style="left:${percentAt(logPosition(wanted, FIRST, end))}">` +
    `<span class="num">wanted ${esc(duration(wanted))}</span></span>` +
    `${none}${range}${marks}${ticks}<span class="tm-cursor"></span></div></div>`
  );
}

/** The three failures to follow through the life: the leading ones, and the selected one. */
function followed(report, selected) {
  const rows = report.ranking.slice(0, 3);
  const picked = selected?.kind === "mode" && report.ranking.find((r) => r.mode === selected.name);
  if (picked && !rows.includes(picked)) rows[rows.length - 1] = picked;
  return rows;
}

function damageHtml(rows, old) {
  const body = rows
    .map(
      (row) =>
        `<tr data-mode="${esc(row.mode)}"><td class="num">${row.rank}</td>` +
        `<td title="${esc(modeName(row))}">${esc(modeName(row))}</td><td class="num tm-share"></td></tr>`,
    )
    .join("");
  return (
    `<table class="tm-damage small"><thead><tr><th></th>` +
    `<th>Failure${old ? ` ${OLD}` : ""}</th><th class="num">Share of limit</th></tr></thead>` +
    `<tbody>${body}</tbody></table>`
  );
}

export function mount(root, app) {
  root.innerHTML = FRAME;
  const $ = (selector) => root.querySelector(selector);
  const panel = $(".tm");
  const body = $(".tm-body");
  const scrub = $(".tm-scrub");
  const play = $(".tm-play");
  const speed = $(".tm-speed");
  const lifeButton = $('[data-view="life"]');
  let plot = null; // the drawn plot and its values
  let drawn;
  let period;
  let sweeping = 0;

  const report = () => app.state.result?.report ?? null;
  // A preview of a changed drive is newer than the motion of the last test.
  const motion = () =>
    (app.state.stale && app.state.design?.motion) ||
    (app.state.result?.motion ?? app.state.design?.motion ?? null);
  const isLife = () => app.clock.mode === "life" && !!report();
  const hours = () => Math.max(app.clock.life || 0, FIRST);

  function stopSweep() {
    cancelAnimationFrame(sweeping);
    sweeping = 0;
  }

  function sweep() {
    const end = lifeEnd(report());
    let from = logPosition(hours(), FIRST, end);
    if (from > 0.999) from = 0;
    const start = performance.now();
    app.clock.set({ playing: true });
    const step = (now) => {
      const u = Math.min(1, from + Math.max(0, now - start) / SWEEP_MS);
      app.clock.set({ life: logValue(u, FIRST, end), playing: u < 1 });
      sweeping = u < 1 ? requestAnimationFrame(step) : 0;
      update();
    };
    sweeping = requestAnimationFrame(step);
  }

  function toggle() {
    if (!isLife()) app.clock.set({ playing: !app.clock.playing });
    else if (sweeping) {
      stopSweep();
      app.clock.set({ playing: false });
    } else sweep();
    update();
  }

  function seek(u) {
    stopSweep();
    const at = Math.min(1, Math.max(0, u));
    if (isLife()) app.clock.set({ life: logValue(at, FIRST, lifeEnd(report())), playing: false });
    else app.clock.set({ t: Math.min(at, 0.9999), playing: false });
    update();
  }

  function drawCycle(load) {
    const { result, standIn, stale } = app.state;
    const loads = result?.loads;
    if (!loads) {
      const text = !motion()
        ? "Say which joint the motor moves, and how fast, to see it move"
        : standIn
          ? "Shown at a slow stand-in speed until you say how it is driven"
          : "Run a test to plot the motor torque through the cycle";
      body.innerHTML = `<p class="tm-empty quiet">${text}</p>`;
      return;
    }
    const series = load ?? {
      values: loads.effort,
      limit: loads.available,
      unit: loads.unit,
      label: loads.unit === "N" ? "Motor force" : "Motor torque",
    };
    body.innerHTML = lineStrip({ ...series, period: result.motion.period });
    const el = body.firstElementChild;
    if (stale) el.querySelector(".tm-head").insertAdjacentHTML("beforeend", OLD);
    plot = [el, series.values];
  }

  function draw() {
    const { result, selected, standIn, stale } = app.state;
    const m = motion();
    if (m?.period !== period) {
      period = m?.period;
      if (period) app.clock.set({ speed: defaultSpeed(period) });
    }
    const life = isLife();
    const load = life ? null : selectedLoad(result, selected);
    const rows = life ? followed(report(), selected) : [];
    const next = [result, m, life, load?.label, rows.map((r) => r.mode).join(), standIn, stale];
    if (!drawn || next.some((x, i) => x !== drawn[i])) {
      drawn = next;
      plot = null;
      if (life) body.innerHTML = axisHtml(report()) + damageHtml(rows, stale);
      else {
        stopSweep();
        drawCycle(load);
      }
      panel.classList.toggle("life", life);
      panel.classList.toggle("old", stale);
      panel.classList.toggle("tested", !!result);
      for (const button of root.querySelectorAll("[data-view]")) {
        button.setAttribute("aria-pressed", String((button.dataset.view === "life") === life));
      }
      lifeButton.disabled = !report();
      lifeButton.title = report() ? "" : "Run a test to see the whole life";
      play.disabled = scrub.disabled = speed.disabled = !m && !life;
    }
    update();
    mark();
  }

  function update() {
    const playing = isLife() ? !!sweeping : app.clock.playing;
    const label = `${playing ? "Pause" : "Play"} (space)`;
    if (play.getAttribute("aria-label") !== label) {
      play.setAttribute("aria-label", label);
      play.title = label;
      play.innerHTML = playing ? PAUSE : icon("play");
    }
    speed.value = String(app.clock.speed);
    if (isLife()) updateLife();
    else updateCycle();
    scrub.setAttribute("aria-valuetext", $(".tm-time").textContent);
  }

  function updateCycle() {
    const t = app.clock.t || 0;
    scrub.value = String(Math.round(t * 1000));
    const p = motion()?.period;
    $(".tm-time").textContent = p ? `${(t * p).toFixed(2)} of ${p.toFixed(2)} s` : "";
    if (plot) moveStrip(plot[0], plot[1], t);
  }

  function updateLife() {
    const r = report();
    const u = logPosition(hours(), FIRST, lifeEnd(r));
    scrub.value = String(Math.round(u * 1000));
    $(".tm-time").textContent = `after ${duration(hours())}`;
    const cursor = body.querySelector(".tm-cursor");
    if (!cursor) return;
    cursor.style.left = percentAt(u);
    for (const tr of body.querySelectorAll("tbody tr")) {
      const row = r.ranking.find((x) => x.mode === tr.dataset.mode);
      const x = damageAt(row, hours(), r.life_wanted.value);
      tr.classList.toggle("past", x >= 1);
      tr.querySelector(".tm-share").textContent = stateText(x);
    }
  }

  function mark() {
    const { selected, hovered } = app.state;
    for (const el of body.querySelectorAll("[data-mode]")) {
      const is = (ref) => ref?.kind === "mode" && ref.name === el.dataset.mode;
      el.classList.toggle("selected", is(selected));
      el.classList.toggle("hovered", is(hovered));
    }
  }

  root.addEventListener("click", (e) => {
    const view = e.target.closest("[data-view]");
    const mode = e.target.closest("[data-mode]");
    if (view) {
      stopSweep();
      app.clock.set({ mode: view.dataset.view, playing: false });
      draw();
    } else if (mode) app.select({ kind: "mode", name: mode.dataset.mode });
    else if (e.target.closest(".tm-play")) toggle();
  });
  for (const [event, on] of [["pointerover", true], ["pointerout", false]]) {
    body.addEventListener(event, (e) => {
      const el = e.target.closest("[data-mode]");
      if (el) app.hover(on ? { kind: "mode", name: el.dataset.mode } : null);
    });
  }
  scrub.addEventListener("input", () => seek(Number(scrub.value) / 1000));
  speed.addEventListener("change", () => {
    app.clock.set({ speed: Number(speed.value) });
    update();
  });

  // Dragging on the plot or on the life axis moves time.
  body.addEventListener("pointerdown", (e) => {
    const area = e.target.closest(".tm-area, .tm-track");
    if (!area || e.target.closest("button")) return;
    const box = area.getBoundingClientRect();
    const move = (at) => seek((at.clientX - box.left) / box.width);
    const done = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", done);
      window.removeEventListener("pointercancel", done);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", done);
    window.addEventListener("pointercancel", done);
    e.preventDefault();
    move(e);
  });

  document.addEventListener("keydown", (e) => {
    if (e.code !== "Space" || e.repeat || e.defaultPrevented || play.disabled) return;
    if (e.target.closest?.("input:not([type=range]), textarea, select, button, summary, a")) return;
    e.preventDefault();
    toggle();
  });

  for (const event of ["result", "design", "motion", "select", "view", "busy"]) app.on(event, draw);
  app.on("hover", mark);
  app.on("clock", () => (isLife() !== drawn?.[2] ? draw() : update()));
  app.on("frame", update);
  draw();
}
