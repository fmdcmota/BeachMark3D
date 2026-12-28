// Choosing a motor: real motors and servos, each judged on this design.

import { esc } from "./text.js";
import { problemList } from "./words.js";

// The columns, by the name the program gives each check.
const COLUMNS = [
  ["turns", "Turns it", "Torque left at speed against what it takes"],
  ["starts", "Starts it", "Stall torque against what it takes to break away"],
  ["cool", "Stays cool", "What it can hold all day against what is asked all the time"],
  ["fast", "Fast enough", "Speed with no load against the speed asked"],
  ["gearbox", "Gearbox", "What its gearbox is allowed against what is asked of it"],
  ["reaches", "Reaches", "How far it turns against how far the motion goes"],
];
const KINDS = [["", "All kinds"], ["gear", "Gearmotors"], ["servo", "Servos"]];

// Makers give a servo's torque in kg·cm and a gear motor's in N·m: one unit for the whole table.
const newtons = (_, kgcm) => `${Number((kgcm * 0.0980665).toPrecision(2))} N\u00b7m`;
export const said = (text) => text.replace(/([\d.]+) kg\*cm/, newtons).replace("*", "\u00b7").replace("/60deg", " for 60\u00b0");
const site = (url) => new URL(url).hostname.replace(/^www\./, "");
const times = (x) => (x > 10 ? ">10" : x.toFixed(x < 0.995 ? 2 : 1));

function cell({ reserve, why, free }) {
  if (reserve === null) {
    return free
      ? `<td title="Nothing to ask here">\u2013</td>`
      : `<td class="mo-unknown" title="${esc(why)}">?</td>`;
  }
  const level = reserve < 1 ? "mo-fail" : reserve < 1.3 ? "near" : "";
  return `<td class="${level}" title="${esc(why)}">${times(reserve)}</td>`;
}

/** Why a motor falls short, or what is not known of it, in words. */
export function reason(row) {
  const checks = Object.values(row.checks);
  const known = Object.entries(row.checks).filter(([, c]) => c.reserve !== null);
  const [name, worst] = known.reduce((a, b) => (b[1].reserve < a[1].reserve ? b : a),
    ["", { reserve: Infinity }]);
  // Heat has no sentence of its own.
  const why = worst.why || (name === "cool" ? "it is asked for more all the time than it can hold" : "");
  if (worst.reserve < 1) return why;
  const unknown = checks.find((c) => c.reserve === null && !c.free && c.why !== "not judged");
  if (unknown) return `Can't say: ${unknown.why}`;
  if (worst.reserve >= 1.3) return "";
  return name === "cool" ? "Little to spare for heat" : `Little to spare: ${worst.why}`;
}

/** Why no motor could be judged, with what the setup lacks said as its fields say it. */
export function lacking(app, { why, problems = [] }) {
  const said = problemList({ state: { ...app.state, problems } });
  return [why, ...said.map(({ label, text }) => `${label ? `${label}: ` : ""}${text.replace(/\.$/, "")}.`)].filter(Boolean).join(" ");
}

/** Whether the setup still holds every value that choosing this motor wrote. */
export const chosen = (drive, row) => drive?.motor === row.name;

/** The rows that the filters let through. */
export function shown(rows, kind, volts) {
  return rows.filter((r) => (!kind || r.kind.includes(kind)) && (!volts || String(r.volts) === volts));
}

export function table(rows, drive) {
  if (!rows.length) return `<p class="quiet">None with that filter.</p>`;
  const judged = rows.some((r) => Object.values(r.checks).some((c) => c.why !== "not judged"));
  const heads = judged
    ? COLUMNS.map(([, word, tip]) => `<th title="${esc(tip)}">${word}</th>`).join("")
    : "";
  const body = rows.map((row) => {
    const here = chosen(drive, row);
    const why = [judged ? reason(row) : "", row.note].filter(Boolean)
      .map((text) => text[0].toUpperCase() + text.slice(1).replace(/\.$/, "") + ".").join(" ");
    return `<tbody class="${here ? "mo-here" : ""}"><tr>
      <th scope="row">${esc(row.name)}<span>${esc(said(row.given))} stall, ${esc(said(row.speed))}</span></th>
      ${judged ? COLUMNS.map(([name]) => cell(row.checks[name])).join("") : ""}
      <td><button type="button" class="btn plain" data-motor="${esc(row.name)}" aria-pressed="${here}">${
        here ? "Chosen" : "Choose"}</button></td></tr>
      <tr class="mo-why"><td colspan="${judged ? COLUMNS.length + 2 : 2}">${esc(why)}
        <a href="${esc(row.source)}" target="_blank" rel="noreferrer">${esc(site(row.source))}</a>, read ${esc(row.read)}</td></tr></tbody>`;
  });
  return `<table class="mo-table"><thead><tr><th>Motor</th>${heads}<th></th></tr></thead>${body.join("")}</table>`;
}

/** Fill `root` with the table, and keep it in step with the setup. */
export function mount(root, app) {
  root.classList.add("motors");
  root.innerHTML = `
    <div class="pane-head"><h2 class="grow">Motors</h2>
      <select class="select" data-filter="kind" aria-label="Kind">${KINDS.map(
        ([value, word]) => `<option value="${value}">${word}</option>`).join("")}</select>
      <select class="select" data-filter="volts" aria-label="Volts"></select></div>
    <p class="mo-said" role="status"></p>
    <div class="scroll"></div>
    <p class="mo-note">Reserves: what the motor has over what it takes. Below 1 it fails. Most
      figures are stall torques, which the maker does not promise in use.</p>`;
  const [status, scroll] = [root.querySelector(".mo-said"), root.querySelector(".scroll")];
  const volts = root.querySelector('[data-filter="volts"]');
  let found = { rows: [], why: "" };
  let turn = 0;
  let due = true;

  const draw = () => {
    const at = scroll.scrollTop;
    const kind = root.querySelector('[data-filter="kind"]').value;
    status.textContent = found.why;
    status.hidden = !found.why;
    // With nothing read at all, what stands above says why, and no filter is to blame.
    scroll.innerHTML = found.rows.length || !found.why ? table(shown(found.rows, kind, volts.value), app.state.loadcase?.drive) : "";
    scroll.scrollTop = at;
  };

  const read = async () => {
    if (!root.checkVisibility()) return; // read when it is next shown
    due = false;
    const mine = ++turn;
    status.hidden = false;
    status.textContent = "Trying each motor on the design\u2026";
    try {
      const answer = await app.motors();
      if (mine !== turn) return;
      found = { ...answer, why: answer.problems ? lacking(app, answer) : answer.why };
    } catch (error) {
      if (mine !== turn) return;
      found = { rows: found.rows, why: error.message };
    }
    const all = [...new Set(found.rows.map((r) => String(r.volts)))].sort((a, b) => a - b);
    const kept = volts.value;
    volts.innerHTML = `<option value="">Any volts</option>${
      all.map((v) => `<option value="${v}">${v} V</option>`).join("")}`;
    volts.value = kept;
    draw();
  };

  const changed = () => {
    due = true;
    read();
  };
  app.on("loadcase", changed);
  app.on("design", changed);
  root.addEventListener("change", (event) => event.target.dataset.filter && draw());
  root.addEventListener("click", (event) => {
    const name = event.target.closest("button[data-motor]")?.dataset.motor;
    const row = found.rows.find((r) => r.name === name);
    if (row) app.chooseMotor(row);
  });
  return { show: () => (due ? read() : draw()) };
}

let pane = null;

/** The table in a dialog of its own, over whatever is on screen. */
export function open(app) {
  if (!pane) {
    const box = document.createElement("dialog");
    box.className = "motors-dialog";
    box.setAttribute("aria-label", "Choose a motor");
    box.innerHTML = `<div class="mo-root"></div>
      <form method="dialog"><button class="btn primary">Done</button></form>`;
    document.body.append(box);
    pane = { box, ...mount(box.firstElementChild, app) };
  }
  pane.box.showModal();
  pane.show();
}
