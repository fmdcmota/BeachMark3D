// Every number the test used: what it could be, where it is from, what the answer becomes at
// each end of its range, and why the person thinks it is right. The reason is kept in the
// setup, under [why], and no check reads it.

import { copyText } from "./clipboard.js";
import { fieldPath } from "./results.js";
import { joinPath } from "./setup.js";
import { cap, esc, quantity, times } from "./text.js";

const FROM = { user: "yours", design: "the drawing", geometry: "the drawing", table: "a table", default: "assumed" };

/** The inputs that have a value, those that move the ranking first. */
export const rows = (report) => report.inputs.filter((i) => i.value !== null);

const reserve = (end) => (end.reserve === null ? "no limit" : times(end.reserve));
const fails = (end) => end.reserve !== null && end.reserve < 1;

/** Whether the answer is on the other side of 1, or led by another failure, at an end. */
export function changes(found, now) {
  if (!found?.used) return false;
  return [found.low, found.high].some((end) => fails(end) !== fails(now) || end.mode !== now.mode);
}

const reasons = (n) => `${n} ${n === 1 ? "has" : "have"} a reason`;

export function count(list, why, marked) {
  const n = (origins) => list.filter((i) => origins.includes(i.origin)).length;
  const said = `${list.length} numbers: ${n(["user"])} yours, ${n(["design", "geometry"])} from the drawing, ` +
    `${n(["table"])} from tables, ${n(["default"])} assumed. ` +
    `${reasons(list.filter((i) => why[i.key]).length)}.`;
  return marked.length ? `${said} These can change the answer: ${marked.join(", ")}.` : said;
}

const range = (i) => (i.low === null && i.high === null
  ? "" : `${quantity(i.low ?? i.value, "").trim()} to ${quantity(i.high ?? i.value, i.unit)}`);

export function passes(input, filter, why, marked) {
  if (filter === "bare") return !why[input.key];
  if (filter === "assumed") return input.assumed;
  if (filter === "changes") return marked.has(input.key);
  return true;
}

/** What the two tests found, as the cell says it. */
export function ends(input, found, now) {
  if (input.low === null && input.high === null) return "no range";
  if (!found) return "\u2026";
  if (found.error) return "could not be tested";
  if (!found.used) return "not looked up";
  const other = [found.low, found.high].find((end) => end.mode !== now.mode && end.name);
  const [low, high] = [reserve(found.low), reserve(found.high)];
  return `${low} at the low end, ${high} at the high end${other ? `. ${cap(other.name)} then leads` : ""}`;
}

/** As lines of cells, with a tab between, for a spreadsheet or a lab book. */
export function table(report, why, found, now, name) {
  const head = ["Number", "Value", "Could be", "From", "Lowest reserve", "Why this value"];
  const body = rows(report).map((i) => [name(i), quantity(i.value, i.unit), range(i), FROM[i.origin] ?? i.origin,
    ends(i, found.get(i.key), now), why[i.key] ?? ""]);
  return [head, ...body].map((cells) => cells.map((c) => String(c).replace(/[\t\n]/g, " ")).join("\t")).join("\n");
}

export function mount(app) {
  let box = null;
  let found = new Map(); // key -> the two ends
  let now = null;
  let of = null; // the result they belong to
  let turn = 0;

  const report = () => app.state.result.report;
  const why = () => app.state.loadcase?.why ?? {};
  const name = (input) => report().names?.[input.key] ?? input.key;
  const marked = () => new Set(now
    ? rows(report()).filter((i) => changes(found.get(i.key), now)).map((i) => i.key) : []);

  const summary = () => {
    const keys = marked();
    box.querySelector(".nu-count").textContent =
      count(rows(report()), why(), rows(report()).filter((i) => keys.has(i.key)).map(name));
  };

  const cell = (input) => esc(ends(input, found.get(input.key), now ?? { mode: "" }));

  const draw = () => {
    const filter = box.querySelector("select").value;
    const keys = marked();
    const list = rows(report()).filter((i) => passes(i, filter, why(), keys));
    box.querySelector("tbody").innerHTML = list.map((i) => {
      const at = fieldPath(i.key, app.state.loadcase, app.state.design);
      const title = at ? `<button type="button" class="link" data-field="${esc(at)}">${esc(name(i))}</button>` : esc(name(i));
      return `<tr data-row="${esc(i.key)}"><th scope="row">${title}<span class="nu-mark"${keys.has(i.key) ? "" : " hidden"}>Expect a question</span></th>` +
        `<td class="num">${esc(quantity(i.value, i.unit))}</td><td>${esc(range(i))}</td>` +
        `<td title="${esc(i.from)}">${esc(FROM[i.origin] ?? i.origin)}</td><td class="nu-ends">${cell(i)}</td>` +
        `<td><input class="input" maxlength="200" data-why="${esc(i.key)}" value="${esc(why()[i.key] ?? "")}" ` +
        `aria-label="Why this value: ${esc(name(i))}"></td></tr>`;
    }).join("");
    summary();
  };

  // One number at a time, so that the rows fill as they come and the rest can be stopped.
  const work = async () => {
    const mine = ++turn;
    const button = box.querySelector("[data-work]");
    button.textContent = "Stop";
    const list = rows(report()).filter((i) => (i.low !== null || i.high !== null) && !found.has(i.key));
    for (const [n, input] of list.entries()) {
      box.querySelector(".nu-said").textContent = `Testing the ends: ${n + 1} of ${list.length}`;
      let answer;
      try {
        answer = await app.numberEnds(input.key);
      } catch (error) {
        answer = { error: error.message };
      }
      if (mine !== turn || !box.open) return;
      found.set(input.key, answer);
      const row = box.querySelector(`[data-row="${CSS.escape(input.key)}"]`);
      if (row) {
        row.querySelector(".nu-ends").innerHTML = cell(input);
        row.querySelector(".nu-mark").hidden = !changes(answer, now);
      }
      summary();
    }
    box.querySelector(".nu-said").textContent = "";
    button.hidden = true;
  };

  const stop = () => {
    turn += 1;
    const button = box.querySelector("[data-work]");
    button.textContent = "Test the ends";
    box.querySelector(".nu-said").textContent = "";
  };

  const build = () => {
    box = document.createElement("dialog");
    box.className = "numbers-dialog";
    box.setAttribute("aria-label", "Numbers and reasons");
    box.innerHTML = `<div class="pane-head"><h2 class="grow">Numbers and reasons</h2>
        <select class="select" aria-label="Show"><option value="">All numbers</option>
          <option value="bare">No reason yet</option><option value="assumed">Assumed</option>
          <option value="changes">Can change the answer</option></select></div>
      <p class="nu-count" role="status"></p>
      <div class="scroll"><table><thead><tr><th>Number</th><th>Value</th><th>Could be</th><th>From</th>
        <th>Lowest reserve of the machine</th><th>Why this value</th></tr></thead><tbody></tbody></table></div>
      <p class="nu-note">Each end is tested with every other number typical, so two that act together are missed:
        the map in Study shows those. A reason written here is printed in the report. It is not a check.</p>
      <form method="dialog"><span class="nu-said grow" role="status"></span>
        <button type="button" class="btn plain" data-work>Stop</button>
        <button type="button" class="btn plain" data-copy>Copy as table</button>
        <button class="btn primary">Done</button></form>`;
    document.body.append(box);
    box.querySelector("select").addEventListener("change", draw);
    box.addEventListener("close", stop);
    box.addEventListener("change", (event) => {
      const key = event.target.dataset?.why;
      if (!key) return;
      app.setLoadcase(joinPath(["why", key]), event.target.value.trim() || undefined);
      summary();
    });
    box.addEventListener("click", (event) => {
      if (event.target.closest("[data-copy]")) copyText(app, table(report(), why(), found, now ?? { mode: "" }, name));
      if (event.target.closest("[data-work]")) {
        if (event.target.textContent === "Stop") stop();
        else work();
      }
      const field = event.target.closest("[data-field]")?.dataset.field;
      if (field) {
        box.close();
        app.toAnswer(field);
      }
    });
  };

  app.provide("numbers", async () => {
    if (!app.state.result) return app.say("Run a test first");
    if (app.state.stale) return app.say("Run the test again first: the setup has changed since");
    if (!box) build();
    if (of !== app.state.result) [of, found, now] = [app.state.result, new Map(), null];
    box.querySelector("[data-work]").hidden = false;
    draw();
    box.showModal();
    // What the answer is now, by the same single test that each end gets.
    try {
      now ??= (await app.numberEnds("")).low;
    } catch (error) {
      box.querySelector(".nu-said").textContent = error.message;
      return;
    }
    draw();
    work();
  });
}
