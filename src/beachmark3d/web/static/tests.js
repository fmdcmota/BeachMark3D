// The tests of this sitting: a list in the lower pane, or in a tall window a strip along its foot.
// Each stands there with what it said and the change that led to it, and can be gone back to,
// set beside another, and named.

import { logPosition, RESERVE_MAX, RESERVE_MIN } from "./charts.js";
import { clock, sameChecks, testName, unassessed } from "./compare.js";
import { morph } from "./dom.js";
import { HOLLOW, reserveText } from "./gauge.js";
import { icon } from "./icons.js";
import { openMenu } from "./menus.js";
import { headline, settle } from "./results.js";
import { duration, esc, nice, percent, prose } from "./text.js";
import { rampCss, risk, riskLevel } from "./theme.js";

const LONGEST = 40; // letters in a name

const reportOf = (test) => settle(test.result.report);

/**
 * What a test said, in one line: {answer, tone, reserve}. Where it does not work, the reserve is
 * that of the check that stops it, and there is none where nothing can be said.
 */
export function reading(report) {
  const h = headline(report);
  const tone = { bad: "fails", warn: "near" }[h.tone] ?? "";
  if (h.state === "unknown") return { answer: h.title, tone: "", reserve: null };
  const check = report.works.checks.find((c) => c.id === report.works.lead);
  const row = h.state === "yes" ? report.ranking[0] : check;
  const limited = row && row.kind !== "clash" && !/\.clash$/.test(row.id ?? row.mode ?? "");
  return {
    answer: h.state === "yes" && report.ranking.length && report.survive_share <= 0.5 ? nice(report.ranking[0].name) : h.title,
    tone,
    reserve: !limited ? null : row.reserve.unlimited?.median ? Infinity : row.reserve.median,
  };
}

/** The change that led to a test, in words: the first one, and how many more there were. */
export function changeWords(changed) {
  const [first, ...more] = changed ?? [];
  if (!first) return "";
  return `${prose(first)}${more.length ? ` and ${more.length} more` : ""}`;
}

/** Go back to test `n`: its setup, sizes and result. Undo returns. */
export function goBack(app, n) {
  const test = app.state.tests.find((t) => t.n === n);
  if (!test || !app.backTo(n)) return;
  const name = testName(test);
  app.say(app.state.stale ? `Back to ${name}. The files have changed since, so run it again` : `Back to ${name}. Undo returns`);
}

export function mount(root, app) {
  let picked = null; // n of the test that the buttons are about, where it is not the one shown
  let naming = null; // n of the test whose name is being typed
  let layoutNow = "";
  root.innerHTML = "";

  const { state } = app;
  const shown = () => state.tests.find((t) => t.result === state.result) ?? null;
  const strip = () => Boolean(root.closest(".foot"));

  /** Everything a row says, worked out once for both ways of drawing it. */
  function rows() {
    const now = shown();
    return state.tests.map((test, i) => {
      const report = reportOf(test);
      const last = state.tests[i - 1];
      const changed = last || test.n === 1 ? test.changed : ["Tests before it are no longer kept"];
      return {
        test, report, ...reading(report),
        n: test.n, name: test.name ?? "",
        change: test.n === 1 ? "First test" : changeWords(changed) || "Nothing was changed",
        all: (changed ?? []).map(prose),
        gaps: unassessed(report).length,
        other: Boolean(last) && !sameChecks(reportOf(last), report),
        fails: report.survive_share === null ? null : 1 - report.survive_share,
        life: report.life_wanted.value,
        on: test === now, against: test.n === state.against && test !== now, picked: test.n === picked,
      };
    });
  }

  /** What has been changed since the test shown, as words, or none. */
  function since() {
    const now = shown();
    if (!now || !state.stale) return [];
    return app.changesBetween(now, state).map(prose);
  }

  const figure = (r) => (r.reserve === null ? "" : reserveText(r.reserve));
  const HELP = "Double click or Enter goes back to it, right click for more";

  /** How a row is read out, and what it tells on hovering. */
  const spoken = (r) => [
    `Test ${r.n}${r.name ? `, ${r.name}` : ""}`, r.on ? "shown now" : "", r.answer, figure(r) && `reserve ${figure(r)}`,
    r.change, r.gaps ? `${r.gaps} not assessed` : "", r.against ? "compared with" : "",
  ].filter(Boolean).join(", ");
  const tip = (r) => [...(r.all.length > 1 ? r.all : [r.change]), r.other ? "Not the same checks as the test before it" : "", r.on ? "" : HELP]
    .filter(Boolean).join("\n");

  const pick = (r, inside, tab) =>
    `<button type="button" class="pick" data-key="pick" data-pick="${r.n}" tabindex="${tab ? 0 : -1}" aria-pressed="${r.picked}" ` +
    `aria-label="${esc(spoken(r))}" title="${esc(tip(r))}">${inside}</button>`;
  const field = (r) =>
    `<input class="input naming" data-key="naming" data-name="${r.n}" maxlength="${LONGEST}" value="${esc(r.name)}" ` +
    `placeholder="Test ${r.n}" aria-label="Name of test ${r.n}" spellcheck="false">`;
  const tool = (what, r, name, words) =>
    `<button type="button" class="btn square" data-${what}="${r.n}" data-key="${what}" aria-label="${esc(`${words}, ${testName(r.test)}`)}" ` +
    `data-tip="${words}"${state.busy && what === "back" ? ' aria-disabled="true"' : ""}>${icon(name, 14)}</button>`;
  const tools = (r) =>
    `<span class="on-row" data-key="tools">` +
    (r.on ? "" : tool("back", r, "history", "Go back to it") + tool("beside", r, "compare", "Compare with the one shown")) +
    `${tool("rename", r, "text", "Name it")}</span>`;
  const ordinal = (r) => `<b class="num">${r.n}</b>`;
  const was = (r) => (r.against ? `<span class="was-mark" title="Compared with">${HOLLOW}</span>` : "");

  const stopAt = (all) => all.find((r) => r.picked) ?? all.find((r) => r.on) ?? all.at(-1);

  function tableHtml(all) {
    const lives = new Set(all.map((r) => r.life));
    const stop = stopAt(all);
    const row = (r) =>
      `<tr class="tried${r.on ? " on" : ""}${r.picked ? " picked" : ""}" data-key="t${r.n}" data-test="${r.n}">` +
      `<th scope="row">${naming === r.n ? field(r) : pick(r, `${ordinal(r)}<span class="clip">${esc(r.name)}</span>${was(r)}`, r === stop)}</th>` +
      `<td class="clip">${esc(r.change)}</td><td class="clip ${r.tone === "fails" ? "" : r.tone}">${esc(r.answer)}</td>` +
      `<td class="figure ${r.tone && r.reserve !== null ? { bad: "fails", warn: "near" }[riskLevel(r.reserve)] ?? "" : ""}">${esc(figure(r))}</td>` +
      `<td class="figure">${r.fails === null ? "" : percent(r.fails)}${lives.size > 1 ? `<span class="quiet"> in ${esc(duration(r.life))}</span>` : ""}</td>` +
      `<td class="figure">${r.gaps || ""}${r.other ? '<span class="other" title="Not the same checks as the test before it">other checks</span>' : ""}</td>` +
      `<td class="figure act"><span class="quiet">${clock(r.test.at)}</span>${tools(r)}</td></tr>`;
    const changed = since();
    const now = changed.length || state.busy === "Testing"
      ? `<tr class="now" data-key="now"><th scope="row">Now</th><td class="clip" colspan="6">${
        state.busy === "Testing" ? "Testing" : `${esc(changeWords(changed))}<span class="quiet">, not tested</span>`}</td></tr>`
      : "";
    return (
      `<div class="scroll" data-key="list"><table class="tests-table num"><thead><tr><th scope="col">Test</th>` +
      `<th scope="col">What was changed</th><th scope="col">Answer</th><th scope="col" class="figure">Reserve</th>` +
      `<th scope="col" class="figure">Fail in ${lives.size > 1 ? "the time asked" : esc(duration([...lives][0]))}</th>` +
      `<th scope="col" class="figure">Not assessed</th><th scope="col" class="figure">Time</th></tr></thead>` +
      `<tbody>${all.map(row).join("")}${now}</tbody></table></div>`
    );
  }

  const EMPTY = "None yet. Each test stays here with the change that led to it. Ctrl+Enter runs one";

  function headHtml(all) {
    const about = all.find((r) => r.picked && !r.on);
    const words = (what, r, name, text) =>
      `<button type="button" class="btn plain" data-${what}="${r.n}" data-key="${what}"${
        state.busy && what === "back" ? ' aria-disabled="true"' : ""}>${icon(name, 14)}${text}</button>`;
    return (
      `<div class="pane-head" data-key="head"><h2 class="grow">Tests</h2>` +
      (about ? words("back", about, "history", `Go back to ${about.n}`) + words("beside", about, "compare", `Compare ${about.n} with ${shown()?.n ?? "the last"}`) : "") +
      `<button type="button" class="btn square tm-fold" data-key="fold" aria-label="Fold the lower pane" aria-expanded="true">${icon("chevron")}</button></div>`
    );
  }

  function stripHtml(all) {
    const stop = stopAt(all);
    const cell = (r) => {
      const at = r.reserve === null ? null : logPosition(r.reserve, RESERVE_MIN, RESERVE_MAX);
      const level = r.reserve === null ? "" : { bad: "fails", warn: "near" }[riskLevel(r.reserve)] ?? "";
      const first = `<span class="l1">${ordinal(r)}${r.reserve === null ? `<span class="clip quiet">${esc(r.answer)}</span>` : `<span class="reserve ${level}">${esc(figure(r))}</span>`}` +
        `${was(r)}${r.other ? '<span class="other">other checks</span>' : ""}<span class="grow"></span><span class="when quiet num">${clock(r.test.at)}</span></span>`;
      const second = `<span class="l2 clip${r.name ? " named" : ""}">${esc(r.name || r.change)}</span>`;
      const scale = `<span class="scale">${at === null ? "" : `<i style="left:${(100 * at).toFixed(1)}%;background:${rampCss(risk(Number.isFinite(r.reserve) ? r.reserve : null))}"></i>`}</span>`;
      return (
        `<div class="cell tried${r.on ? " on" : ""}${r.picked ? " picked" : ""}" role="listitem" data-key="t${r.n}" data-test="${r.n}">` +
        (naming === r.n ? `<div class="pick">${first}${field(r)}</div>` : pick(r, first + second + scale, r === stop) + tools(r)) + `</div>`
      );
    };
    const now = shown();
    const changed = since();
    const testing = state.busy === "Testing";
    const last = testing ? ["Testing", state.progress?.words ?? ""]
      : changed.length ? ["Now, not tested", changeWords(changed)]
        : ["Now", now ? `Nothing changed since ${lower(testName(now))}` : ""];
    return (
      `<div class="label" data-key="label"><h2 class="grow">Tests <span class="num quiet">${all.length || ""}</span></h2>` +
      (all.length > 1
        ? `<button type="button" class="btn square" data-do="against" data-key="against" aria-label="Compare with an earlier test">${icon("compare")}</button>` +
          `<button type="button" class="btn square" data-do="goback" data-key="goback" aria-label="Go back to an earlier test">${icon("history")}</button>`
        : "") +
      `</div><div class="cells" data-key="cells" role="list">` +
      (all.length
        ? all.map(cell).join("") + `<div class="cell now${changed.length ? " changed" : ""}" role="listitem" data-key="now"><span class="l1">${last[0]}</span>` +
          `<span class="l2 clip" title="${esc(changed.join("\n"))}">${esc(last[1])}</span></div>`
        : `<p class="none quiet" data-key="none">${EMPTY}</p>`) +
      `</div>`
    );
  }

  const lower = (text) => (/^Test \d/.test(text) ? text.replace("T", "t") : text);

  function draw() {
    root.dataset.count = state.tests.length || "";
    if (!state.design) {
      if (root.childElementCount) root.replaceChildren();
      return;
    }
    if (!state.tests.some((t) => t.n === picked)) picked = null;
    if (!state.tests.some((t) => t.n === naming)) naming = null;
    const all = rows();
    const along = strip();
    root.classList.toggle("along", along);
    const how = `${along} ${all.length}`;
    morph(root, along ? stripHtml(all) : headHtml(all) + (all.length ? tableHtml(all) : `<p class="none quiet" data-key="none">${EMPTY}</p>`));
    if (how === layoutNow) return;
    // A new test comes into sight.
    layoutNow = how;
    const list = root.querySelector(".cells, .scroll");
    if (list) Object.assign(list, along ? { scrollLeft: list.scrollWidth } : { scrollTop: list.scrollHeight });
  }

  function take(n) {
    picked = picked === n ? null : n;
    draw();
  }

  const beside = (n, other) => {
    const now = other ?? shown()?.n ?? state.tests.findLast((t) => t.n !== n)?.n;
    if (now === n || now === undefined) return;
    app.emit("compare", { was: Math.min(n, now), now: Math.max(n, now) });
  };

  function name(n) {
    naming = n;
    draw();
    const box = root.querySelector(".naming");
    box?.focus();
    box?.select();
  }
  /** Take what was typed as the name, or leave it as it was. */
  function named(keep) {
    if (naming === null) return;
    const n = naming;
    const typed = root.querySelector(".naming")?.value ?? "";
    const back = root.contains(document.activeElement);
    naming = null;
    if (keep) app.nameTest(n, typed);
    draw();
    if (back) root.querySelector(`[data-pick="${n}"]`)?.focus();
  }

  const back = (n) => {
    if (state.busy || shown()?.n === n) return;
    picked = null;
    goBack(app, n);
  };

  /** What can be done with a test, for a right click or the menu key. */
  function menu(n, at) {
    const test = state.tests.find((t) => t.n === n);
    const now = shown();
    const here = now === test;
    const rest = state.tests.filter((t) => t !== test && t !== now).reverse();
    openMenu(at, [
      { label: testName(test) },
      { text: "Go back to it", icon: "history", note: "Enter", disabled: here ? "It is the one shown" : state.busy ? "Wait for the test to finish" : false, run: () => back(n) },
      ...(now && !here ? [{ text: `Compare with ${lower(testName(now))}`, icon: "compare", run: () => beside(n) }] : []),
      ...rest.slice(0, 8).map((t) => ({ text: `Compare with ${lower(testName(t))}`, icon: now && !here ? undefined : "compare", run: () => beside(n, t.n) })),
      null,
      { text: "Name it", icon: "text", note: "F2", run: () => name(n) },
    ]);
  }

  const testOf = (target) => Number(target.closest?.("[data-test]")?.dataset.test) || null;

  root.addEventListener("click", (e) => {
    const on = (selector) => e.target.closest(selector);
    const { back: to, beside: with_, rename } = on("[data-back], [data-beside], [data-rename]")?.dataset ?? {};
    if (to) back(Number(to));
    else if (with_) beside(Number(with_));
    else if (rename) name(Number(rename));
    else if (testOf(e.target) && !on("input")) {
      const n = testOf(e.target);
      // A second one with Ctrl held: the two side by side.
      if ((e.ctrlKey || e.metaKey) && (picked ?? shown()?.n ?? n) !== n) beside(n, picked ?? shown().n);
      else if (e.detail < 2) take(n);
    }
  });
  root.addEventListener("dblclick", (e) => testOf(e.target) && !e.target.closest("input, .on-row") && back(testOf(e.target)));
  root.addEventListener("contextmenu", (e) => {
    const n = testOf(e.target);
    if (!n || e.target.matches("input")) return;
    e.preventDefault();
    const box = e.target.closest("[data-test]").getBoundingClientRect();
    menu(n, e.clientX || e.clientY ? { x: e.clientX, y: e.clientY } : { x: box.left + 24, y: box.top + 24 });
  });
  root.addEventListener("focusout", (e) => e.target.matches(".naming") && e.target.isConnected && named(true));
  root.addEventListener("keydown", (e) => {
    if (e.target.matches(".naming")) {
      if (e.key === "Enter" || e.key === "Escape") {
        e.preventDefault();
        named(e.key === "Enter");
      }
      e.stopPropagation();
      return;
    }
    if (!e.target.matches(".pick") || e.ctrlKey || e.metaKey || e.altKey) return;
    const n = Number(e.target.dataset.pick);
    const all = [...root.querySelectorAll(".pick")];
    const here = all.indexOf(e.target);
    const [less, more] = strip() ? ["ArrowLeft", "ArrowRight"] : ["ArrowUp", "ArrowDown"];
    const to = { [less]: all[here - 1], [more]: all[here + 1], Home: all[0], End: all.at(-1) }[e.key];
    if (e.key === "Enter") back(n);
    else if (e.key === "F2") name(n);
    else if (e.key === "Escape" && picked !== null) take(picked);
    else if (to) {
      for (const pick of all) pick.tabIndex = pick === to ? 0 : -1;
      to.focus();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  });
  root.addEventListener("wheel", (e) => {
    const cells = e.target.closest(".cells");
    if (cells && !e.deltaX) cells.scrollLeft += e.deltaY;
  }, { passive: true });

  const items = (run) => () => state.tests.filter((t) => t !== shown()).reverse().map((t) => ({
    text: testName(t), note: t.n === 1 ? "first test" : changeWords(t.changed), run: () => run(t.n) }));
  app.provide("against", { items: () => items((n) => beside(n))().map((item, i) => ({
    ...item, checked: state.tests.filter((t) => t !== shown()).reverse()[i].n === state.against })) });
  app.provide("goback", { items: items(back) });

  for (const event of ["result", "design", "loadcase", "busy", "changes", "progress"]) app.on(event, draw);
  app.on("layout", () => root.classList.contains("along") !== strip() && draw());
  draw();
}
