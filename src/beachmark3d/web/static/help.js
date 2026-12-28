// Help: a pane about what is in use when it is asked for. The command under the pointer, the field,
// the failure chosen, what could not be assessed, or the contents with a search. What it says about
// the checks is read from docs/CHECKS.md, which the program sends along, and what it says about the
// commands from their table, so that neither can drift from what the program does.

import { command, COMMANDS } from "./commands.js";
import { icon } from "./icons.js";
import { changeText, offers } from "./results.js";
import { WHERE } from "./search.js";
import { cap, esc, nice, times } from "./text.js";
import { fieldName, isJointQuestion } from "./words.js";

const DOC = "help/checks.md";

// ---------------------------------------------------------------- the document

/** The document as sections: its headings in order, each with the text up to the next one. */
export function parseDoc(text) {
  const sections = [];
  let fenced = false;
  for (const line of String(text).split(/\r?\n/)) {
    if (line.startsWith("```")) fenced = !fenced;
    const head = !fenced && /^(#{1,4}) +(.*)$/.exec(line);
    if (head) sections.push({ level: head[1].length, title: head[2].trim(), body: "" });
    else if (sections.length) sections.at(-1).body += `${line}\n`;
  }
  return sections;
}

const cells = (line) => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim());

/** The table "All checks": one row for each result, with what it cannot do without. */
export function checkRows(sections) {
  const table = sections.find((s) => s.title === "All checks")?.body ?? "";
  return table.split("\n").filter((line) => line.startsWith("|")).slice(2).map((line) => {
    const [id = "", failure = "", applies = "", kind = "", inputs = ""] = cells(line);
    const ids = [...id.matchAll(/`([^`]+)`/g)].map((m) => m[1]);
    return { suffixes: ids.map((s) => s.slice(s.lastIndexOf(".") + 1)), ids, failure, applies, kind, inputs };
  });
}

// The heading that gives the working of each result, by the last part of its name. A check that is
// not listed here is found by where the document names it, so that new ones need no line.
export const HEADINGS = {
  bush_pressure: "Bush pressure", pin_shear: "Pin shear", pin_bending: "Pin bending", pin_fatigue: "Pin fatigue",
  bush_wear: "Bush wear and pin wear", pin_wear: "Bush wear and pin wear", overheating: "Overheating", pv: "PV",
  slider_pressure: "Slider pressure", slider_wear: "Slider wear", bearing_life: "Bearing life",
  bearing_static: "Bearing static load", thread_pressure: "Nut thread pressure", thread_wear: "Nut thread wear",
  screw_buckling: "Screw buckling", screw_core: "Screw core", drives_back: "Screw drives back",
  screw_overload: "Screw yields", thread_strip: "Thread strips", screw_fatigue: "Screw fatigue",
  press_slip: "Press fit slips", hub_split: "Hub splits", shaft_yield: "Shaft yields",
  a_tooth_bending: "Tooth bending (yield)", a_tooth_fatigue: "Tooth root fatigue", a_tooth_surface: "Tooth face dents (metal gears)",
  a_tooth_wear: "Tooth wear (plastic and bronze gears)", a_tooth_overheating: "Tooth overheating (plastic gears)",
  mesh: "Do the teeth mesh?", fit: "Can it turn or slide freely?", surface_yield: "Contact surface yields",
  pressure: "Plastic surface is crushed", eye: "Eye tears", eye_fatigue: "Eye cracks", buckling: "Link buckling",
  stall: "Motor stalls", jam: "Friction locks the mechanism", speed: "Motors and servos", travel: "Motors and servos",
  gearbox: "Motors and servos", start: "Motors and servos", heat: "Motors and servos",
  range: "Does it work?", output: "Does it work?",
};

/** The sections that say how a result is worked out, the best first. `about` says what it is on. */
export function sectionsFor(sections, mode, { joint = "", part = "", name = "" } = {}) {
  let key = String(mode).slice(String(mode).lastIndexOf(".") + 1).replace(/^b_tooth/, "a_tooth");
  const named = (title) => sections.filter((s) => s.title.startsWith(title)).slice(0, 1);
  if (key === "overheating" && /slid|prismatic/.test(joint)) return named("Slider overheating");
  if (key === "yield" || key === "fatigue") {
    const title = `${part === "shaft" ? "Shaft" : "Link"} ${key}`;
    return [...named(title), ...(part === "shape" ? named("Parts checked from their shape") : [])];
  }
  if (Object.hasOwn(HEADINGS, key)) return named(HEADINGS[key]);
  const exact = sections.filter((s) => s.body.includes(`.${key}\``) && s.title !== "All checks");
  if (exact.length) return exact.slice(0, 2);
  const words = String(name).toLowerCase().split(/\W+/).filter((w) => w.length > 3);
  const score = (s) => words.filter((w) => s.title.toLowerCase().includes(w)).length;
  return sections.filter((s) => score(s) > 1).sort((a, b) => score(b) - score(a)).slice(0, 1);
}

const inline = (text) => esc(text)
  .replace(/`([^`]+)`/g, "<code>$1</code>")
  .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
  .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
  .replace(/(^|\s)(https?:\/\/[^\s<]+?)(?=[.,;)]?(\s|$))/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');

/** The little Markdown the document uses: paragraphs, lists, tables and formulas. */
export function toHtml(text) {
  const lines = String(text).split("\n");
  const out = [];
  const take = (test) => {
    const found = [];
    while (lines.length && test(lines[0])) found.push(lines.shift());
    return found;
  };
  while (lines.length) {
    const line = lines[0];
    if (!line.trim()) lines.shift();
    else if (line.startsWith("```")) {
      lines.shift();
      out.push(`<pre>${esc(take((l) => !l.startsWith("```")).join("\n"))}</pre>`);
      lines.shift();
    } else if (line.startsWith("    ")) {
      out.push(`<pre>${esc(take((l) => l.startsWith("    ")).map((l) => l.slice(4)).join("\n"))}</pre>`);
    } else if (line.startsWith("|")) {
      const [head, , ...rows] = take((l) => l.startsWith("|")).map(cells);
      const row = (tag, r) => `<tr>${r.map((c) => `<${tag}>${inline(c)}</${tag}>`).join("")}</tr>`;
      out.push(`<div class="hp-table"><table><thead>${row("th", head)}</thead><tbody>${rows.map((r) => row("td", r)).join("")}</tbody></table></div>`);
    } else if (/^[-*] /.test(line)) {
      out.push(`<ul>${take((l) => /^[-*] /.test(l)).map((l) => `<li>${inline(l.slice(2))}</li>`).join("")}</ul>`);
    } else if (/^#{1,4} /.test(line)) out.push(`<h4>${inline(lines.shift().replace(/^#+ /, ""))}</h4>`);
    else out.push(`<p>${inline(take((l) => l.trim() && !/^(```| {4}|\||[-*] |#)/.test(l)).join(" ") || lines.shift())}</p>`);
  }
  return out.join("");
}

// ---------------------------------------------------------------- words of its own

/** What the kinds of failure are, for somebody who has not read the reference. */
export const KIND_WORDS = {
  overload: ["Overload", "One load that is too large. It happens on the first cycle or never.",
    "Make the section larger, use a stronger material, or lower the load."],
  fatigue: ["Cracking from repeated load", "The load is well under what breaks it at once, but it comes and goes until a crack grows.",
    "Lower how far the stress swings: a larger section, no sharp step or hole where it is highest, or a material that fatigues more slowly."],
  wear: ["Wear", "Surfaces rubbing under load lose a little each cycle until the play or the thickness is past its limit.",
    "Spread the load over a longer or wider face, use a pair of materials that wears less, or grease it."],
  heat: ["Heat", "Friction warms the place faster than it can cool, until the material is past its temperature.",
    "Lower the friction or the speed, give it more length to shed heat, or run it for shorter spells."],
  function: ["It does not do its job", "Something stops the motion or lets it give way, before anything breaks.",
    "Change what the failure names: the motor, the friction, the fit or the size."],
  works: ["Whether it works at all", "Asked before any failure is ranked: it must turn, reach, fit and mesh.",
    "Put right what stops it. Nothing after it can be trusted until it moves."],
};

/** How the program is used, in the order of the work. */
const ORDER = [
  ["Open", "An assembly from 3D Builds, a STEP file from SolidWorks, or one of the examples."],
  ["Set up", "Say what drives it, what it works against and how its joints are made. The count beside the tab is what is still missing."],
  ["Run the test", "Ctrl+Enter. Every joint and part is checked, many times over with the uncertain values varied."],
  ["Read the answer", "Whether it works, then what fails first and how soon. A load reserve below 1 fails; it says how many times larger the loads could be."],
  ["Change and compare", "Apply a suggested change or type a new size, run again, and compare the two tests."],
];

/** The words of a heading or a name, for finding by what was typed. */
export function matching(list, typed, of) {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const rank = (item) => {
    const [title, more = ""] = of(item);
    const at = title.toLowerCase();
    const all = `${at} ${more.toLowerCase()}`;
    return words.every((w) => all.includes(w)) ? 1 + words.filter((w) => at.includes(w)).length : 0;
  };
  return list.map((item) => [rank(item), item]).filter(([r]) => r).sort(([a], [b]) => b - a).map(([, item]) => item);
}

// ---------------------------------------------------------------- what is in use

/** What an element of the page is about, or nothing. */
export function aboutElement(el) {
  if (!el?.closest || el.closest(".help-pane")) return null;
  const command = el.closest("[data-do]")?.dataset.do;
  if (command && command !== "help") return { kind: "command", id: command };
  const field = el.closest(".pf");
  if (field) return { kind: "field", el: field };
  const mode = el.closest("[data-mode]")?.dataset.mode ?? el.closest("[data-check]")?.dataset.check;
  if (mode) return { kind: "mode", id: mode };
  if (el.closest('[data-key="unassessed"], [data-goto="unassessed"], [data-page="unassessed"]')) return { kind: "unassessed" };
  return null;
}

/** The first of these that is about something: the command under the pointer, the field in use or
 *  under the pointer, a failure under it, the failure chosen, else the contents. */
export function subject({ over, focus, selected }) {
  const at = aboutElement(over);
  const held = aboutElement(focus);
  if (at?.kind === "command") return at;
  if (held?.kind === "field") return held;
  if (at) return at;
  if (held) return held;
  if (selected?.kind === "mode") return { kind: "mode", id: selected.name };
  return { kind: "contents" };
}

/** What a field says of itself, read while it is on the page. */
function fieldFacts(el) {
  const label = el.querySelector("label, .pf-label");
  const control = el.querySelector("[data-path]");
  return {
    title: label?.textContent.trim() ?? "",
    hint: label?.dataset.tip ?? control?.dataset.tip ?? "",
    path: control?.dataset.path ?? el.dataset.key ?? "",
    lines: [...el.querySelectorAll(".pf-why, .pf-line")].map((e) => e.textContent.trim()).filter(Boolean),
    choices: [...el.querySelectorAll("select option")].map((e) => e.textContent.trim()).filter(Boolean),
    missing: Boolean(el.querySelector("[data-missing]")),
  };
}

/** The checks that cannot do without what the last part of a path names. */
export function neededBy(rows, path) {
  const key = String(path).slice(String(path).lastIndexOf(".") + 1);
  const word = new RegExp(`(^|[\\s,])${key.replace(/\W/g, "")}($|[\\s,])`);
  return key ? rows.filter((r) => word.test(r.inputs)) : [];
}

// ---------------------------------------------------------------- the pane

export function mountHelp(app) {
  // Its own style sheet, for the help, the shortcuts and the tour.
  document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: "help.css" }));
  const pane = document.createElement("aside");
  pane.className = "pane help-pane";
  pane.hidden = true;
  pane.setAttribute("aria-label", "Help");
  pane.innerHTML = `<div class="pane-head"><h2 class="grow">Help</h2>
      <button type="button" class="cmd bare" data-back aria-label="Back" data-tip="Back">${icon("undo")}</button>
      <button type="button" class="cmd bare" data-contents aria-label="Contents" data-tip="Contents">${icon("list")}</button>
      <button type="button" class="cmd bare" data-shut aria-label="Close help" data-tip="Close help" data-keys="Escape">${icon("close")}</button></div>
    <div class="hp-find"><input class="input" type="search" aria-label="Search the help" placeholder="Search the help" autocomplete="off" spellcheck="false"></div>
    <div class="hp-body" tabindex="0"></div>`;
  document.body.append(pane);
  const body = pane.querySelector(".hp-body");
  const find = pane.querySelector("input");

  let sections = [];
  let rows = [];
  const loaded = fetch(DOC).then((r) => (r.ok ? r.text() : "")).catch(() => "").then((text) => {
    sections = parseDoc(text);
    rows = checkRows(sections);
    if (!pane.hidden) draw();
  });

  const trail = [];
  let page = { kind: "contents" };
  let back = null; // where the keyboard was before
  let over = null;
  addEventListener("pointerover", (e) => (over = e.target));
  document.documentElement.addEventListener("pointerleave", () => (over = null));

  const go = (kind, id, words) => `<button type="button" class="link" data-go="${kind}" data-id="${esc(id)}">${esc(words.replace(/`/g, ""))}</button>`;
  const list = (items) => `<ul class="hp-links">${items.map((i) => `<li>${i}</li>`).join("")}</ul>`;
  const section = (s) => (s ? `<h3>${inline(s.title)}</h3>${toHtml(s.body)}` : "");
  const titled = (title) => sections.find((s) => s.title === title);
  const noDoc = '<p class="quiet">The reference for the checks could not be read.</p>';

  const PAGES = {
    contents() {
      const chosen = app.state.selected?.kind === "mode" ? app.state.selected.name : "";
      const row = chosen && app.state.result?.report.ranking.find((r) => r.mode === chosen);
      const guide = ["Reading the results", "Does it work?", "Ranking", "Trial of suggested changes", "What is not checked at all"];
      const top = [row && go("mode", chosen, row.name), go("unassessed", "", "Not assessed, and what each check needs"),
        app.has("tour") && `<button type="button" class="link" data-run="tour">Take the two-minute tour</button>`,
        app.has("keys") && `<button type="button" class="link" data-run="keys">Keyboard shortcuts and quick toolbar</button>`,
        go("commands", "", "Every command")].filter(Boolean);
      return `<p class="quiet">F1 opens the help about what the pointer is on, the field you are in, or the failure you chose.</p>
        ${list(top)}<h3>The order of work</h3><ol>${ORDER.map(([a, b]) => `<li><b>${a}.</b> ${b}</li>`).join("")}</ol>
        <h3>About the results</h3>${list(guide.filter(titled).map((t) => go("section", t, t)))}
        <h3>How each check works</h3>${sections.length ? list(sections.filter((s) => s.level === 2 && !guide.includes(s.title)).map((s) => go("section", s.title, s.title))) : noDoc}`;
    },
    commands() {
      return `<h3>Every command</h3><dl class="hp-commands">${COMMANDS.filter((c) => app.has(c.id)).map((c) =>
        `<div><dt>${go("command", c.id, c.name)}</dt><dd>${c.key ? `<kbd>${esc(c.key)}</kbd>` : ""}</dd></div>`).join("")}</dl>`;
    },
    command({ id }) {
      const c = command(id);
      if (!c) return PAGES.contents();
      const why = app.why(id);
      const tip = app.tip(id);
      const where = WHERE.get(id);
      return `<h3>${esc(c.name)}</h3>${tip ? `<p>${esc(tip)}</p>` : ""}
        ${why ? `<p class="near">Grey now: ${esc(why)}.</p>` : ""}
        <dl class="hp-facts">${where ? `<div><dt>Found on</dt><dd>${esc(where)}</dd></div>` : ""}
        <div><dt>Key</dt><dd>${c.key ? [c.key, c.also].filter(Boolean).map((k) => `<kbd>${esc(k)}</kbd>`).join(" ") : "None yet"}</dd></div></dl>
        ${list([why ? "" : `<button type="button" class="link" data-run="${esc(id)}">Do it now</button>`,
          app.has("keys") ? `<button type="button" class="link" data-run="keys">Change its key or add it to the quick toolbar</button>` : ""].filter(Boolean))}`;
    },
    field({ facts }) {
      const need = neededBy(rows, facts.path);
      const key = facts.path.slice(facts.path.lastIndexOf(".") + 1);
      const more = sections.filter((s) => s.title !== "All checks" && s.body.includes(`\`${key}\``)).slice(0, 6);
      return `<h3>${esc(facts.title || "This field")}</h3>
        ${facts.hint ? `<p>${esc(facts.hint)}</p>` : ""}${facts.lines.map((l) => `<p>${esc(l)}</p>`).join("")}
        ${facts.missing ? '<p class="near">The test cannot do without this, or leaves out what needs it.</p>' : ""}
        ${facts.choices.length ? `<h4>To choose from</h4><ul>${facts.choices.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`
          : "<p>Type a value with its unit, such as 25 mm or 0.5 N*m.</p>"}
        <p>A field left blank is either assumed, and listed as assumed with the results, or the check that needs it is listed as not assessed.</p>
        ${need.length ? `<h4>Checks that need it</h4><ul>${need.map((r) => `<li>${esc(cap(r.failure))}</li>`).join("")}</ul>` : ""}
        ${more.length ? `<h4>Where the reference speaks of it</h4>${list(more.map((s) => go("section", s.title, s.title)))}` : ""}`;
    },
    mode({ id }) {
      const report = app.state.result?.report;
      const found = report?.ranking.find((r) => r.mode === id);
      const other = report?.modes.find((m) => m.mode === id);
      const row = found ?? other;
      const name = row?.name ?? rows.find((r) => r.suffixes.includes(id.slice(id.lastIndexOf(".") + 1)))?.failure ?? nice(id);
      const at = id.slice(0, id.lastIndexOf("."));
      const about = { joint: app.state.design?.joints.find((j) => j.name === at)?.kind ?? "", part: app.state.loadcase?.part?.[at]?.type ?? "", name };
      const kind = KIND_WORDS[row?.kind] ?? KIND_WORDS[rows.find((r) => r.suffixes.includes(id.slice(id.lastIndexOf(".") + 1)))?.kind];
      const working = sectionsFor(sections, id, about);
      const changes = report ? offers(report).filter((g) => g.all.some((c) => c.mode === id)) : [];
      const table = rows.find((r) => r.suffixes.includes(id.slice(id.lastIndexOf(".") + 1)));
      const reserve = found && (found.reserve.unlimited?.median ? "no limit" : times(found.reserve.median));
      return `<h3>${esc(cap(name))}</h3>
        ${found ? `<p>Typical load reserve <b>${esc(reserve)}</b>. Below 1 it fails within the wanted life.</p>` : ""}
        ${kind ? `<h4>What it means</h4><p>${esc(kind[1])}</p>` : ""}
        <h4>What to do</h4>${changes.length
          ? `<p>This test tried these on the whole mechanism:</p><ul>${changes.map((g) => `<li>${esc(changeText(report, g.apply))}</li>`).join("")}</ul>`
          : ""}${kind ? `<p>${esc(kind[2])}</p>` : ""}
        ${table ? `<h4>What the check needs</h4><p>${inline(cap(table.inputs))}. Materials count too: their figures come from the library, or from you.</p>` : ""}
        ${found ? list([`<button type="button" class="link" data-show="${esc(id)}">Show it in the results, with its figures</button>`]) : ""}
        <h4>How it is worked out</h4>${working.length ? working.map(section).join("") : sections.length
          ? `<p>The reference has no heading of its own for this check. ${go("section", "All checks", "All checks")}.</p>` : noDoc}
        ${list([go("section", "Reading the results", "What load reserve, life and spread mean")])}`;
    },
    unassessed() {
      const gaps = app.state.result?.report.not_assessed ?? [];
      const mine = gaps.map((n) => {
        const needs = (n.needs ?? []).map((path) => `<li><button type="button" class="link" data-answer="${esc(path)}">${
          esc(isJointQuestion(path) ? "Settle this joint" : fieldName(path, app.state.design, app.state.schema, app.state.loadcase))}</button></li>`);
        // What to give is listed under it, so the reason need not say it too.
        const why = n.needs?.length ? n.reason.replace(/(\. |; )[Gg]ive .*$/s, "") : n.reason;
        return `<li><b>${esc(cap(nice(n.title)))}</b><br>${esc(cap(nice(why)))}${needs.length ? `<ul>${needs.join("")}</ul>` : ""}</li>`;
      });
      return `<h3>Not assessed</h3>
        <p>A check that lacks an input is not run and is listed as not assessed. It never counts as a pass: it could fail before anything in the ranking.</p>
        ${app.state.result ? `<h4>In the last test of this design</h4>${gaps.length ? `<ul class="hp-gaps">${mine.join("")}</ul>` : "<p>Every joint, part and gear pair had what its checks need.</p>"}` : ""}
        <h4>What each check needs</h4>${rows.length ? `<div class="hp-table"><table><thead><tr><th>Failure</th><th>Give</th></tr></thead><tbody>${
          rows.map((r) => `<tr><td>${inline(r.failure)}</td><td>${inline(r.inputs)}</td></tr>`).join("")}</tbody></table></div>
          <p class="quiet">Materials are needed as well: their strength, friction and wear come from the library, and a figure it does not hold must be given. "None can help" means the program does not work that failure out at all.</p>` : noDoc}`;
    },
    section({ id }) {
      const at = sections.findIndex((s) => s.title === id);
      if (at < 0) return PAGES.contents();
      const [first, ...after] = sections.slice(at);
      const end = after.findIndex((s) => s.level <= first.level);
      return [first, ...after.slice(0, end < 0 ? after.length : end)].map(section).join("");
    },
    search({ typed }) {
      const commands = matching(COMMANDS.filter((c) => app.has(c.id)), typed, (c) => [c.name, `${c.word} ${c.tip}`]).slice(0, 8);
      const checks = matching(rows, typed, (r) => [r.failure, `${r.inputs} ${r.applies}`]).slice(0, 6);
      const texts = matching(sections.filter((s) => s.level > 1), typed, (s) => [s.title, s.body]).slice(0, 12);
      const group = (words, items) => (items.length ? `<h4>${words}</h4>${list(items)}` : "");
      return group("Checks", checks.map((r) => go("check", r.ids[0] ?? r.failure, cap(r.failure.replace(/`/g, "")))))
        + group("Commands", commands.map((c) => go("command", c.id, c.name)))
        + group("Reference", texts.map((s) => go("section", s.title, s.title)))
        || "<p>Nothing by those words.</p>";
    },
    check({ id }) {
      // A row of the table of checks, which is about no joint or part in particular.
      return PAGES.mode({ id: id.replace(/<[^>]*>/, "any") });
    },
  };

  function draw() {
    body.innerHTML = PAGES[page.kind](page);
    pane.querySelector("[data-back]").setAttribute("aria-disabled", String(!trail.length));
  }
  function show(next, { keep = true } = {}) {
    if (keep && !pane.hidden && page.kind !== "search") trail.push(page);
    if (next.kind === "field" && next.el) next = { kind: "field", facts: fieldFacts(next.el) };
    page = next;
    if (pane.hidden) {
      back = document.activeElement;
      pane.hidden = false;
    }
    // Under the command bar, which the start page does not have.
    const bar = document.querySelector(".ribbon");
    pane.style.top = `${(bar.hidden ? document.querySelector(".top") : bar).getBoundingClientRect().bottom}px`;
    if (next.kind !== "search") find.value = "";
    draw();
    body.scrollTop = 0;
  }
  function shut() {
    pane.hidden = true;
    trail.length = 0;
    if (back?.isConnected) back.focus({ preventScroll: true });
  }
  /** Open about what is in use now. */
  function open(wanted) {
    const next = wanted ?? subject({ over, focus: document.activeElement, selected: app.state.selected });
    show(next.kind === "field" && next.el ? { kind: "field", facts: fieldFacts(next.el) } : next);
    if (!next.kind.startsWith("field")) body.focus({ preventScroll: true });
  }

  pane.addEventListener("click", (e) => {
    const t = e.target.closest("button");
    if (!t) return;
    if (t.dataset.go) show({ kind: t.dataset.go, id: t.dataset.id });
    else if (t.hasAttribute("data-shut")) shut();
    else if (t.hasAttribute("data-contents")) show({ kind: "contents" });
    else if (t.hasAttribute("data-back") && trail.length) show(trail.pop(), { keep: false });
    else if (t.dataset.run) {
      // What takes over the window closes the help first.
      if (["keys", "tour"].includes(t.dataset.run)) shut();
      app.do(t.dataset.run);
    } else if (t.dataset.show) {
      app.select({ kind: "mode", name: t.dataset.show });
      app.go("results");
      app.layout.open("results");
      shut();
    } else if (t.dataset.answer) {
      app.toAnswer(t.dataset.answer);
      shut();
    }
  });
  pane.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    e.preventDefault();
    e.stopPropagation();
    shut();
  });
  find.addEventListener("input", () => {
    const typed = find.value.trim();
    if (typed) show({ kind: "search", typed });
    else show(trail.pop() ?? { kind: "contents" }, { keep: false });
  });
  // With the help open, choosing another failure turns to it.
  app.on("select", (ref) => ref?.kind === "mode" && !pane.hidden && ["mode", "contents"].includes(page.kind) && show({ kind: "mode", id: ref.name }));
  app.on("design", (what) => what?.fresh && !pane.hidden && show({ kind: "contents" }));

  app.provide("help", () => open());
  app.provide("checksdoc", () => loaded.then(() => open({ kind: "contents" })));
  return { open, shut };
}
