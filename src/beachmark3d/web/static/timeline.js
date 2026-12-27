// The bar under the viewport: one cycle of the motion, or the whole life on a log time axis.

import { lineStrip, logPosition, logValue, moveStrip, timeTicks } from "./charts.js";
import { modeName } from "./results.js";
import { duration, esc, fmt, nice } from "./text.js";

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

export function speedNote(speed) {
  if (speed === 1) return "real time";
  return speed < 1 ? `shown at 1/${Math.round(1 / speed)} speed` : `shown at ${speed}× speed`;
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

const STATE = {
  wear: (p) => `wear used ${p}`,
  fatigue: (p) => `fatigue life used ${p}`,
  heat: (p) => `heat at ${p} of limit`,
  overload: (p) => `load at ${p} of limit`,
  function: (p) => `demand at ${p} of available`,
};

export function stateText(mode, x) {
  const p = x > 9.99 ? "over 999%" : x > 0 && x < 0.005 ? "<1%" : `${Math.round(x * 100)}%`;
  return (STATE[mode.kind] ?? STATE.overload)(p);
}

export const lifeEnd = (report) => Math.max(report.life_wanted.value * 3, 1);

/** The failures worth a marker: at least 1 sample in 20, with a median time on the axis. */
export function lifeMarks(report) {
  const end = lifeEnd(report);
  const lanes = [-1, -1, -1];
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
    .map((mark) => {
      let lane = lanes.findIndex((last) => mark.at - last > 0.07);
      if (lane < 0) lane = lanes.indexOf(Math.min(...lanes));
      lanes[lane] = mark.at;
      return { ...mark, lane };
    });
}

/** The load worth drawing beside the drive effort for what is selected. */
export function selectedLoad(result, selected) {
  if (!result?.loads || !selected) return null;
  const ref = selected.kind === "mode" ? result.places?.[selected.name] : selected;
  if (!ref) return null;
  const joint = ref.kind === "joint" && result.loads.joints?.[ref.name];
  if (joint) {
    const values = joint.force.map((f) => Math.hypot(...f));
    return { values, unit: "N", label: `Load on ${nice(ref.name)}` };
  }
  const mesh = ref.kind === "mesh" && result.loads.meshes?.[ref.name];
  if (mesh) return { values: mesh.size, unit: "N", label: `Tooth force at ${nice(ref.name)}` };
  return null;
}

const PLAY = '<svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="M7 4.500v11l8.500-5.500z"/></svg>';
const PAUSE = '<svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="M7.500 5v10M12.500 5v10"/></svg>';

const FRAME = `
<div class="timeline">
  <div class="tl-bar">
    <div class="seg" role="group" aria-label="Timeline view">
      <button type="button" data-view="cycle">One cycle</button>
      <button type="button" data-view="life">Whole life</button>
    </div>
    <button type="button" class="btn icon tl-play"></button>
    <input type="range" class="tl-scrub" min="0" max="1000" step="1" aria-label="Position in time">
    <span class="tl-time num"></span>
    <span class="tl-speed">
      <select class="select" aria-label="Playback speed">
        ${SPEEDS.map((s) => `<option value="${s}">${s}×</option>`).join("")}
      </select>
      <span class="tl-note small muted"></span>
    </span>
  </div>
  <div class="tl-chart"></div>
</div>`;

const percentAt = (u) => `${(u * 100).toFixed(2)}%`;

function axisHtml(report) {
  const end = lifeEnd(report);
  const wanted = report.life_wanted.value;
  const ticks = timeTicks(FIRST, end, 0.12)
    .map(
      (t) =>
        `<span class="tick" style="left:${percentAt(t.at)}">` +
        `${t.at < 0.97 ? esc(t.label) : ""}</span>`,
    )
    .join("");
  const marks = lifeMarks(report)
    .map(({ row, at, low, high, lane }) => {
      const tip = `${row.rank}. ${modeName(row)}: ${duration(row.life.median)}, 5 to 95 range ` +
        `${duration(row.life.low)} to ${row.life.never.high ? "never" : duration(row.life.high)}`;
      return (
        `<span class="range lane${lane}" style="left:${percentAt(low)};width:${percentAt(high - low)}"></span>` +
        `<button type="button" class="mark lane${lane} num" style="left:${percentAt(at)}" ` +
        `data-mode="${esc(row.mode)}" title="${esc(tip)}" aria-label="${esc(tip)}">${row.rank}</button>`
      );
    })
    .join("");
  const none = marks
    ? ""
    : `<span class="no-mark small faint">No likely failure on this time scale</span>`;
  return (
    `<div class="life-axis"><div class="life-track">${ticks}` +
    `<span class="wanted" style="left:${percentAt(logPosition(wanted, FIRST, end))}">` +
    `<span class="num">wanted ${esc(duration(wanted))}</span></span>` +
    `${none}${marks}<span class="life-cursor"></span></div></div>`
  );
}

function lifeHtml(report) {
  const rows = report.ranking
    .slice(0, 3)
    .map(
      (row) =>
        `<li data-mode="${esc(row.mode)}"><span class="rank num">${row.rank}</span>` +
        `<span class="name">${esc(modeName(row))}</span><span class="meter"><i></i></span>` +
        `<span class="state num"></span></li>`,
    )
    .join("");
  return (
    axisHtml(report) +
    `<ul class="damage">${rows}</ul>` +
    `<p class="illustration small faint">Illustration from the median estimate</p>`
  );
}

export function mount(root, app) {
  root.innerHTML = FRAME;
  const $ = (selector) => root.querySelector(selector);
  const chart = $(".tl-chart");
  const scrub = $(".tl-scrub");
  const play = $(".tl-play");
  const speed = $(".select");
  let strips = [];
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

  function drawCycle() {
    const loads = app.state.result?.loads;
    if (!loads) {
      const text = !motion()
        ? "Say which joint the motor moves, and how fast, to see it move."
        : app.state.standIn
          ? "Shown at a slow stand-in speed until you say how it is driven."
          : "Run a test to see the drive effort through the cycle.";
      chart.innerHTML = `<p class="tl-empty muted">${text}</p>`;
      return;
    }
    const series = [
      { values: loads.effort, limit: loads.available, unit: loads.unit, label: "Drive effort" },
    ];
    const extra = selectedLoad(app.state.result, app.state.selected);
    if (extra) series.push(extra);
    chart.innerHTML = series.map(lineStrip).join("");
    chart.classList.toggle("old", app.state.stale);
    if (app.state.stale) chart.insertAdjacentHTML("afterbegin", `<p class="tl-old small">From the last test, before the setup changed</p>`);
    strips = [...chart.querySelectorAll(".strip")].map((el, i) => [el, series[i].values]);
  }

  function draw() {
    const m = motion();
    if (m?.period !== period) {
      period = m?.period;
      if (period) app.clock.set({ speed: defaultSpeed(period) });
    }
    const life = isLife();
    const extra = life ? null : selectedLoad(app.state.result, app.state.selected)?.label;
    const next = [app.state.result, m, life, extra, app.state.standIn, app.state.stale];
    if (!drawn || next.some((x, i) => x !== drawn[i])) {
      drawn = next;
      strips = [];
      if (!life) stopSweep();
      if (life) chart.innerHTML = lifeHtml(report());
      else drawCycle();
      for (const button of root.querySelectorAll("[data-view]")) {
        button.setAttribute("aria-pressed", String((button.dataset.view === "life") === life));
        button.disabled = button.dataset.view === "life" && !report();
      }
      root.firstElementChild.classList.toggle("is-life", life);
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
      play.innerHTML = playing ? PAUSE : PLAY;
    }
    speed.value = String(app.clock.speed);
    $(".tl-note").textContent = speedNote(app.clock.speed);
    if (isLife()) updateLife();
    else updateCycle();
    scrub.setAttribute("aria-valuetext", $(".tl-time").textContent);
  }

  function updateCycle() {
    const t = app.clock.t || 0;
    scrub.value = String(Math.round(t * 1000));
    const p = motion()?.period;
    $(".tl-time").textContent = p ? `${(t * p).toFixed(2)} of ${p.toFixed(2)} s` : "";
    for (const [strip, values] of strips) moveStrip(strip, values, t);
  }

  function updateLife() {
    const r = report();
    const u = logPosition(hours(), FIRST, lifeEnd(r));
    scrub.value = String(Math.round(u * 1000));
    $(".tl-time").textContent = `${duration(hours())} of running`;
    const cursor = chart.querySelector(".life-cursor");
    if (!cursor) return;
    cursor.style.left = percentAt(u);
    for (const li of chart.querySelectorAll(".damage li")) {
      const row = r.ranking.find((x) => x.mode === li.dataset.mode);
      const x = damageAt(row, hours(), report().life_wanted.value);
      li.classList.toggle("over", x >= 1);
      li.querySelector("i").style.width = percentAt(Math.min(1, x));
      const text = stateText(row, x);
      li.querySelector(".state").textContent = text;
      li.title = `${modeName(row)}: ${text} after ${duration(hours())} (${fmt(x)} of the limit)`;
    }
  }

  function mark() {
    const { selected, hovered } = app.state;
    for (const el of chart.querySelectorAll("[data-mode]")) {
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
    else if (e.target.closest(".tl-play")) toggle();
  });
  for (const [event, on] of [["pointerover", true], ["pointerout", false]]) {
    chart.addEventListener(event, (e) => {
      const el = e.target.closest("[data-mode]");
      if (el) app.hover(on ? { kind: "mode", name: el.dataset.mode } : null);
    });
  }
  scrub.addEventListener("input", () => seek(Number(scrub.value) / 1000));
  speed.addEventListener("change", () => {
    app.clock.set({ speed: Number(speed.value) });
    update();
  });

  // Dragging on a chart or on the life axis moves time.
  chart.addEventListener("pointerdown", (e) => {
    const area = e.target.closest(".strip-plot, .life-track");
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
