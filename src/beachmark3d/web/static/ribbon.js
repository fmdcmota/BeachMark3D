// The two rows at the top: File, View, the tabs and the search, and under them the command bar, with
// the test and its answer always at the right end, over the pane where the answer appears.

import { button, CARET } from "./buttons.js";
import { BAR, command, keyOf, MENUS, WORKSPACES } from "./commands.js";
import { icon, MARK } from "./icons.js";
import { large } from "./icons-large.js";
import { menuOf, openMenu } from "./menus.js";
import { timeLeft } from "./notices.js";
import { headline } from "./results.js";
import { stateClass } from "./theme.js";
import { cap, esc, nice, times } from "./text.js";
import { isJointQuestion } from "./words.js";

const $ = (selector, root = document) => root.querySelector(selector);

/** The answer in a few words, and its figure: what the last test said, wherever one is. */
export function reading({ state: { result, tests = [], stale } }) {
  const report = result?.report;
  if (!report) return null;
  const { title, state, tone } = headline(report);
  const top = report.ranking[0];
  const reserve = top && (top.reserve.unlimited?.median ? null : top.reserve.median);
  const n = tests.find((t) => t.result === result)?.n;
  // Where it does not move, or nobody can say, a reserve beside the words would mislead.
  const figure = state === "yes" && top ? (reserve === null ? "No limit" : times(reserve)) : "";
  return { figure, title, n, stale: Boolean(stale), tone: stale ? "quiet" : figure ? stateClass(reserve) : { bad: "fails", warn: "near" }[tone] ?? "" };
}

export function mountRibbon(app) {
  const top = $(".top");
  const bar = $(".ribbon");
  const page = $("#app");

  top.innerHTML = `
    <span class="mark">${MARK}</span>
    <button type="button" class="word-menu" data-menu="file" aria-haspopup="menu">File${CARET}</button>
    <button type="button" class="word-menu with-design" data-menu="view" aria-haspopup="menu">View${CARET}</button>
    <span class="quick with-design">${["save", "undo", "redo"].map((id) => button(app, id, "bare")).join("")}</span>
    <div class="spaces with-design" role="tablist" aria-label="Workspaces">${WORKSPACES.map(([id, name, tip]) =>
      `<button type="button" role="tab" data-space="${id}" data-tip="${tip}"><span data-word="${name}">${name}</span></button>`).join("")}</div>
    <span class="grow"></span>
    <button type="button" class="find with-design" data-do="search">${icon("search")}<span class="grow">Find a command</span><kbd>${keyOf("search")}</kbd></button>
    ${button(app, "theme", "bare")}
    <button type="button" class="cmd bare" data-menu="help" aria-haspopup="menu" aria-label="Help" data-tip="Help" data-keys="${keyOf("help")}">${icon("question")}</button>`;
  bar.innerHTML = `<div class="groups"></div>
    <div class="test" role="group" aria-label="Test">
      <span class="go"></span>
      <button type="button" class="reading" data-see></button>
      <span class="under"><button type="button" class="cmd small ready"></button>${button(app, "samples", "small")}</span>
      <span class="group-name">Test</span></div>`;

  // ---------------------------------------------------------------- the groups of a tab

  const groups = $(".groups", bar);
  const wide = matchMedia("(min-width: 1900px)"); // room for more large buttons
  wide.addEventListener("change", () => drawGroups());
  let drawn = "";
  function drawGroups() {
    const { workspace } = app.state;
    const html = BAR[workspace].map(([name, gives, ids]) => {
      const all = ids.split(" ").map((id) => (wide.matches ? id.replace("~", "+") : id.replace("~", "")));
      const there = all.filter((id) => app.has(id.replace("+", "")));
      if (!there.length) return "";
      const big = there.filter((id) => id[0] === "+").map((id) => id.slice(1));
      const small = there.filter((id) => id[0] !== "+");
      const columns = [];
      for (let i = 0; i < small.length; i += 3) columns.push(small.slice(i, i + 3));
      const face = big[0] ?? small[0];
      return `<div class="group-of" role="group" aria-label="${name}" data-gives="${gives}">
        ${big.map((id) => button(app, id, "large")).join("")}
        ${columns.map((ids) => `<span class="column">${ids.map((id) => button(app, id)).join("")}</span>`).join("")}
        <button type="button" class="cmd large folded-group" data-group="${there.join(" ").replaceAll("+", "")}" aria-haspopup="menu" aria-label="${name}">
          ${large(command(face).icon)}<span class="words">${name.replace(/ (?=[^ ]*$)/, name.length > 9 ? " <br>" : " ")}${CARET}</span></button>
        <span class="group-name">${name}</span></div>`;
    }).join("");
    if (html === drawn) return;
    drawn = html;
    groups.innerHTML = html;
    fit();
  }

  /** What gives way when the groups do not fit: the words of small buttons, then whole groups. */
  function fit() {
    const all = [...groups.children];
    for (const group of all) group.classList.remove("icons", "folded");
    const over = () => groups.scrollWidth > groups.clientWidth + 1;
    for (const how of ["icons", "folded"]) {
      for (let turn = 4; turn > 0 && over(); turn--) {
        for (const group of all) if (Number(group.dataset.gives) === turn && over()) group.classList.add(how);
      }
    }
  }
  new ResizeObserver(fit).observe(groups);
  document.fonts?.ready.then(fit);

  // ---------------------------------------------------------------- the test

  function drawTest() {
    const { busy, stale, result, design, view } = app.state;
    const testing = busy === "Testing";
    const go = testing ? "stop" : "run";
    const open = design ? app.open() : [];
    const barred = open.some((path) => !isJointQuestion(path)); // a test runs without the others
    const box = $(".go", bar);
    if (box.dataset.shows !== go) {
      box.dataset.shows = go;
      box.innerHTML = button(app, go, "large");
    }
    if (testing) $(".words", box).textContent = app.stopping() ? "Stopping" : "Stop";
    // Pale until it can run: pressed early, it goes to the first missing answer.
    box.firstChild.classList.toggle("wait", !testing && barred);

    const share = app.progress?.share ?? null;
    const told = reading(app);
    const see = $(".reading", bar);
    see.style.setProperty("--share", testing && share !== null ? share : 0);
    see.classList.toggle("working", Boolean(busy));
    see.classList.toggle("told", testing && share !== null);
    const percent = share === null ? "" : `${Math.round(100 * share)}%`;
    see.innerHTML = testing ? `<b class="quiet">${percent}</b><span>Testing${told ? ". The answer before stays until this one is there" : ""}</span>`
      : told ? `${told.figure ? `<b class="${told.tone}">${told.figure}</b>` : ""}<span class="${
        told.stale ? "quiet" : told.figure ? "" : told.tone}">${esc(told.title)}</span>`
        : `<span class="quiet">${design ? "Not tested yet" : ""}</span>`;
    see.setAttribute("aria-label", told ? `Answer of test ${told.n}: ${told.figure} ${told.title}${told.stale ? ", out of date" : ""}` : "Not tested yet");
    see.dataset.tip = told ? `Answer of test ${told.n}${told.stale ? ", before the last change" : ""}. Click for the results` : "The answer of the last test stays here, on every tab";

    const ready = $(".ready", bar);
    const [mark, words, tip] = barred || (open.length && !testing)
      ? ["warning", barred ? `${open.length} answer${open.length > 1 ? "s" : ""} needed` : `${open.length} joint${open.length > 1 ? "s" : ""} undecided`,
        barred ? "Go to the first" : `${app.tip("run")}. Click to go there`]
      : testing ? ["clock", timeLeft(app.progress ?? {}) || "Under way", "The test runs on while you look around"]
      : stale && result ? ["loop", "Changed since", `Something was changed since test ${told?.n}. Its answer is grey until the test is run again`]
      : result ? ["check", `Test ${told?.n}, up to date`, "Nothing was changed since this test"]
      : ["check", "Ready to test", "Every answer that is needed has been given. What nobody gave is assumed, and listed"];
    ready.innerHTML = `${icon(mark)}<span class="words">${words}</span>`;
    ready.classList.toggle("near", mark === "warning");
    ready.dataset.tip = tip;
    $("[data-do=samples] .words", bar).textContent = `${view.samples.toLocaleString("en-GB")} samples`;
  }

  // ---------------------------------------------------------------- the row of tabs

  function drawTop() {
    const { design, workspace, main } = app.state;
    page.classList.toggle("empty", !design);
    for (const el of page.querySelectorAll(".with-design")) el.hidden = !design;
    bar.hidden = !design;
    const needed = design ? app.open().length : 0;
    for (const tab of top.querySelectorAll("[data-space]")) {
      const { space } = tab.dataset;
      const open = space === workspace;
      tab.setAttribute("aria-selected", String(open));
      tab.tabIndex = open ? 0 : -1;
      // A tab with nothing on it yet is not shown.
      tab.hidden = !BAR[space].some(([, , ids]) => ids.split(" ").some((id) => id[0] === "+" && app.has(id.slice(1)) && onlyIn(space, id)));
      if (space === "setup") tab.dataset.count = needed || "";
    }
    const differs = design && app.fileDiffers();
    $("[data-do=save]", top)?.classList.toggle("unsaved", Boolean(differs));
    const share = app.progress?.share ?? null;
    const project = app.project?.name;
    const unsaved = project ? app.project.dirty() : differs;
    document.title = design ? `${share === null ? "" : `${Math.round(100 * share)}% `}${project ?? design.name}${unsaved ? "*" : ""} - BeachMark3D` : "BeachMark3D";
    page.dataset.main = main ?? "";
  }
  // Study has "Compare" from Results; that alone does not make a tab.
  const onlyIn = (space, id) => space !== "study" || !BAR.results.some(([, , ids]) => ids.split(" ").includes(id));

  const draw = () => {
    drawTop();
    if (!app.state.design) return;
    drawGroups();
    drawTest();
  };
  app.on("commands", draw);
  app.on("progress", draw);
  app.on("workspace", draw);

  // ---------------------------------------------------------------- pressing

  top.addEventListener("click", (e) => {
    const menu = e.target.closest("[data-menu]");
    if (menu) return openMenu(menu, menuOf(app, MENUS[menu.dataset.menu]));
    const tab = e.target.closest("[data-space]");
    if (tab) app.go(tab.dataset.space);
  });
  top.addEventListener("dblclick", (e) => e.target.closest("[data-space]") && app.layout.slim());
  $(".spaces", top).addEventListener("keydown", (e) => {
    const tabs = [...top.querySelectorAll("[data-space]:not([hidden])")];
    const at = tabs.indexOf(document.activeElement);
    const to = { ArrowLeft: tabs.at(at - 1), ArrowRight: tabs[(at + 1) % tabs.length], Home: tabs[0], End: tabs.at(-1) }[e.key];
    if (!to || at < 0) return;
    e.preventDefault();
    app.go(to.dataset.space);
    to.focus();
  });
  bar.addEventListener("click", (e) => {
    const group = e.target.closest("[data-group]");
    if (group) openMenu(group, menuOf(app, group.dataset.group));
    if (e.target.closest(".ready")) {
      if (app.open().length) app.do("nextopen");
      else if (app.state.result) app.layout.open("results");
    }
    if (e.target.closest("[data-see]") && app.state.result) app.layout.open("results");
  });
  top.addEventListener("contextmenu", (e) => {
    const undo = e.target.closest("[data-do=undo]");
    if (!undo) return;
    e.preventDefault();
    if (app.can("undo")) openMenu(undo, app.undoNames().map((text, i) => ({ text, run: () => app.undo(i + 1) })));
  });
  draw();
}

/** What is chosen, in words. */
export const chosenName = (ref) => (ref ? cap(nice(ref.name)) : "");
