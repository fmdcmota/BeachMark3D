// The panel under the model: the transport, and one cycle of the motion or the whole life on a log
// time axis. The chart is the slider.

import { lineStrip, logPosition, logValue, moveStrip, timeTicks } from "./charts.js";
import { morph } from "./dom.js";
import { modeName } from "./results.js";
import { failureIcon, icon } from "./icons.js";
import { duration, esc, nice, percent } from "./text.js";

export const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 4];
const SWEEP_MS = 12000;
const FIRST = 1 / 3600; // the life axis starts at one second, in hours
const HEAT_S = 600; // the report takes about 10 minutes to get fully hot
const ROWS = 5; // failures followed, besides the selected one
const FOLDED = "beachmark-timeline-folded";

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

/** The share of its limit that a failure has reached. */
export const stateText = (x) => (x > 1 ? "over 100%" : percent(x));

export const lifeEnd = (report) => Math.max(report.life_wanted.value * 3, 1);

const coming = (row) => (row.life.never.median ? Infinity : (row.life.median ?? Infinity));

/** The failures expected on the axis: at least 1 sample in 20, with a median time before its end. */
export const lifeMarks = (report) =>
  report.ranking.filter((r) => r.fail_share >= 0.05 && coming(r) <= lifeEnd(report));

/**
 * The failures to follow at `hours`: those past half of their limit then, nearest first, filled up
 * with the next to come; and the selected one. They are listed in the order in which they come.
 */
export function lifeRows(report, hours, selected) {
  const used = (r) => Math.min(1, damageAt(r, hours, report.life_wanted.value));
  const order = (a, b) => (coming(a) === coming(b) ? a.rank - b.rank : coming(a) - coming(b));
  const far = (r) => (used(r) >= 0.5 ? used(r) : 0);
  const soon = (r) => (coming(r) <= lifeEnd(report) ? coming(r) : Infinity);
  const next = (a, b) => (soon(a) === soon(b) ? used(b) - used(a) || order(a, b) : soon(a) - soon(b));
  const rows = [...report.ranking].sort((a, b) => far(b) - far(a) || next(a, b)).slice(0, ROWS);
  const picked = selected?.kind === "mode" && report.ranking.find((r) => r.mode === selected.name);
  if (picked && !rows.includes(picked)) rows.push(picked);
  return rows.sort(order);
}

/**
 * Where the 5 to 95 percent life of a failure lies on the axis, 0 to 1, with its median if that is
 * on the axis too. Null for a failure that does not come on this axis.
 */
export function lifeBar(row, end) {
  const { low, median, high, never } = row.life;
  if (never.low || low === null || low >= end) return null;
  return {
    low: logPosition(low, FIRST, end),
    high: never.high || high === null ? 1 : logPosition(high, FIRST, end),
    median: coming(row) <= end ? logPosition(median, FIRST, end) : null,
  };
}

/** The load at what is selected, or null where there is none to plot. */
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

/** The motion of the driven joint, which is known before any test: its angle or its travel. */
export function motionSeries({ drive, turns }) {
  const values = drive.value;
  const angle = drive.unit === "deg";
  const span = Math.max(...values) - Math.min(...values);
  // A shaft that turns on ends a whole number of turns from where it began.
  const on = angle && Math.abs(values.at(-1) - values[0]) > span / 2;
  return {
    values,
    unit: drive.unit,
    label: `${angle ? "Angle" : "Travel"} of ${nice(drive.joint)}`,
    ramp: on ? Math.sign(values.at(-1) - values[0]) * 360 * turns : 0,
    peak: false,
  };
}

const button = (cls, name, text, keys = "") =>
  `<button type="button" class="btn square ${cls}" aria-label="${text}" data-tip="${text}"` +
  `${keys && ` data-keys="${keys}"`}>${icon(name)}</button>`;

const view = (value, text) =>
  `<label><input type="radio" name="tm-view" value="${value}"><span>${text}</span></label>`;

const FRAME = () => `
<div class="tm">
  <div class="tm-bar">
    <div class="seg" role="radiogroup" aria-label="Timeline view">${view("cycle", "One cycle")}${view("life", "Whole life")}</div>
    <span class="tm-transport">${button("tm-back", "step", "Step back")}${button("tm-play", "play", "Play", "Space")}${button("tm-on", "step", "Step forward")}</span>
    <span class="tm-time num"></span>
    <span class="tm-old quiet small" data-tip="From the test before the last change" hidden>Out of date</span>
    <span class="grow"></span>
    <select class="select tm-speed num" aria-label="Playback speed">
      ${SPEEDS.map((s) => `<option value="${s}">${s}×</option>`).join("")}
    </select>
    ${button("tm-fold", "chevron", "Hide the chart")}
  </div>
  <div class="tm-body"></div>
</div>`;

const percentAt = (u) => `${(u * 100).toFixed(2)}%`;
const brief = (row) => modeName(row).replace(/ past its limit$/, "");

/** What could not be assessed, in one line under the words that say so. */
function unassessed(report) {
  // Named as the results name them: with the place, unless the title already has it.
  const names = report.not_assessed
    .map((n) => {
      const place = nice(n.where);
      const said = n.where === "bodies" || n.title.includes(place.replace(/s$/, ""));
      return said ? n.title : `${place}: ${n.title}`;
    })
    .join("; ");
  if (!names) return "";
  return `<span class="clip" title="${esc(names)}"><span class="unknown">Could not be assessed</span>: ${esc(names)}</span>`;
}

function notice(report) {
  if (!report.ranking.length) return `<strong>Nothing could be assessed</strong>${unassessed(report)}`;
  if (lifeMarks(report).length) return "";
  return `<span>No failure expected before ${esc(duration(lifeEnd(report)))}</span>${unassessed(report)}`;
}

function laneHtml(row, report) {
  const end = lifeEnd(report);
  const bar = lifeBar(row, end);
  if (!bar) {
    const why = row.life.never.low ? "not expected" : `beyond ${duration(lifeEnd(report))}`;
    return `<span class="tm-no tiny quiet">${esc(why)}</span>`;
  }
  const { low, high, median } = bar;
  return (
    `<span class="tm-span" style="left:${percentAt(low)};width:${percentAt(Math.max(high - low, 0.005))}"></span>` +
    (median === null ? "" : `<span class="tm-median" style="left:${percentAt(median)}"></span>`)
  );
}

function lifeHtml(report, rows) {
  const end = lifeEnd(report);
  const wanted = report.life_wanted.value;
  const ticks = timeTicks(FIRST, end, 0.1)
    .filter((t) => t.label)
    .map(({ at, label }) => {
      const side = at < 0.03 ? " first" : at > 0.95 ? " last" : "";
      return `<span class="tm-tick${side}" style="left:${percentAt(at)}">${esc(label)}</span>`;
    })
    .join("");
  const body = rows
    .map((row) => {
      const name = modeName(row);
      const range = row.life.never.low
        ? "not expected at this load"
        : `between ${duration(row.life.low)} and ${row.life.never.high ? "never" : duration(row.life.high)}`;
      return (
        `<div class="tm-row" data-key="${esc(row.mode)}" data-mode="${esc(row.mode)}">` +
        `<button type="button" class="tm-name" title="${esc(name)}" aria-label="${esc(`${name}, ${range}`)}">` +
        `${icon(failureIcon(row.mode))}<span class="clip">${esc(brief(row))}</span></button>` +
        `<span class="tm-lane">${laneHtml(row, report)}</span>` +
        `<span class="tm-share num"></span></div>`
      );
    })
    .join("");
  const said = notice(report);
  return (
    `<div class="tm-life">` +
    `<div class="tm-columns tiny quiet">${rows.length ? "<span>Limit used</span>" : ""}</div>` +
    (said ? `<div class="tm-notice small">${said}</div>` : "") +
    `<div class="tm-rows">${body}</div>` +
    `<div class="tm-ticks tiny num" aria-hidden="true">${ticks}</div>` +
    `<div class="tm-over-rows tm-slider" role="slider" tabindex="0" aria-label="Running time" ` +
    `aria-valuemin="0" aria-valuemax="1000">` +
    `<span class="tm-wanted" style="left:${percentAt(logPosition(wanted, FIRST, end))}">` +
    `<span class="tiny num">wanted ${esc(duration(wanted))}</span></span>` +
    `<span class="tm-cursor"></span></div></div>`
  );
}

function remember(folded) {
  try {
    sessionStorage.setItem(FOLDED, folded ? "1" : "");
  } catch {
    // Private windows may refuse storage. The choice then lasts for this page.
  }
}

function remembered() {
  try {
    return sessionStorage.getItem(FOLDED) === "1";
  } catch {
    return false;
  }
}

export function mount(root, app) {
  root.innerHTML = FRAME();
  const $ = (selector) => root.querySelector(selector);
  const panel = $(".tm");
  const body = $(".tm-body");
  const play = $(".tm-play");
  const speed = $(".tm-speed");
  const fold = $(".tm-fold");
  const time = $(".tm-time");
  let folded = remembered();
  let atSelection = true; // plot the force at the selected place rather than the motor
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
  const position = () =>
    isLife() ? logPosition(hours(), FIRST, lifeEnd(report())) : app.clock.t || 0;

  function stopSweep() {
    cancelAnimationFrame(sweeping);
    sweeping = 0;
  }

  function sweep() {
    const end = lifeEnd(report());
    let from = logPosition(hours(), FIRST, end);
    if (from > 0.999) from = 0;
    const start = performance.now();
    const step = (now) => {
      const u = Math.min(1, from + Math.max(0, now - start) / SWEEP_MS);
      sweeping = u < 1 ? requestAnimationFrame(step) : 0;
      app.clock.set({ life: logValue(u, FIRST, end), playing: u < 1 });
    };
    sweeping = requestAnimationFrame(step);
    app.clock.set({ playing: true });
  }

  function toggle() {
    if (!isLife()) app.clock.set({ playing: !app.clock.playing });
    else if (sweeping) {
      stopSweep();
      app.clock.set({ playing: false });
    } else sweep();
  }

  function seek(u) {
    stopSweep();
    const at = Math.min(1, Math.max(0, u));
    if (isLife()) app.clock.set({ life: logValue(at, FIRST, lifeEnd(report())), playing: false });
    else app.clock.set({ t: Math.min(at, 0.9999), playing: false });
  }

  /** One sample of the cycle, or a hundredth of the life axis. */
  const stride = () => (isLife() ? 0.01 : 1 / (motion()?.drive.value.length || 100));
  const step = (by) => seek(position() + by * stride());

  function cycleHtml(load) {
    const { result, standIn } = app.state;
    const m = motion();
    if (!m) {
      return ['<p class="tm-empty quiet">Say which joint the motor moves, and how fast, to see it move</p>'];
    }
    const loads = result?.loads;
    let series;
    let head;
    if (loads) {
      const motor = {
        values: loads.effort,
        limit: loads.available,
        unit: loads.unit,
        label: loads.unit === "N" ? "Motor force" : "Motor torque",
      };
      series = load && atSelection ? load : motor;
      if (load) {
        const choice = (on, text) =>
          `<button type="button" data-plot="${on ? "load" : "motor"}" title="${esc(text)}" ` +
          `aria-pressed="${on === atSelection}"><span class="clip">${esc(text)}</span></button>`;
        head = `<div class="seg" role="group" aria-label="What is plotted">${choice(false, motor.label)}${choice(true, load.label)}</div>`;
      }
    } else {
      series = motionSeries(m);
      if (standIn) {
        head =
          `<span class="tm-what clip">${esc(series.label)}</span>` +
          `<span class="tm-note quiet small clip">at a stand-in speed until you say how it is driven</span>`;
      }
    }
    return [lineStrip({ ...series, head, period: (loads ? result.motion : m).period }), series.values];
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
    const rows = life ? lifeRows(report(), hours(), selected) : [];
    const next = [result, m, life, load?.label, rows.map((r) => r.mode).join(), standIn, stale, atSelection];
    if (!drawn || next.some((x, i) => x !== drawn[i])) {
      drawn = next;
      plot = null;
      if (life) morph(body, lifeHtml(report(), rows));
      else {
        stopSweep();
        const [html, values] = cycleHtml(load);
        morph(body, html);
        if (values) plot = [body.firstElementChild, values];
      }
      panel.classList.toggle("life", life);
      panel.classList.toggle("old", stale);
      $(".tm-old").hidden = !stale;
      for (const radio of root.querySelectorAll('[name="tm-view"]')) {
        radio.checked = (radio.value === "life") === life;
        radio.disabled = radio.value === "life" && !report();
      }
      $('[value="life"]').parentElement.dataset.tip = report() ? "" : "Run a test to see the whole life";
      for (const el of root.querySelectorAll(".tm-transport button, .tm-speed")) el.disabled = !m && !life;
    }
    update();
    mark();
  }

  /** Move what moves: the playhead, the figures at it and the play button. */
  function update() {
    const playing = isLife() ? !!sweeping : app.clock.playing;
    const label = playing ? "Pause" : "Play";
    if (play.getAttribute("aria-label") !== label) {
      play.setAttribute("aria-label", label);
      play.dataset.tip = label;
      play.innerHTML = icon(playing ? "pause" : "play");
    }
    speed.value = String(app.clock.speed);
    if (isLife()) updateLife();
    else updateCycle();
    const slider = $(".tm-slider");
    slider?.setAttribute("aria-valuenow", String(Math.round(position() * 1000)));
    slider?.setAttribute("aria-valuetext", time.textContent);
  }

  function updateCycle() {
    const t = app.clock.t || 0;
    const p = motion()?.period;
    time.textContent = p ? `${(t * p).toFixed(2)} of ${p.toFixed(2)} s` : "";
    if (plot) moveStrip(plot[0], plot[1], t);
  }

  function updateLife() {
    const r = report();
    const wanted = r.life_wanted.value;
    // Which failures are nearest their limit changes with the time.
    const rows = lifeRows(r, hours(), app.state.selected);
    if (rows.map((x) => x.mode).join() !== drawn?.[4]) return draw();
    time.textContent = `${duration(hours())} of ${duration(wanted)}`;
    body.querySelector(".tm-cursor").style.left = percentAt(position());
    body.querySelectorAll(".tm-row").forEach((el) => {
      const x = damageAt(rows.find((row) => row.mode === el.dataset.mode), hours(), wanted);
      const share = el.querySelector(".tm-share");
      share.textContent = stateText(x);
      share.classList.toggle("fails", x > 1 && !app.state.stale);
    });
  }

  function mark() {
    const { selected, hovered } = app.state;
    for (const el of body.querySelectorAll("[data-mode]")) {
      const is = (ref) => ref?.kind === "mode" && ref.name === el.dataset.mode;
      el.classList.toggle("selected", is(selected));
      el.classList.toggle("hovered", is(hovered));
      el.querySelector(".tm-name").setAttribute("aria-pressed", String(is(selected)));
    }
  }

  function setFolded(to) {
    folded = to;
    panel.classList.toggle("folded", folded);
    const label = folded ? "Show the chart" : "Hide the chart";
    fold.setAttribute("aria-label", label);
    fold.dataset.tip = label;
    fold.setAttribute("aria-expanded", String(!folded));
  }

  root.addEventListener("click", (e) => {
    const chosen = e.target.closest("[data-plot]");
    const row = e.target.closest(".tm-name, .tm-share")?.closest("[data-mode]");
    if (chosen) {
      atSelection = chosen.dataset.plot === "load";
      draw();
    } else if (row) app.select({ kind: "mode", name: row.dataset.mode });
    else if (e.target.closest(".tm-play")) toggle();
    else if (e.target.closest(".tm-back")) step(-1);
    else if (e.target.closest(".tm-on")) step(1);
    else if (e.target.closest(".tm-fold")) {
      setFolded(!folded);
      remember(folded);
    }
  });
  root.addEventListener("change", (e) => {
    if (e.target.name === "tm-view") {
      stopSweep();
      app.clock.set({ mode: e.target.value, playing: false });
    } else if (e.target === speed) app.clock.set({ speed: Number(speed.value) });
  });
  for (const [event, on] of [["pointerover", true], ["pointerout", false]]) {
    body.addEventListener(event, (e) => {
      const el = e.target.closest("[data-mode]");
      if (el && !el.contains(e.relatedTarget)) app.hover(on ? { kind: "mode", name: el.dataset.mode } : null);
    });
  }

  // Pressing or dragging anywhere on the chart moves the playhead.
  body.addEventListener("pointerdown", (e) => {
    const slider = $(".tm-slider");
    if (!slider || e.button || e.target.closest("button, .tm-share, .tm-notice")) return;
    const box = slider.getBoundingClientRect();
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
    slider.focus({ preventScroll: true, focusVisible: false });
    move(e);
  });

  body.addEventListener("keydown", (e) => {
    if (!e.target.matches(".tm-slider") || e.ctrlKey || e.metaKey || e.altKey) return;
    const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10 }[e.key];
    if (by) step(by);
    else if (e.key === "Home") seek(0);
    else if (e.key === "End") seek(1);
    else return;
    e.preventDefault();
  });

  document.addEventListener("keydown", (e) => {
    if (e.code !== "Space" || e.repeat || e.defaultPrevented || play.disabled) return;
    // The switch between the two views is no field: space plays there as well.
    const busy = "input:not([name=tm-view]), textarea, select, button, summary, a, [contenteditable]";
    if (e.target.closest?.(busy)) return;
    e.preventDefault();
    toggle();
  });

  for (const event of ["result", "design", "motion", "view", "busy"]) app.on(event, draw);
  app.on("select", () => {
    atSelection = true;
    draw();
  });
  app.on("hover", mark);
  app.on("clock", () => (isLife() !== drawn?.[2] ? draw() : update()));
  app.on("frame", update);
  setFolded(folded);
  draw();
}
