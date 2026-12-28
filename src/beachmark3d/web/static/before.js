// The pane "Before the test": whether the test can run, where its values come from, what is assumed
// that could change the answer, and what will be left out. It stands where the results will.

import { morph } from "./dom.js";
import { icon } from "./icons.js";
import { andMore, inputs, leftOut, tally, worth } from "./inputs.js";
import { testWords, withoutMissing } from "./notices.js";
import * as recent from "./recent.js";
import { countOn, splitPath } from "./setup.js";
import { cap, esc, nice } from "./text.js";
import { fieldName, isJointQuestion, problemList } from "./words.js";

const FEW = 6; // rows before "and 5 more"
const KINDS = { typed: ["typed", ""], design: ["design", "="], assumed: ["assumed", "\u2248"], missing: ["missing", "!"] };
const TITLES = { typed: "Typed", design: "From the design", assumed: "Assumed", missing: "Missing" };
const values = (n) => `${n} value${n === 1 ? "" : "s"}`;
const are = (n) => (n === 1 ? "is" : "are");

/** The first line, and what is said under it: [words, words, how it stands]. */
export function headline(app, needed, wrong, count) {
  const { state } = app;
  const { design, busy, error, errorIn } = state;
  const joints = needed.filter(isJointQuestion).length;
  const barred = needed.length - joints; // a test runs without an answer about a joint
  if (busy === "Testing") return ["Testing", testWords(app.progress ?? state.progress, state.view.samples).replace(/^Testing, /, ""), "busy"];
  if (busy) return [typeof busy === "string" ? busy : busy.text ?? "Working", "The values below may change.", "busy"];
  if (error && errorIn === "test" && !barred && !wrong.length) return ["The test did not run", error, "fails"];
  if (barred && joints) {
    return [`${needed.length} answers are missing`,
      `The test needs ${barred} of them before it can run. It leaves out ${joints === 1 ? "the joint" : `the ${joints} joints`} that nobody has settled.`, ""];
  }
  if (barred) return [`${values(barred)} ${are(barred)} missing`, `The test needs ${barred === 1 ? "it" : "them"} before it can run.`, ""];
  if (wrong.length) return [`${values(wrong.length)} to correct`, `The test cannot run until ${wrong.length === 1 ? "it is" : "they are"} put right.`, ""];
  if (error && errorIn !== "test") return ["The design cannot be read as it is", error, "fails"];
  if (joints) {
    return [joints === 1 ? "1 answer is missing" : `${joints} answers are missing`,
      joints === 1 ? "Say whether it is a joint. Until then a test leaves it out." : "Say of each whether it is a joint. Until then a test leaves them out.", ""];
  }
  const gone = design.missing?.length;
  return [gone ? "Part of it can be tested" : "Ready to be tested",
    `${gone ? `${gone} file${gone > 1 ? "s are" : " is"} missing.` : "Nothing is missing."} ${count.assumed ? `${values(count.assumed)} ${are(count.assumed)} assumed.` : ""}`, ""];
}

export function mount(root, app) {
  const { state } = app;
  const open = new Set(); // the lists that are shown to their end
  let list = null; // the kind of value that is listed: typed, design, assumed or missing
  let pending = null;
  const later = () => (pending ??= setTimeout(render));

  /** What a person called it, or its name in the design. */
  const called = (kind, key) => {
    const own = app.named?.({ kind, name: key });
    return own && own !== cap(nice(key)) ? own : nice(key);
  };
  const name = (path) => fieldName(path, state.design, state.schema, state.loadcase);

  /** One line: a mark, what it is about, what is said of it, and a button that goes there. */
  const row = (mark, cls, path, title, words, act) => `<li class="bf-row" data-key="${esc(`${path} ${title}`)}">
    <span class="from ${cls && `of-${cls}`}" aria-hidden="true">${mark}</span>
    <div><b>${esc(title)}</b>${words ? `<p class="num">${esc(words)}</p>` : ""}</div>
    ${path && act ? `<button type="button" class="btn" data-ask="${esc(path)}" aria-label="${esc(`${act}: ${title}`)}">${act}</button>` : ""}</li>`;

  function section(key, title, rows, { count = "", most = FEW } = {}) {
    if (!rows.length) return "";
    // One more line than fits is shown rather than counted.
    const cut = !open.has(key) && rows.length > most + 1;
    return `<section data-key="${key}"><h3>${esc(title)}<span class="num">${count}</span></h3>
      <ul>${(cut ? rows.slice(0, most) : rows).join("")}</ul>${rows.length > most + 1
  ? `<button type="button" class="link small bf-more" data-more="${key}" aria-expanded="${!cut}">${cut ? `${rows.length - most} more` : "Show fewer"}</button>` : ""}</section>`;
  }

  /** What was refused, or was not used at all. */
  function troubles(wrong) {
    const at = wrong.filter((p) => p.path).map((p) => row("!", "wrong", p.path, p.label || name(p.path), p.text, "Go to it"));
    const loose = wrong.filter((p) => !p.path && p.text !== state.error).map((p) => row("!", "wrong", null, p.text, ""));
    return section("wrong", at.length ? "To correct" : "Not used", [...at, ...loose], { most: 12 });
  }

  function files() {
    const missing = state.design.missing ?? [];
    if (!missing.length) return "";
    const gone = (key) => [...new Set(missing.flatMap((m) => m[key] ?? []))].map(nice);
    const [parts, joints] = [gone("parts"), gone("joints")];
    return `<section data-key="files"><h3>Missing files<span class="num">${missing.length}</span></h3><ul>
      ${missing.map((m) => row("!", "missing", null, m.file, "")).join("")}</ul>
      <p class="bf-said quiet">${esc(cap(andMore(parts, 5)))} ${are(parts.length)} not drawn and cannot be tested${joints.length ? `, nor can ${esc(andMore(joints, 5))}` : ""}.</p>
      <div class="bf-act"><button type="button" class="btn" data-do="addfile">${missing.length > 1 ? "Add the files" : "Add the file"}</button></div></section>`;
  }

  /** Every value of one kind, in the order of the setup, under what it belongs to. */
  function listed(all) {
    const groups = new Map();
    for (const one of all.filter((v) => v.from === list)) {
      const [table, key] = splitPath(one.path);
      const whole = name(one.path);
      const cut = whole.lastIndexOf(", ");
      const owner = cut > 0 ? whole.slice(0, cut) : { proposal: "Joints to settle", drive: "Drive", duty: "Running time and room", gravity: "Running time and room", output: "What should move" }[table] ?? "Setup";
      const id = ["joint", "gear", "part", "load"].includes(table) ? `${table} ${key}` : owner;
      if (!groups.has(id)) groups.set(id, { owner: table === "gear" ? cap(nice(key)) : owner, rows: [] });
      groups.get(id).rows.push(`<li><button type="button" class="bf-value" data-ask="${esc(one.path)}" ${one.words ? `data-tip="${esc(one.words)}"` : ""}>
        <span class="clip">${esc(cap(cut > 0 ? whole.slice(cut + 2) : whole))}</span><span class="clip num">${esc(cap(one.value ?? "") || "Not given")}</span></button></li>`);
    }
    return `<section class="bf-list" data-key="list"><h3>${TITLES[list]}<button type="button" class="btn square" data-close aria-label="Close the list" data-tip="Close the list" data-keys="Escape">${icon("close")}</button></h3>
      ${[...groups.values()].map(({ owner, rows }) => `<h4>${esc(owner)}</h4><ul>${rows.join("")}</ul>`).join("")}</section>`;
  }

  function render() {
    clearTimeout(pending);
    pending = null;
    const { design, schema, result } = state;
    if (!design || !schema || result) {
      if (root.childElementCount) root.replaceChildren();
      countOn(root, 0);
      list = null;
      return;
    }
    const all = inputs(state);
    const count = tally(all);
    if (list && !count[list]) list = null;
    const needed = withoutMissing(app.open(), design);
    const wrong = problemList(app).filter((p) => !needed.includes(p.path));
    countOn(root, needed.length);
    const [title, words, how] = headline(app, needed, wrong, count);
    const share = app.progress?.share ?? state.progress?.share;
    // Stop stands in the bar, right over this.
    const act = how === "fails" && state.errorIn === "test" ? '<button type="button" class="btn" data-do="run">Run again</button>' : "";
    const four = Object.entries(KINDS).map(([kind, [word, mark]]) => `<button type="button" data-kind="${kind}" data-key="${kind}"
      aria-pressed="${list === kind}" ${count[kind] ? "" : "disabled"} class="${kind === "missing" && count.missing ? "near" : ""}">
      <b>${count[kind]}</b><span>${mark && (kind !== "missing" || count[kind]) ? `<i class="of-${kind}" aria-hidden="true">${mark}</i> ` : ""}${word}</span></button>`).join("");
    const asked = (path) => nice((state.asks ?? []).find((a) => a.path === path)?.question ?? "");
    const { kept } = state;
    const left = leftOut(state, called);
    const body = list ? listed(all) : `${files()}
      ${section("missing", "Missing", needed.map((p) => row("!", "missing", p, name(p), asked(p), isJointQuestion(p) ? "Open" : "Add")), { count: needed.length, most: 8 })}
      ${troubles(wrong)}
      ${section("worth", "Assumed, and worth knowing", worth(state, called).map((w) => row("\u2248", "assumed", w.path, w.title, w.said, "Set")), { most: app.layout?.tall ? 14 : FEW })}
      ${section("left", "Will not be assessed", left.map((w) => row("?", "", w.path, w.title, w.said, "Add")), { count: left.length, most: 12 })}`;
    morph(root, `<div class="pane-head" data-key="head"><h2 class="grow">Before the test</h2></div>
      <div class="scroll" data-key="scroll">
        ${kept ? `<div class="bf-kept" data-key="kept">${esc(kept.restored ? `Opened as you left it, ${recent.when(kept.at)}.` : `You changed this setup ${recent.when(kept.at)}.`)}
          <button type="button" class="link" data-do="kept">${kept.restored ? "Start from the files again" : "Continue from there"}</button></div>` : ""}
        <div class="bf-top" data-key="top"><div role="status"><p class="bf-say ${how === "fails" ? "fails" : ""}">${esc(title)}</p><p class="quiet">${esc(words)}</p></div>${act}
          ${state.busy === "Testing" ? `<div class="bf-bar" data-key="bar"><i style="width:${Math.round(100 * (share ?? 0))}%"></i></div>` : ""}</div>
        <div class="bf-tally num" data-key="tally" role="group" aria-label="Where the values come from">${four}</div>
        ${body}</div>`);
  }

  root.addEventListener("click", (event) => {
    const el = event.target.closest("[data-ask], [data-kind], [data-more], [data-close]");
    if (!el) return;
    const { ask, kind, more } = el.dataset;
    if (ask !== undefined) return app.toAnswer(ask);
    if (more !== undefined) open[open.has(more) ? "delete" : "add"](more);
    else list = kind === undefined || list === kind ? null : kind;
    render();
    if (kind === undefined && more === undefined) root.querySelector(".bf-tally button:not(:disabled)")?.focus();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && list) {
      const was = list;
      list = null;
      render();
      root.querySelector(`[data-kind="${was}"]`)?.focus();
      event.stopPropagation();
    }
    const by = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    const rows = [...root.querySelectorAll(".bf-value, .bf-row button")];
    const at = rows.indexOf(document.activeElement);
    if (!by || at < 0) return;
    rows[at + by]?.focus();
    event.preventDefault();
  });
  app.on("design", (change) => {
    if (change?.fresh) {
      list = null;
      open.clear();
    }
    render();
  });
  // The frame looks at once whether this pane has anything in it.
  app.on("result", render);
  for (const event of ["loadcase", "busy", "error", "progress", "kept", "view", "solids", "names", "layout"]) app.on(event, later);
  render();
}
