// Run-up and impact: the machine followed through time. The form says what happens, the program
// works out the motion (dynamics.py), and this file draws speed, load and joint forces over time.

import { post } from "./api.js";
import { cap, esc, nice } from "./text.js";
import { problemList } from "./words.js";

const RUN = [["time", "Time followed", "s", "automatic"], ["rotor", "Rotor inertia", "kg cm\u00b2", "not counted"]];
const STOP = [["stop_at", "Stop at", "deg or mm", ""], ["stop_stiffness", "Stiffness", "N m/deg or N/mm", ""], ["stop_damping", "Damping", "N m s or N s/m", "0"]];
const IMPACT = [["mass", "Mass", "kg", ""], ["height", "Falls from", "m", "0"], ["speed", "Or arrives at", "m/s", "0"],
  ["stiffness", "Stiffness", "N/mm", ""], ["damping", "Damping", "N s/m", "0"], ["time", "Time followed", "s", "three bounces"]];
const DASHES = ["", "5 3", "1.5 3"];
const H = 92, LEFT = 46, RIGHT = 10;

const kept = new WeakMap(); // app -> what was asked and found

const round = (x) => (Math.abs(x) < 1e-9 ? "0" : Math.abs(x) >= 1000 ? x.toFixed(0) : String(Number(x.toPrecision(3))));

/** One strip of the chart: `lines` are [name, values], over the same `time`. */
export function strip(title, unit, time, lines, mark, W = 640) {
  const all = lines.flatMap(([, v]) => v);
  const low = Math.min(0, ...all), high = Math.max(0, ...all);
  const span = high - low || 1;
  const x = (t) => LEFT + ((W - LEFT - RIGHT) * t) / (time.at(-1) || 1);
  const y = (v) => 16 + (H - 30) * (1 - (v - low) / span);
  const paths = lines.map(([, v], i) => `<path class="dy-line" stroke-dasharray="${DASHES[i] ?? ""}" d="${
    v.map((value, k) => `${k ? "L" : "M"}${x(time[k]).toFixed(1)} ${y(value).toFixed(1)}`).join("")}"/>`).join("");
  const names = lines.length > 1 ? lines.map(([name], i) =>
    `<tspan dx="14">${["\u2014", "\u2013 \u2013", "\u00b7\u00b7\u00b7"][i]} ${esc(name)}</tspan>`).join("") : "";
  const at = mark === undefined ? "" : `<line class="dy-mark" x1="${x(mark)}" x2="${x(mark)}" y1="14" y2="${H - 14}"/>`;
  return `<svg class="dy-strip" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)} over time, up to ${round(high)} ${esc(unit)}">
    <text x="${LEFT}" y="10"><tspan class="dy-title">${esc(title)}</tspan> ${esc(unit)}${names}</text>
    <line class="dy-axis" x1="${LEFT}" x2="${W - RIGHT}" y1="${y(0)}" y2="${y(0)}"/>
    <text class="dy-num" x="${LEFT - 5}" y="${y(high) + 4}">${round(high)}</text>
    ${low < 0 ? `<text class="dy-num" x="${LEFT - 5}" y="${y(low)}">${round(low)}</text>` : ""}
    <text class="dy-num" x="${LEFT - 5}" y="${low < 0 || !high ? y(0) + 3 : y(0)}">0</text>
    ${at}${paths}</svg>`;
}

// "rod buckles" after the part "rod" would say its name twice.
const without = (words, name) => (words.startsWith(`${name} `) ? words.slice(name.length + 1) : words);

/** The answer of a run: what it says, the curves, the joints and the checks. */
export function findings(found, width = 640) {
  const mark = found.impact ? found.impact.at : found.joints[0]?.at;
  const strips = found.kind === "impact" ? [] : [strip("Speed of the driven joint", found.speed_unit, found.time, [["", found.speed]], undefined, width)];
  strips.push(found.contact
    ? strip("Push of what arrives", "N", found.time, [["", found.contact]], mark, width)
    : strip("Motor", found.torque_unit, found.time, [["", found.torque]], undefined, width));
  if (found.stop) strips.push(strip("Push of the end stop", "", found.time, [["", found.stop]], undefined, width));
  const top = found.joints.slice(0, 3);
  if (top.length) strips.push(strip("Force in the joints", "N", found.time, top.map((j) => [nice(j.name), j.force]), mark, width));
  const impact = found.kind === "impact";
  const joints = found.joints.map((j) => `<tr><th scope="row"><button type="button" class="link" data-joint="${esc(j.name)}">${esc(cap(nice(j.name)))}</button></th>
    <td>${round(j.peak)}</td><td>${round(j.at)}</td>${impact
      ? `<td>${round(j.standing)}</td><td>${j.factor ? `${round(j.factor)}\u00d7` : "\u2013"}</td>` : ""}</tr>`).join("");
  const checks = found.checks.slice(0, 12).map((c) => `<tr class="${c.reserve < 1 ? "dy-fail" : ""}">
    <th scope="row"><button type="button" class="link" data-part="${esc(c.part)}">${esc(cap(nice(c.part)))}</button> ${esc(without(c.name, nice(c.part)))}${
      c.where !== c.part ? ` <span class="quiet">at ${esc(nice(c.where.split(".")[0]))}</span>` : ""}</th>
    <td>${round(c.reserve)}</td><td>${c.steady === null ? "\u2013" : round(c.steady)}</td></tr>`).join("");
  return `<div class="dy-says">${found.says.map((s) => `<p>${esc(cap(s))}</p>`).join("")}</div>
    <div class="dy-read num" aria-live="off">\u00a0</div>
    <div class="dy-charts">${strips.join("")}</div>
    <div class="dy-tables">
    <table><thead><tr><th>Joint</th><th>Peak, N</th><th>at, s</th>${impact ? "<th>Standing, N</th><th>Peak over standing</th>" : ""}</tr></thead><tbody>${joints}</tbody></table>
    ${checks ? `<table><thead><tr><th>Strength at the peak, as one overload</th><th>Reserve</th><th>In the steady cycle</th></tr></thead><tbody>${checks}</tbody></table>` : `<p class="quiet">No strength check could be made at the peak.</p>`}
    </div>
    ${found.unchecked ? `<p class="quiet">${found.unchecked} checks could not be made. That is not a pass.</p>` : ""}
    <ul class="dy-notes">${found.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
}

export function mount(root, app) {
  root.dataset.metric = ""; // entered and shown in metric units (inch.js)
  const s = kept.get(app) ?? { kind: "runup", form: {}, found: null, said: "", job: null, share: 0, of: "" };
  kept.set(app, s);
  root.classList.add("dyn");
  root.innerHTML = `<div class="pane-head"><h2 class="grow">Run-up and impact</h2></div>
    <div class="dy-body"><form class="dy-form scroll" novalidate></form><div class="dy-out scroll"></div></div>`;
  const form = root.querySelector(".dy-form");
  const out = root.querySelector(".dy-out");

  const moving = () => (app.state.design?.joints ?? []).filter((j) => j.kind !== "fixed");
  const bodies = () => (app.state.design?.bodies ?? []).filter((b) => b.name !== "world");
  const signature = () => JSON.stringify([app.state.loadcase, app.state.params, app.state.main]);

  const field = ([key, word, unit, empty]) => `<label class="dy-row"><span>${word}</span>
    <input class="input" name="${key}" inputmode="decimal" placeholder="${empty}" value="${esc(s.form[key] ?? "")}"><i>${unit}</i></label>`;
  const select = (key, word, options) => `<label class="dy-row"><span>${word}</span><select class="select" name="${key}">${
    options.map(([value, text]) => `<option value="${esc(value)}"${s.form[key] === value ? " selected" : ""}>${esc(text)}</option>`).join("")}</select></label>`;

  function drawForm() {
    if (!app.state.design) {
      form.innerHTML = `<p class="quiet">Open a design first.</p>`;
      return;
    }
    const kinds = [["runup", "Run-up"], ["impact", "Impact"]].map(([value, word]) =>
      `<button type="button" class="btn plain" data-kind="${value}" aria-pressed="${s.kind === value}">${word}</button>`).join("");
    const rest = s.kind === "runup"
      ? `<p class="quiet">The motor of the setup starts from rest, runs, and is switched off.</p>${RUN.map(field).join("")}
         <details${s.form.stop_joint ? " open" : ""}><summary>End stop</summary>${
           select("stop_joint", "Joint", [["", "None"], ...moving().map((j) => [j.name, nice(j.name)])])}${STOP.map(field).join("")}</details>`
      : `<p class="quiet">A weight lands on a part, pointing down, while the drive is held still.</p>${
         select("body", "Lands on", bodies().map((b) => [b.name, nice(b.name)]))}${IMPACT.map(field).join("")}`;
    form.innerHTML = `<div class="dy-kinds" role="group" aria-label="What happens">${kinds}</div>${rest}
      <div class="dy-go">${s.job
        ? `<button type="button" class="btn" data-stop>Stop</button><progress max="1" value="${s.share}"></progress>`
        : `<button type="submit" class="btn primary">${s.kind === "runup" ? "Run it up" : "Drop it"}</button>`}</div>`;
  }

  // Drawn to the room there is, so that the words of the chart keep their size.
  const width = () => Math.round(Math.min(900, Math.max(320, (out.clientWidth || 664) - 24)));

  function drawOut() {
    const old = s.found && s.of !== signature();
    out.innerHTML = `${s.said ? `<p class="dy-problem" role="alert">${s.said}</p>` : ""}${
      old ? `<p class="dy-problem">The setup has changed since this was worked out. Run it again.</p>` : ""}${
      s.found ? findings(s.found, width()) : s.said ? "" : `<p class="quiet">How fast it gets going, whether it stalls, and what a landing or an end stop does to each joint.</p>`}`;
  }

  async function run() {
    if (s.job) return;
    const asked = { kind: s.kind, ...s.form };
    if (s.kind === "runup") {
      for (const [key] of IMPACT) if (key !== "time") delete asked[key];
    } else asked.body ||= bodies()[0]?.name;
    const job = crypto.randomUUID();
    Object.assign(s, { job, share: 0, said: "" });
    const of = signature();
    drawForm();
    const poll = setInterval(async () => {
      const heard = await post("progress", { job }).catch(() => null);
      if (s.job !== job || !heard?.ok) return;
      s.share = heard.share ?? s.share;
      const bar = form.querySelector("progress");
      if (bar) bar.value = s.share;
    }, 500);
    try {
      s.found = await app.dynamics(asked, job);
      s.of = of;
      app.say(s.found.says[0] ?? "Done");
    } catch (error) {
      if (!error.stopped) {
        const listed = problemList({ state: { ...app.state, problems: error.problems ?? [] } })
          .map(({ label, text }) => esc(`${label ? `${label}: ` : ""}${text}`));
        s.said = [esc(error.message), ...listed].join("<br>");
      }
    }
    clearInterval(poll);
    s.job = null;
    drawForm();
    drawOut();
  }

  form.addEventListener("input", (e) => e.target.name && (s.form[e.target.name] = e.target.value));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    run();
  });
  form.addEventListener("click", (e) => {
    const kind = e.target.closest("[data-kind]")?.dataset.kind;
    if (kind) {
      s.kind = kind;
      delete s.form.time;
      drawForm();
      form.querySelector(`[data-kind="${kind}"]`).focus();
    }
    if (e.target.closest("[data-stop]")) post("stop", { job: s.job });
  });
  out.addEventListener("click", (e) => {
    const { joint, part } = e.target.closest("[data-joint], [data-part]")?.dataset ?? {};
    if (joint) app.select({ kind: "joint", name: joint });
    else if (part && bodies().some((b) => b.name === part)) app.select({ kind: "body", name: part });
  });
  out.addEventListener("pointermove", (e) => {
    const svg = e.target.closest?.(".dy-strip");
    const read = out.querySelector(".dy-read");
    if (!svg || !read || !s.found) return;
    const box = svg.getBoundingClientRect();
    const W = svg.viewBox.baseVal.width;
    const share = (((e.clientX - box.left) / box.width) * W - LEFT) / (W - LEFT - RIGHT);
    const found = s.found;
    const t = Math.min(1, Math.max(0, share)) * found.time.at(-1);
    let k = found.time.findIndex((time) => time >= t);
    if (k < 0) k = found.time.length - 1;
    const load = found.contact ? `push ${round(found.contact[k])} N` : `motor ${round(found.torque[k])} ${found.torque_unit}`;
    const forces = found.joints.slice(0, 3).map((j) => `${nice(j.name)} ${round(j.force[k])} N`);
    read.textContent = [`${round(found.time[k])} s`, `${round(found.speed[k])} ${found.speed_unit}`, load, ...forces].join("   ");
  });

  const again = () => {
    drawForm();
    drawOut();
  };
  app.on("design", () => {
    Object.assign(s, { found: null, said: "", form: {} });
    again();
  });
  app.on("loadcase", drawOut);
  app.on("layout", drawOut);
  app.provide("runup", () => {
    app.go("results");
    app.layout.open("dynamics");
    again();
    form.querySelector("input, select, button")?.focus();
  });
  again();
}
