// The working behind a result: what goes in, each formula with its numbers, and the answer.
// The program writes it (working.py); this page only sets it out.

import { copyText } from "./clipboard.js";
import { fieldPath } from "./results.js";
import { cap, esc, times } from "./text.js";

const DISCLAIMER = "Typical values only. An estimate for comparing designs, not a certification.";

/** Symbols as they are set: what follows an underscore goes below the line. */
export const sub = (text) => esc(text).replace(/(\p{L})_(\w+)/gu, "$1<sub>$2</sub>");

const plain = (text) => cap(String(text).replace(/(?<=\w)_(?=\w)/g, " "));

/** The working to open: the one asked for, or that of the first failure that has one. */
export function chosen(report, wanted) {
  const all = report?.working ?? {};
  if (wanted && all[wanted]) return wanted;
  const first = report?.ranking?.find((row) => all[row.mode]);
  return first?.mode ?? Object.keys(all)[0] ?? null;
}

const answer = (sheet) =>
  `Reserve ${times(sheet.reserve)}: ${sheet.reserve < 1
    ? "it fails within the wanted life."
    : "it lasts the wanted life, with that many times the load to spare."}`;

/** What the test with the spread of the inputs found, beside the typical sum. */
export function spread(row) {
  if (!row || row.reserve.unlimited.median) return "";
  const { low, high, median, unlimited } = row.reserve;
  return `With the inputs spread over their ranges: median reserve ${times(median)}, and 90 samples in 100 lie between ` +
    `${times(low)} and ${unlimited.high ? "no limit" : times(high)}.`;
}

/** `path(key)` is the setup field that holds an input, or null. */
export function html(sheet, path = () => null, row = null) {
  const inputs = sheet.inputs.map((input) => {
    const at = path(input.key);
    const name = at
      ? `<button type="button" class="link" data-field="${esc(at)}">${esc(input.words)}</button>`
      : esc(input.words);
    return `<tr><th scope="row">${sub(input.symbol)}</th><td>${name}</td>` +
      `<td class="num">${esc(input.value)}</td><td class="num">${esc(input.range)}</td>` +
      `<td>${esc(cap(input.from))}</td></tr>`;
  });
  const steps = sheet.steps.map((step) => {
    const symbol = sub(step.symbol);
    const sum = step.formula
      ? `<div>${symbol} = ${sub(step.symbols)}</div>` +
        `<div>${symbol} = ${esc(step.numbers)} = <b>${esc(step.result)}</b></div>`
      : `<div>${symbol} = <b>${esc(step.result)}</b></div>`;
    return `<li><p>${esc(plain(step.words))}</p>${sum}</li>`;
  });
  return (
    `<p class="wk-question">${esc(sheet.question)}</p>` +
    (inputs.length
      ? `<h3>What goes in</h3><table><thead><tr><th></th><th>What</th><th>Value</th><th>Could be</th>` +
        `<th>From</th></tr></thead><tbody>${inputs.join("")}</tbody></table>`
      : "") +
    `<h3>The steps</h3><ol>${steps.join("")}</ol>` +
    `<p class="wk-answer${sheet.reserve < 1 ? " wk-fails" : ""}">${esc(answer(sheet))}</p>` +
    (row ? `<p>${esc(spread(row))}</p>` : "") +
    (sheet.leaves_out.length
      ? `<h3>Leaves out or assumes</h3><ul>${sheet.leaves_out.map((t) => `<li>${esc(plain(t))}</li>`).join("")}</ul>`
      : "") +
    `<p class="quiet">${esc(DISCLAIMER)} <a href="${esc(sheet.source)}" target="_blank" rel="noreferrer">Formulas and sources</a></p>`
  );
}

/** The same as lines that can be pasted into a lab book. */
export function text(sheet) {
  const inputs = sheet.inputs.map((i) =>
    `${i.symbol} = ${i.value}   ${i.words}${i.range ? `, could be ${i.range}` : ""} (${i.from})`);
  const steps = sheet.steps.map((s) => (s.formula
    ? `${s.symbol} = ${s.symbols}\n${s.symbol} = ${s.numbers} = ${s.result}   ${plain(s.words)}`
    : `${s.symbol} = ${s.result}   ${plain(s.words)}`));
  return [sheet.name, sheet.question, "", ...inputs, "", ...steps, "", answer(sheet),
    ...sheet.leaves_out.map((t) => `Leaves out or assumes: ${plain(t)}`), DISCLAIMER, sheet.source, ""].join("\n");
}

export function mount(app) {
  let box = null;
  let shown = null;

  const report = () => app.state.result?.report;
  const draw = () => {
    const sheet = report().working[shown];
    const path = (key) => fieldPath(key, app.state.loadcase, app.state.design);
    box.querySelector(".wk-body").innerHTML =
      (app.state.stale ? `<p class="wk-stale">This is the test before the last change. Run the test again.</p>` : "") +
      html(sheet, path, report().ranking.find((r) => r.mode === shown));
    box.querySelector(".wk-body").scrollTop = 0;
  };

  const build = () => {
    box = document.createElement("dialog");
    box.className = "working-dialog";
    box.setAttribute("aria-label", "The working");
    box.innerHTML = `<div class="pane-head"><h2 class="grow">The working</h2>
        <select class="select" aria-label="Which result"></select></div>
      <div class="wk-body scroll" tabindex="0"></div>
      <form method="dialog"><button type="button" class="btn plain" data-copy>Copy as text</button>
        <button class="btn primary">Done</button></form>`;
    document.body.append(box);
    box.querySelector("select").addEventListener("change", (event) => {
      shown = event.target.value;
      draw();
    });
    box.addEventListener("click", (event) => {
      if (event.target.closest("[data-copy]")) copyText(app, text(report().working[shown]));
      const field = event.target.closest("[data-field]")?.dataset.field;
      if (field) {
        box.close();
        app.toAnswer(field);
      }
    });
  };

  const open = (wanted) => {
    const found = chosen(report(), wanted);
    if (!found) return app.say("This test has no working to show");
    if (!box) build();
    shown = found;
    box.querySelector("select").innerHTML = Object.values(report().working)
      .map((s) => `<option value="${esc(s.mode)}">${esc(s.name)}</option>`).join("");
    box.querySelector("select").value = shown;
    draw();
    if (!box.open) box.showModal();
  };

  app.provide("working", () => open(app.state.selected?.kind === "mode" ? app.state.selected.name : null));
  document.addEventListener("click", (event) => {
    const mode = event.target.closest("button[data-working]")?.dataset.working;
    if (mode) open(mode);
  });
}
