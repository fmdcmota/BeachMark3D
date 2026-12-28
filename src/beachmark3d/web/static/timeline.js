// The panel under the model: the transport, and one cycle of the motion or the whole life on a log
// time axis. The chart is the slider.

import { crossStrip, lineStrip, logPosition, logValue, moveStrip, placeCross, timeTicks } from "./charts.js";
import { unassessed } from "./compare.js";
import { morph } from "./dom.js";
import { alikeGroups, deciding, modeName, onRow, settle } from "./results.js";
import { failureIcon, icon } from "./icons.js";
import { cap, duration, esc, nice, percent, quantity } from "./text.js";

export const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 4];
const SWEEP_MS = 12000;
const FIRST = 1 / 3600; // the life axis starts at one second, in hours
const HEAT_S = 600; // the report takes about 10 minutes to get fully hot
const ROWS = 5; // as many of the list of failures at least, besides the selected one
const ROW = 24; // the height of one, and what stands over and under them all
const AROUND = 40;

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
    // The leading failure reaches its limit at the time that the answer gives. That time is of
    // the samples that fail, so it stands for the typical case only when they are half or more.
    if ("overall" in life && mode.fail_share >= 0.5) {
      return life.median > 0 ? warmth(hours) / warmth(life.median) : 1;
    }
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

/** The first of the list of failures, in its order, one for all that are alike, and the selected one. */
export function lifeRows(report, selected, most = ROWS) {
  const rows = alikeGroups(report.ranking).slice(0, most).map(([first]) => first);
  const picked = selected?.kind === "mode" && report.ranking.find((r) => r.mode === selected.name);
  if (picked && !rows.includes(picked)) rows.push(picked);
  return rows;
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

const figuresOf = (result, mode) => result.report?.modes?.find((m) => m.mode === mode)?.figures ?? null;

/**
 * The load at what is selected, or null where there is none to plot. Of a failure by load, the
 * limit is the peak at which all loads together would bring it to its limit.
 */
export function selectedLoad(result, selected) {
  if (!result?.loads || !selected) return null;
  const ref = selected.kind === "mode" ? result.places?.[selected.name] : selected;
  if (!ref) return null;
  const joint = ref.kind === "joint" && result.loads.joints?.[ref.name];
  if (joint) {
    const values = joint.force.map((f) => Math.hypot(...f));
    const load = { values, unit: "N", label: `Force at ${nice(ref.name)}` };
    const row = selected.kind === "mode" && result.report?.ranking?.find((r) => r.mode === selected.name);
    const pair = row?.kind === "overload" && deciding(figuresOf(result, row.mode) ?? {}, row, 1);
    if (pair?.value > 0) Object.assign(load, { limit: (Math.max(...values) * pair.limit.value) / pair.value, says: "is its limit" });
    return load;
  }
  const mesh = ref.kind === "mesh" && result.loads.meshes?.[ref.name];
  if (mesh) return { values: mesh.size, unit: "N", label: `Tooth force at ${nice(ref.name)}` };
  return null;
}

/**
 * The heat that friction makes at the selected joint through the cycle, or null where nothing rubs
 * or no temperature was worked out. Its course is that of force times speed, and its average what
 * the test found. The limit is the average at which it would reach the highest temperature.
 */
export function selectedHeat(result, selected) {
  if (!result?.loads || !selected) return null;
  const ref = selected.kind === "mode" ? result.places?.[selected.name] : selected;
  const load = ref?.kind === "joint" && result.loads.joints?.[ref.name];
  const rate = ref && result.motion?.joints?.[ref.name]?.rate;
  const at = figuresOf(result, `${ref?.name}.overheating`);
  const [power, rise, reached, highest] = [
    "friction power", "temperature rise", "temperature reached", "highest service temperature"].map((k) => at?.[k]?.value);
  if (!load?.radial || !rate || !(power > 0)) return null;
  const course = load.radial.map((f, i) => Math.abs(f * (rate[i] ?? 0)));
  const mean = course.reduce((a, b) => a + b, 0) / course.length;
  if (!(mean > 0)) return null;
  const spare = highest - (reached - rise);
  return {
    values: course.map((x) => (x * power) / mean),
    average: power,
    limit: rise > 0 && spare > 0 ? (power * spare) / rise : NaN,
    says: `brings it to ${quantity(highest, "degC")}`,
    unit: "W",
    label: `Friction heat at ${nice(ref.name)}`,
  };
}

/** What can be plotted for the selected thing: [name, series], the most telling one first. */
export function plots(result, selected) {
  const { loads } = result;
  const motor = ["motor", {
    values: loads.effort,
    limit: loads.available,
    unit: loads.unit,
    label: loads.unit === "N" ? "Motor force" : "Motor torque",
  }];
  const load = selectedLoad(result, selected);
  const heat = selectedHeat(result, selected);
  const own = [heat && ["heat", heat], load && ["load", load]].filter(Boolean);
  if (own.length > 1 && !(selected.kind === "mode" && /overheating$/.test(selected.name))) own.reverse();
  // Of a failure of the motor, it is the motor that tells.
  const drive = selected?.kind === "mode" && selected.name.startsWith("drive.");
  return drive ? [motor, ...own] : [...own, motor];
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
    <h2 class="tm-title">Motion</h2>
    <span class="tm-old quiet small" data-tip="From the test before the last change" hidden>Out of date</span>
    <span class="grow"></span>
    <div class="seg" role="radiogroup" aria-label="Timeline view">${view("cycle", "One cycle")}${view("life", "Whole life")}</div>
    <span class="tm-transport">${button("tm-back", "step", "Step back")}${button("tm-play", "play", "Play", "Space")}${button("tm-on", "step", "Step forward")}</span>
    <span class="tm-time num"></span>
    <select class="select tm-speed num" aria-label="Playback speed">
      ${SPEEDS.map((s) => `<option value="${s}">${s}×</option>`).join("")}
    </select>
    ${button("tm-fold", "chevron", "Fold the lower pane")}
  </div>
  <div class="tm-body"></div>
</div>`;

const percentAt = (u) => `${(u * 100).toFixed(2)}%`;

/** How much could not be assessed, with its names on hovering; the results list them. */
function left(report) {
  const count = unassessed(report).length;
  if (!count) return "";
  const names = unassessed(report).map((n) => cap(n.title)).join("\n");
  return `<span class="unknown" title="${esc(names)}">${count} not assessed</span>`;
}

function notice(report) {
  if (!report.ranking.length) {
    return `<strong>${esc(report.ranking_note || "Nothing could be ranked")}</strong>${left(report)}`;
  }
  if (lifeMarks(report).length) return "";
  return `<span>No failure likely before ${esc(duration(lifeEnd(report)))}</span>${left(report)}`;
}

function laneHtml(row, report) {
  const end = lifeEnd(report);
  const bar = lifeBar(row, end);
  if (!bar) {
    const why = row.life.never.low ? "not expected" : `beyond ${duration(lifeEnd(report))}`;
    return `<span class="tm-no tiny quiet">${esc(why)}</span>`;
  }
  const { low, high, median } = bar;
  // The time stands after its range, or before one that runs to the end.
  const after = high < 0.86;
  return (
    `<span class="tm-span" style="left:${percentAt(low)};width:${percentAt(Math.max(high - low, 0.005))}"></span>` +
    (median === null
      ? ""
      : `<span class="tm-median" style="left:${percentAt(median)}"></span>` +
        (after || low > 0.12
          ? `<span class="tm-when num${after ? "" : " before"}" style="left:${percentAt(after ? high : low)}">${esc(duration(row.life.median))}</span>`
          : ""))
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
  const groups = alikeGroups(report.ranking);
  const alike = (row) => {
    const more = (groups.find(([first]) => first === row)?.length ?? 1) - 1;
    return more ? `<span class="quiet num tm-more" data-tip="And ${more} alike">+${more}</span>` : "";
  };
  const body = rows
    .map((row) => {
      const name = nice(modeName(row));
      const range = row.life.never.low
        ? "not expected at this load"
        : `between ${duration(row.life.low)} and ${row.life.never.high ? "never" : duration(row.life.high)}`;
      return (
        `<div class="tm-row" data-key="${esc(row.mode)}" data-mode="${esc(row.mode)}">` +
        `<button type="button" class="tm-name" title="${esc(name)}" aria-label="${esc(`${row.rank}, ${name}, ${range}`)}">` +
        `<span class="tm-rank num">${row.rank}</span>${icon(failureIcon(row.mode))}` +
        `<span class="clip">${esc(onRow(row))}</span>${alike(row)}</button>` +
        `<span class="tm-lane">${laneHtml(row, report)}</span>` +
        `<span class="tm-share num"></span></div>`
      );
    })
    .join("");
  const said = notice(report);
  return (
    `<div class="tm-life">` +
    `<div class="tm-columns tiny quiet">${rows.length ? `<span class="tm-key">When it fails, 5 to 95% of samples</span><span>Limit used</span>` : ""}</div>` +
    (said ? `<div class="tm-notice small">${said}</div>` : "") +
    `<div class="tm-rows">${body}</div>` +
    `<div class="tm-ticks tiny num" aria-hidden="true">${ticks}</div>` +
    `<div class="tm-over-rows tm-slider" role="slider" tabindex="0" aria-label="Running time" ` +
    `aria-valuemin="0" aria-valuemax="1000">` +
    `<span class="tm-wanted" style="left:${percentAt(logPosition(wanted, FIRST, end))}">` +
    `<span class="tiny num">${esc(duration(wanted))} wanted</span></span>` +
    `<span class="tm-cross" hidden><span class="tm-read num"></span></span>` +
    `<span class="tm-cursor"></span></div></div>`
  );
}

export function mount(root, app) {
  root.innerHTML = FRAME();
  const $ = (selector) => root.querySelector(selector);
  const panel = $(".tm");
  const body = $(".tm-body");
  const play = $(".tm-play");
  const speed = $(".tm-speed");
  const time = $(".tm-time");
  let asked = null; // what to plot of the selected thing, where it is not the first of it
  let plot = null; // the drawn plot and its values
  let drawn;
  let period;
  let sweeping = 0;
  let lives = []; // the rows of the whole life as they are drawn
  let hovering = null; // where the crosshair stands, 0 to 1

  const report = () => settle(app.state.result?.report ?? null);
  // The time, the axis and the chart are of one motion. A test's loads belong to its own, also
  // when a newer preview exists; the chart is then marked out of date.
  const motion = () => {
    const { result, design, stale } = app.state;
    if (result?.loads) return result.motion;
    return (stale && design?.motion) || (result?.motion ?? design?.motion ?? null);
  };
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

  function cycleHtml(choices) {
    const { standIn } = app.state;
    const m = motion();
    if (!m) {
      return ['<p class="tm-empty quiet">Say which joint the motor moves, and how fast, to see it move</p>'];
    }
    let series;
    let head;
    if (choices.length) {
      const [name] = choices.find(([n]) => n === asked) ?? choices[0];
      series = choices.find(([n]) => n === name)[1];
      if (choices.length > 1) {
        const choice = ([n, { label }], value) =>
          `<span class="tm-choice" data-key="${n}"><button type="button" data-plot="${n}" aria-pressed="${n === name}">` +
          `<span class="clip">${esc(label)}</span></button>${n === name ? value : ""}</span>`;
        head = (value) => `<div class="tm-choices" role="group" aria-label="What is plotted">${choices.map((c) => choice(c, value)).join("")}</div>`;
      }
    } else {
      series = motionSeries(m);
      if (standIn) {
        head = (value) =>
          `<span class="tm-what clip">${esc(series.label)}</span>${value}` +
          `<span class="tm-note quiet small clip">${series.unit === "deg" ? "Shown at 15 rpm" : "Shown with a stroke in 4 s"} ` +
          `for looking. No speed has been given.</span>`;
      }
    }
    return [lineStrip({ ...series, head, period: m.period }), series.values];
  }

  function draw() {
    const { result, selected, standIn, stale } = app.state;
    const m = motion();
    if (m?.period !== period) {
      period = m?.period;
      if (period) app.clock.set({ speed: defaultSpeed(period) });
    }
    const life = isLife();
    const choices = life || !result?.loads ? [] : plots(result, selected);
    const most = Math.max(ROWS, Math.floor((body.clientHeight - AROUND) / ROW) - 1);
    const rows = life ? lifeRows(report(), selected, most) : [];
    const next = [result, m, life, choices.map(([n, s]) => `${n} ${s.label} ${s.limit}`).join(), rows.map((r) => r.mode).join(), standIn, stale, asked];
    if (!drawn || next.some((x, i) => x !== drawn[i])) {
      drawn = next;
      plot = null;
      lives = rows;
      if (life) morph(body, lifeHtml(report(), rows));
      else {
        stopSweep();
        const [html, values] = cycleHtml(choices);
        morph(body, html);
        if (values) plot = [body.firstElementChild, values];
        if (hovering !== null) cross(hovering);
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
    time.textContent = hours() > wanted ? `${duration(hours())}, ${duration(wanted)} wanted` : `${duration(hours())} of ${duration(wanted)}`;
    body.querySelector(".tm-cursor").style.left = percentAt(position());
    body.querySelectorAll(".tm-row").forEach((el) => {
      const x = damageAt(lives.find((row) => row.mode === el.dataset.mode), hours(), wanted);
      const share = el.querySelector(".tm-share");
      share.textContent = stateText(x);
      share.classList.toggle("fails", x > 1 && !app.state.stale);
    });
  }

  /** The crosshair at `u` of the axis, 0 to 1, with what is read there. Null takes it away. */
  function cross(u) {
    hovering = u;
    if (plot) crossStrip(plot[0], plot[1], u, motion().period);
    else placeCross(body, u, () => duration(logValue(u, FIRST, lifeEnd(report()))));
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

  root.addEventListener("click", (e) => {
    const chosen = e.target.closest("[data-plot]");
    const row = e.target.closest(".tm-name, .tm-share")?.closest("[data-mode]");
    if (chosen) {
      asked = chosen.dataset.plot;
      draw();
      body.querySelector(`[data-plot="${asked}"]`)?.focus({ preventScroll: true });
    } else if (row) app.select({ kind: "mode", name: row.dataset.mode });
    else if (e.target.closest(".tm-play")) toggle();
    else if (e.target.closest(".tm-back")) step(-1);
    else if (e.target.closest(".tm-on")) step(1);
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

  // The crosshair follows a mouse or a pen over the chart.
  body.addEventListener("pointermove", (e) => {
    const box = $(".tm-slider")?.getBoundingClientRect();
    if (!box?.width || e.pointerType === "touch") return;
    const u = (e.clientX - box.left) / box.width;
    const on = u >= 0 && u <= 1 && e.clientY >= box.top && e.clientY <= box.bottom && !e.buttons;
    if (on || hovering !== null) cross(on ? u : null);
  });
  body.addEventListener("pointerleave", () => cross(null));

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
    cross(null);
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
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    // The switch between the two views is no field: space plays there as well.
    const busy = "input:not([name=tm-view]), textarea, select, button, summary, a, [contenteditable]";
    if (e.target.closest?.(busy)) return;
    e.preventDefault();
    toggle();
  });

  for (const event of ["result", "design", "motion", "view", "busy", "layout"]) app.on(event, draw);
  app.on("select", () => {
    asked = null;
    draw();
  });
  app.on("hover", mark);
  app.on("clock", () => (isLife() !== drawn?.[2] ? draw() : update()));
  app.on("frame", update);
  draw();
}
