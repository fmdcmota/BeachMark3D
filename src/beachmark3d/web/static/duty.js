// Jobs: the same machine put to several uses, each with a share of the running time, and the
// starts in an hour. In Results, the failures against the jobs.

import { esc } from "./text.js";

const MOST = 12;
// What of the drive a job is offered to change. Anything else typed in the file is kept and listed.
const DRIVE = [["speed", "Speed"], ["stroke_time", "Time for one stroke"], ["motor_torque", "Motor torque"],
  ["motor_force", "Motor force"], ["gear", "Gear"]];

const copy = (x) => JSON.parse(JSON.stringify(x));
const said = (v) => (v === undefined || v === null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
export const loadName = (load, i) => load.name || `load ${i + 1}`;

const free = (cases, stem) => {
  let n = Object.keys(cases).length + 1;
  while (`${stem} ${n}` in cases) n += 1;
  return `${stem} ${n}`;
};

/** A new job. The first press makes two of half the time each, so that the shares add up. */
export function added(cases = {}, from = null) {
  const out = copy(cases);
  if (!from && !Object.keys(out).length) return { "job 1": { share: 0.5 }, "job 2": { share: 0.5 } };
  const hours = Object.values(out).some((c) => "hours" in c);
  const job = from ? copy(out[from]) : {};
  delete job.share;
  delete job.hours;
  out[free(out, "job")] = { ...(hours ? { hours: "0 h" } : { share: 0 }), ...job };
  return out;
}

/** The jobs with one renamed, in the same order; null if the name is empty or taken. */
export function renamed(cases, from, to) {
  if (!to || to === from) return null;
  if (to in cases) return null;
  return Object.fromEntries(Object.entries(cases).map(([name, job]) => [name === from ? to : name, job]));
}

/** `value` at `keys` of one job; an empty value takes the key, and empty tables, away. */
export function changed(cases, name, keys, value) {
  const out = copy(cases);
  const tables = [out[name]];
  for (const key of keys.slice(0, -1)) tables.push((tables.at(-1)[key] ??= {}));
  if (value === "" || value === undefined) delete tables.at(-1)[keys.at(-1)];
  else tables.at(-1)[keys.at(-1)] = value;
  for (let i = keys.length - 1; i > 0; i -= 1) {
    if (!Object.keys(tables[i]).length) delete tables[i - 1][keys[i - 1]];
  }
  return out;
}

/** What the shares add up to, or the hours, in words; `wrong` if the test would refuse it. */
export function total(cases) {
  const jobs = Object.values(cases);
  if (jobs.every((c) => "share" in c)) {
    const sum = jobs.reduce((s, c) => s + Number(c.share), 0);
    const ok = Math.abs(sum - 1) <= 1e-6;
    return { wrong: !ok, text: `The shares add up to ${+(sum * 100).toFixed(4)}%${ok ? "" : ", not 100%"}.` };
  }
  if (jobs.every((c) => "hours" in c)) {
    return { wrong: false, text: "Shares are taken from the hours. Running time wanted is their sum." };
  }
  return { wrong: true, text: "Give a share in every job, or hours in every job." };
}

function others(job, loads) {
  const known = new Set(DRIVE.map(([key]) => key));
  const names = new Set(loads.map(loadName));
  const out = [];
  for (const [key, value] of Object.entries(job.drive ?? {})) {
    if (!known.has(key)) out.push(`drive ${key} = ${said(value)}`);
  }
  for (const [name, change] of Object.entries(job.load ?? {})) {
    if (!names.has(name)) out.push(`an added load, ${name}`);
    else if (Object.keys(change).some((k) => !["force", "moment", "off"].includes(k))) out.push(`more of ${name}`);
  }
  for (const [key, value] of Object.entries(job.duty ?? {})) out.push(`${key.replace("_", " ")} = ${said(value)}`);
  return out;
}

const field = (label, keys, value, shared, more = "") =>
  `<label class="jb-row"><span class="clip">${esc(label)}</span><input class="input" autocomplete="off" data-keys="${esc(JSON.stringify(keys))}" ` +
  `value="${esc(said(value))}" placeholder="${esc(shared === undefined ? "" : said(shared))}" ${more}></label>`;

function jobHtml(name, job, base) {
  const loads = base.load ?? [];
  const byHours = "hours" in job;
  const drive = DRIVE.filter(([key]) => key in (base.drive ?? {}) || key in (job.drive ?? {}))
    .map(([key, word]) => field(word, ["drive", key], job.drive?.[key], base.drive?.[key]));
  const forces = loads.map((load, i) => {
    const id = loadName(load, i);
    const kind = "moment" in load ? "moment" : "force";
    const change = job.load?.[id] ?? {};
    return field(id, ["load", id, kind], change[kind], load[kind], change.off ? "disabled" : "") +
      `<label class="check jb-off"><input type="checkbox" data-keys="${esc(JSON.stringify(["load", id, "off"]))}" ${change.off ? "checked" : ""}>Not in this job</label>`;
  });
  const rest = others(job, loads);
  const share = byHours
    ? field("Hours", ["hours"], job.hours, undefined)
    : field("Share of the running time, %", ["share"], "share" in job ? +(Number(job.share) * 100).toFixed(4) : "", undefined, 'inputmode="decimal"');
  return `<fieldset class="jb-job" data-job="${esc(name)}">
    <div class="jb-head"><input class="input jb-name" autocomplete="off" aria-label="Name of the job" value="${esc(name)}">
      <button type="button" class="btn plain" data-copy-job>Copy</button>
      <button type="button" class="btn plain" data-remove-job>Remove</button></div>
    ${share}${!byHours && Number(job.share) === 0 ? '<p class="quiet small">No share of the time: counts for overload alone.</p>' : ""}
    ${drive.join("")}${forces.join("")}
    ${rest.length ? `<p class="quiet small">Also, from the file: ${esc(rest.join("; "))}.</p>` : ""}
  </fieldset>`;
}

export function paneHtml(loadcase) {
  const cases = loadcase.case ?? {};
  const names = Object.keys(cases);
  const sum = names.length ? total(cases) : null;
  return `<label class="jb-row"><span>Starts in an hour of running</span><input class="input" inputmode="decimal" autocomplete="off" data-starts value="${esc(said(loadcase.duty?.starts))}" placeholder="${loadcase.duty?.runs_for ? "one for each run" : "not counted"}"></label>
    <p class="quiet small">Each start and stop counts once against cracking.</p>
    ${names.length ? names.map((name) => jobHtml(name, cases[name], loadcase)).join("") :
      "<p>One job: what Set up says. Add jobs where the machine is used in more than one way. Each may change the speed, the motor and the loads, and takes a share of the running time.</p>"}
    ${sum ? `<p class="jb-sum${sum.wrong ? " jb-wrong" : ""}" role="status">${esc(sum.text)}</p>` : ""}
    <p><button type="button" class="btn" data-add-job ${names.length >= MOST ? "disabled" : ""}>Add job</button></p>
    ${names.length ? '<p class="quiet small">An empty field is as Set up has it.</p>' : ""}`;
}

const times = (x) => (x === null ? "\u2013" : x > 100 ? ">100\u00d7" : `${x.toFixed(x < 10 ? 2 : 1)}\u00d7`);

/** Failures against jobs, for the results. */
export function jobsHtml(report) {
  const table = report.jobs;
  if (!table?.rows?.length) return "";
  const heads = table.jobs.map((j) => `<th scope="col">${esc(j.name)}<span>${+(j.share * 100).toFixed(1)}%</span></th>`).join("");
  const rows = table.rows.map((row) =>
    `<tr><th scope="row">${esc(row.name)}<span>${esc(row.rule)}</span></th>` +
    row.reserves.map((r, i) => {
      const rules = table.jobs[i].name === row.job;
      return `<td class="${rules ? "jb-rules" : ""}${r !== null && r < 1 ? " jb-fail" : ""}"${rules ? ' title="This job does the most harm"' : ""}>${times(r)}</td>`;
    }).join("") + `<td class="jb-all${row.reserve < 1 ? " jb-fail" : ""}">${times(row.reserve)}</td></tr>`).join("");
  return `<section class="part jobs-table" data-key="jobs-table" aria-label="Failures against jobs"><h3>Failures against jobs</h3>
    <p class="quiet small note">Reserve if a job had the whole running time, and over all of them. The boxed job does the most harm over its share.</p>
    <div class="jb-scroll"><table><thead><tr><th></th>${heads}<th scope="col">All</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}

/** The pane in Set up. */
export function mount(root, app) {
  root.innerHTML = `<div class="pane-head"><h2 class="grow">Jobs</h2></div><div class="scroll jb-body"></div>`;
  const body = root.querySelector(".jb-body");
  const draw = () => {
    if (!app.state.design) {
      body.innerHTML = "";
      return;
    }
    const held = document.activeElement;
    const key = body.contains(held) ? [held.closest("[data-job]")?.dataset.job, held.dataset.keys, held.className] : null;
    const at = body.scrollTop;
    body.innerHTML = paneHtml(app.state.loadcase);
    body.scrollTop = at;
    if (key?.[1]) {
      [...body.querySelectorAll("[data-keys]")].find((el) => el.dataset.keys === key[1] && el.closest("[data-job]")?.dataset.job === key[0])?.focus();
    }
  };
  const cases = () => app.state.loadcase.case ?? {};
  const put = (next) => app.setLoadcase("case", Object.keys(next).length ? next : undefined);
  body.addEventListener("click", (event) => {
    const name = event.target.closest("[data-job]")?.dataset.job;
    if (event.target.closest("[data-add-job]")) put(added(cases()));
    else if (event.target.closest("[data-copy-job]")) put(added(cases(), name));
    else if (event.target.closest("[data-remove-job]")) {
      const next = copy(cases());
      delete next[name];
      put(next);
    }
  });
  body.addEventListener("change", (event) => {
    const el = event.target;
    const name = el.closest("[data-job]")?.dataset.job;
    const value = el.value.trim();
    if (el.hasAttribute("data-starts")) {
      const n = Number(value);
      app.setLoadcase("duty.starts", value === "" ? undefined : Number.isFinite(n) ? n : value);
    } else if (el.classList.contains("jb-name")) {
      const next = renamed(cases(), name, value);
      if (next) put(next);
      else el.value = name;
    } else if (el.dataset.keys) {
      const keys = JSON.parse(el.dataset.keys);
      let given = el.type === "checkbox" ? el.checked || "" : value;
      if (keys[0] === "share" && value !== "") {
        const n = Number(value.replace("%", ""));
        if (!Number.isFinite(n)) return draw();
        given = n / 100;
      }
      put(changed(cases(), name, keys, given));
    }
  });
  app.on("loadcase", draw);
  app.on("design", draw);
  draw();
}
