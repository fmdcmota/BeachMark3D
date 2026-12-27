// The right side after a test: verdict, ranking, what could not be checked, what it rests on.

import { duration, esc, fmt, percent, reserveAt, reserveBar, RESERVE_MAX } from "./charts.js";
import { riskLevel } from "./theme.js";

const SHOWN = 8;

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
export const nice = (name) => String(name).replace(/_/g, " ");

export function modeName(row) {
  if (row.mode === "drive.stall") return cap(row.title);
  // A part's own failures already begin with its name.
  if (row.title.startsWith(`${nice(row.where)} `)) return cap(row.title);
  return `${cap(nice(row.where))}: ${row.title}`;
}

const CONFIDENCE = {
  clear: "The samples largely agree on this answer.",
  leaning: "One answer is ahead, but a fair share of samples disagree.",
  "too close to call": "The samples are split. Treat this as open.",
  "nominal values only": "One calculation with typical values, so no spread is known.",
};
export const confidenceMeaning = (word) => CONFIDENCE[word] ?? "";

export function timeText(life, wantedHours) {
  if (life.high === 0 || life.median === 0) return "first cycle";
  if (life.never?.low) return "not at this load";
  if (life.never?.median || life.median > wantedHours) {
    const beyond = `beyond ${duration(wantedHours)}`;
    if (!life.early) return beyond;
    return `${beyond}, ${life.low === 0 ? "first cycle" : duration(life.low)} at worst`;
  }
  if (life.median === null) return "not known";
  return `about ${duration(life.median)}`;
}

function when(life, wantedHours) {
  if (life.high === 0 || life.median === 0) return "on the first cycle";
  if (life.never?.median || life.median === null || life.median > wantedHours) return "";
  return `after about ${duration(life.median)} of running`;
}

function margin(reserve) {
  if (reserve.unlimited?.median) return "has no limit from load";
  if (reserve.median > RESERVE_MAX) return `could take more than ${RESERVE_MAX} times the load`;
  return `could take about ${reserve.median.toFixed(1)} times the load`;
}

function missingLine(count) {
  if (!count) return "";
  if (count === 1) return "1 thing could not be assessed, and it could fail earlier.";
  return `${count} things could not be assessed, and one of those could fail earlier.`;
}

/** The verdict in plain words. Follows the branches of the ranking, and claims no more. */
export function headline(report) {
  const [top, second] = report.ranking;
  const missing = missingLine(report.not_assessed.length);
  const out = {
    confidence: report.confidence,
    meaning: confidenceMeaning(report.confidence),
    missing,
    disclaimer: report.disclaimer,
  };
  if (!top) {
    const title = "Nothing could be assessed";
    return { ...out, tone: "unknown", kicker: "No answer yet", title, detail: "", share: "" };
  }
  const wanted = report.life_wanted.value;
  const survive = report.survive_share;
  const nominal = report.confidence === "nominal values only";
  const life = duration(wanted);
  const share = nominal
    ? `With typical values, ${survive > 0.5 ? "nothing" : "something"} fails within ${life}.`
    : `Something fails within ${life} in ${percent(1 - survive)} of samples.`;
  const failing = survive <= 0.5;
  const either = !nominal && Math.max(survive, 1 - survive) < 0.65;
  if (!failing && !either) {
    const calm = report.not_assessed.length ? "neutral" : "ok";
    return {
      ...out,
      tone: riskLevel(top.reserve.median) === "ok" ? calm : "warn",
      kicker: "Likely to last",
      title: `Nothing assessed is likely to fail within ${life}`,
      detail: `Nearest its limit: ${modeName(top)}, which ${margin(top.reserve)}.`,
      share,
    };
  }
  const close = second !== undefined && top.lead_share < 0.45;
  const names = close ? `${modeName(top)}, or ${modeName(second)}` : modeName(top);
  const time = close ? "" : when(top.life, wanted);
  let kicker = close ? "Too close to call" : "Fails first";
  let detail = time ? `${cap(time)}.` : "";
  if (either) {
    kicker = "It could go either way";
    detail = failing
      ? `If something fails, this is the likeliest first${time ? `, ${time}` : ""}.`
      : "This is the nearest to its limit.";
  }
  return { ...out, tone: either ? "warn" : "bad", kicker, title: names, detail, share };
}

const median = (row) => (row.reserve.unlimited?.median ? Infinity : row.reserve.median);

/** What differs between two reports: the first failure, and reserves that moved over 5%. */
export function changedSince(before, now) {
  const old = new Map(before.ranking.map((r) => [r.mode, r]));
  const moved = new Map();
  for (const row of now.ranking) {
    const was = old.get(row.mode);
    if (!was) continue;
    const a = median(was);
    const b = median(row);
    if (a !== b && !(Math.abs(b - a) <= 0.05 * Math.abs(a))) moved.set(row.mode, { was: a, now: b });
  }
  const first = { was: before.ranking[0] ?? null, now: now.ranking[0] ?? null };
  first.changed = first.was?.mode !== first.now?.mode;
  const present = new Set(now.ranking.map((r) => r.mode));
  return { first, moved, gone: before.ranking.filter((r) => !present.has(r.mode)) };
}

/** The load case field a "give" text points at, or null when it names none. */
export function askPath(need) {
  const found = /^\[?([a-z][\w-]*(?:\.[\w-]+)+)\]?(?=$|\s)/i.exec(need);
  return found ? found[1] : null;
}

const ICONS = {
  overload: '<path d="M10 3v8m0 0L6.5 7.5M10 11l3.500-3.500M4 15h12M6 17.500h8"/>',
  fatigue: '<path d="M3 10h3l2-5 3 10 2-7 1.500 2H17"/>',
  wear: '<circle cx="10" cy="10" r="6.500"/><path d="M10 3.500a6.500 6.500 0 0 1 6.500 6.500h-3a3.500 3.500 0 0 0-3.500-3.500z"/>',
  heat: '<path d="M8 11V5a2 2 0 1 1 4 0v6a3.500 3.500 0 1 1-4 0zM10 8v5.500"/>',
  function: '<path d="M10 3l7.500 13h-15zM10 8v3.500M10 14v.100"/>',
};
const icon = (kind) =>
  `<svg class="icon" viewBox="0 0 20 20" role="img" aria-label="${esc(kind)}">` +
  `<title>${esc(cap(kind))}</title>${ICONS[kind] ?? ICONS.function}</svg>`;

const times = (x) => (x === Infinity ? "no limit" : `${fmt(x)}×`);
const withUnit = (x, unit) => `${fmt(x)}${unit ? ` ${unit}` : ""}`;

function valueText(input) {
  let text = withUnit(input.value, input.unit);
  if (input.low !== null || input.high !== null) {
    const range = `${fmt(input.low ?? input.value)} to ${fmt(input.high ?? input.value)}`;
    text += ` <span class="faint">(${range})</span>`;
  }
  return text;
}

const originChip = (input) =>
  input.assumed ? '<span class="chip warn">assumed</span>' : '<span class="chip">given</span>';

function verdictHtml(h) {
  return (
    `<section class="verdict tone-${h.tone}" aria-label="Verdict">` +
    `<p class="kicker">${esc(h.kicker)}</p><h2>${esc(h.title)}</h2>` +
    (h.detail ? `<p>${esc(h.detail)}</p>` : "") +
    (h.share ? `<p class="muted num">${esc(h.share)}</p>` : "") +
    `<p class="confidence"><span class="chip">${esc(h.confidence)}</span> ` +
    `<span class="muted">${esc(h.meaning)}</span></p>` +
    (h.missing ? `<p class="missing">${esc(h.missing)}</p>` : "") +
    `<p class="faint small">${esc(h.disclaimer)}</p></section>`
  );
}

function changedHtml(diff) {
  const { first } = diff;
  const name = (row) => (row ? modeName(row) : "nothing ranked");
  const line = first.changed
    ? `<dl><dt>Before</dt><dd>${esc(name(first.was))}</dd>` +
      `<dt>Now</dt><dd>${esc(name(first.now))}</dd></dl>`
    : `<p>Still first: ${esc(name(first.now))}.</p>`;
  const count = diff.moved.size;
  const gone = diff.gone.length
    ? `<p class="muted small">No longer listed: ${esc(diff.gone.map(modeName).join("; "))}.</p>`
    : "";
  return (
    `<section class="changed card" aria-label="Changed since the last run">` +
    `<h3>Since the last run</h3>${line}<p class="muted small num">` +
    (count ? `${count} reserve${count > 1 ? "s" : ""} moved by more than 5%.` : "") +
    (count ? "" : "No reserve moved by more than 5%.") +
    `</p>${gone}</section>`
  );
}

function detailHtml(report, row, busy) {
  const mode = report.modes.find((m) => m.mode === row.mode);
  const inputs = new Map(report.inputs.map((i) => [i.key, i]));
  const used = (mode?.inputs ?? [])
    .map((key) => inputs.get(key))
    .filter(Boolean)
    .sort((a, b) => b.has_effect - a.has_effect || b.assumed - a.assumed);
  const fixes = report.changes
    .map((c, i) => [c, i])
    .filter(([c]) => c.mode === row.mode)
    .map(([c, i]) => {
      const from = c.from === null ? "" : ` from ${fmt(c.from)}`;
      const to = c.to === null ? "" : ` to ${fmt(c.to)}`;
      const what = `${cap(c.change)} ${nice(c.parameter).replace(".", " ")}${from}${to} ${c.unit}`;
      return (
        `<div class="fix"><p><strong>${esc(what.trim())}</strong></p>` +
        `<p class="muted">${esc(cap(c.why))}. ${esc(c.result)}</p>` +
        (c.edits
          ? `<button type="button" class="btn primary" data-fix="${i}" data-key="fix${i}"` +
            `${busy ? " disabled" : ""}>Apply and test again</button>`
          : c.manual ? `<p>${esc(c.manual)}</p>` : "") +
        `</div>`
      );
    })
    .join("");
  if (!mode) return fixes;
  const figures = Object.entries(mode.figures)
    .map(([k, v]) => `<dt>${esc(cap(k))}</dt><dd class="num">${esc(withUnit(v.value, v.unit))}</dd>`)
    .join("");
  const rows = used
    .map(
      (i) =>
        `<li><span class="key">${esc(i.key)}</span><span class="num">${valueText(i)}</span>` +
        `${originChip(i)}</li>`,
    )
    .join("");
  return (
    (fixes ? `<h4>What to change</h4>${fixes}` : "") +
    `<h4>How it is calculated</h4><p>${esc(mode.method)}</p>` +
    (figures ? `<dl class="figures">${figures}</dl>` : "") +
    (mode.limits.length
      ? `<h4>Limits of the method</h4><ul>${mode.limits.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`
      : "") +
    (rows ? `<h4>Inputs it uses</h4><ul class="used">${rows}</ul>` : "")
  );
}

function cardHtml(report, row, moved) {
  const wanted = report.life_wanted.value;
  const level = riskLevel(row.reserve.unlimited.median ? null : row.reserve.median);
  const bound = (k) => (row.reserve.unlimited[k] ? "no limit" : fmt(row.reserve[k]));
  const value = row.reserve.unlimited.median ? "no limit" : `${fmt(row.reserve.median)}×`;
  const was = moved?.get(row.mode);
  const better = was && was.now > was.was;
  const arrow = was
    ? `<span class="moved ${better ? "better" : "worse"} num">` +
      `${better ? "▲" : "▼"} ${times(was.was)} → ${times(was.now)}</span>`
    : "";
  return (
    `<article class="card mode ${level}" data-mode="${esc(row.mode)}">` +
    `<button type="button" class="mode-head" aria-expanded="false" data-key="${esc(row.mode)}">` +
    `<span class="rank num">${row.rank}</span>` +
    `<span class="mode-title"><strong>${esc(modeName(row))}</strong>` +
    `<span class="muted small">${esc(nice(row.part))} at ${esc(nice(row.where))}</span></span>` +
    `<span class="kind">${icon(row.kind)}</span>` +
    `<span class="reserve">${reserveBar(row.reserve, level, was?.was)}` +
    `<span class="reserve-text num"><b>${value}</b> reserve ` +
    `<span class="faint">${bound("low")} to ${bound("high")}</span></span></span>` +
    arrow +
    `<span class="facts num"><span>leads <b>${percent(row.lead_share)}</b></span>` +
    `<span>fails <b>${percent(row.fail_share)}</b></span>` +
    `<span title="Median running time to failure">${esc(timeText(row.life, wanted))}</span></span>` +
    `</button><div class="mode-body" hidden></div></article>`
  );
}

function scaleHtml() {
  const tick = (v, label) => `<span style="left:${reserveAt(v) * 100}%">${label}</span>`;
  return (
    `<div class="scale small faint num" aria-hidden="true">` +
    `${tick(0.1, "0.1×")}${tick(0.4, "fails")}${tick(1, "1×")}${tick(10, "10×")}</div>`
  );
}

function missingHtml(report) {
  if (!report.not_assessed.length) return "";
  const give = (need) => {
    const path = askPath(need);
    if (!path) return `<li>${esc(need)}</li>`;
    return (
      `<li><button type="button" class="link" data-ask="${esc(path)}" data-key="ask-${esc(need)}">` +
      `${esc(need)}</button></li>`
    );
  };
  const cards = report.not_assessed
    .map(
      (n) =>
        `<article class="card unassessed"><strong>${esc(cap(nice(n.where)))}: ${esc(n.title)}</strong>` +
        `<p class="muted">${esc(cap(n.reason))}.</p>` +
        (n.needs.length ? `<p class="small faint">Give</p><ul>${n.needs.map(give).join("")}</ul>` : "") +
        `</article>`,
    )
    .join("");
  return (
    `<section aria-label="Could not be assessed"><h3>Could not be assessed</h3>` +
    `<p class="muted small">None of these has passed.</p>${cards}</section>`
  );
}

function inputsHtml(report, openSet) {
  const titles = new Map(report.ranking.map((r) => [r.mode, modeName(r)]));
  const effect = (i, end) => {
    const leader = i[`leads_if_${end}`];
    const name = leader ? (titles.get(leader) ?? leader) : "nothing";
    return (
      `<dt>If ${end}</dt><dd>${esc(name)} leads, ` +
      `<span class="num">${percent(i[`fails_if_${end}`])}</span> fail</dd>`
    );
  };
  const item = (i) =>
    `<article class="input-row"><p><span class="key">${esc(i.key)}</span> ${originChip(i)}</p>` +
    `<p class="num">${valueText(i)}</p><p class="faint small source">${esc(i.from)}` +
    `${i.note ? `, ${esc(i.note)}` : ""}</p>` +
    (i.has_effect ? `<dl>${effect(i, "low")}${effect(i, "high")}</dl>` : "") +
    `</article>`;
  const matters = report.inputs.filter((i) => i.has_effect);
  const rest = report.inputs.filter((i) => !i.has_effect);
  return (
    `<section aria-label="What this rests on"><h3>What this rests on</h3>` +
    (matters.length
      ? `<p class="muted small">Those that change the answer most come first.</p>${matters.map(item).join("")}`
      : `<p class="muted">No single input moves the ranking measurably.</p>`) +
    (rest.length
      ? `<details data-details="rest"${openSet.has("rest") ? " open" : ""}>` +
        `<summary data-key="rest">${rest.length} inputs without a measurable effect</summary>` +
        `${rest.map(item).join("")}</details>`
      : "") +
    `</section>`
  );
}

function emptyHtml() {
  return (
    `<div class="idle"><h2>No test yet</h2>` +
    `<p class="muted">Press Run test. You will see here:</p><ul class="muted">` +
    `<li>what fails first, when, and how sure that is</li>` +
    `<li>every failure checked, ranked, with its reserve</li>` +
    `<li>what to change, and what could not be checked</li></ul></div>`
  );
}

const busyText = (busy) =>
  typeof busy === "string" ? busy : (busy?.text ?? "Running the test");

function bannerHtml(state) {
  const failed = state.error ?? (state.result?.ok === false ? state.result : null);
  if (state.busy) {
    return `<div class="banner" role="status"><span class="spinner"></span>${esc(busyText(state.busy))}</div>`;
  }
  if (failed) {
    const text = typeof failed === "string" ? failed : failed.error;
    const problems = (state.problems ?? failed.problems ?? []).map((p) => `<li>${esc(p)}</li>`).join("");
    return (
      `<div class="banner bad" role="alert"><div>` +
      (state.errorIn === "test" ? "<strong>The test did not run.</strong> " : "") +
      `${esc(text)}${problems ? `<ul>${problems}</ul>` : ""}` +
      (state.result && state.stale ? "<p>The results below are from an earlier setup.</p>" : "") +
      `</div></div>`
    );
  }
  if (state.stale && state.result) {
    return (
      `<div class="banner stale" role="status"><span>The setup changed since this run.</span>` +
      `<button type="button" class="btn" data-run data-key="run">Run again</button></div>`
    );
  }
  return "";
}

const reportOf = (result) => result?.report ?? (result?.ranking ? result : null);

export function mount(root, app) {
  root.innerHTML = `<div class="scroll results" tabindex="-1"><div class="banners" aria-live="polite"></div><div class="report"></div></div>`;
  const banners = root.querySelector(".banners");
  const body = root.querySelector(".report");
  const open = new Set();
  let showAll = false;
  let drawn;

  const report = () => reportOf(app.state.result);

  function keepFocus(draw) {
    const key = root.contains(document.activeElement) && document.activeElement.dataset.key;
    draw();
    if (key) root.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
  }

  function drawReport() {
    const r = report();
    if (!r) {
      body.innerHTML = app.state.busy ? "" : emptyHtml();
      return;
    }
    const before = reportOf(app.state.before);
    const diff = before && before !== r ? changedSince(before, r) : null;
    const chosen = app.state.selected;
    if (chosen?.kind === "mode" && r.ranking.findIndex((x) => x.mode === chosen.name) >= SHOWN) {
      showAll = true;
    }
    const rows = showAll ? r.ranking : r.ranking.slice(0, SHOWN);
    body.innerHTML =
      verdictHtml(headline(r)) +
      (diff ? changedHtml(diff) : "") +
      (r.ranking.length
        ? `<section aria-label="Ranking"><h3>Ranking</h3><p class="muted small">${esc(r.legend)}</p>` +
          scaleHtml() +
          rows.map((row) => cardHtml(r, row, diff?.moved)).join("") +
          (r.ranking.length > SHOWN
            ? `<button type="button" class="btn ghost more" data-more data-key="more">` +
              `${showAll ? `Show first ${SHOWN}` : `Show all ${r.ranking.length}`}</button>`
            : "") +
          `</section>`
        : "") +
      missingHtml(r) +
      inputsHtml(r, open);
    mark();
  }

  function draw() {
    const { result, before, busy, stale } = app.state;
    keepFocus(() => {
      banners.innerHTML = bannerHtml(app.state);
      const next = [report(), before, !!busy];
      if (!drawn || next.some((x, i) => x !== drawn[i])) {
        drawn = next;
        drawReport();
      }
    });
    body.classList.toggle("old", !!(busy || stale) && !!result);
  }

  /** Does a ref name this failure, its joint or the part that gives way? */
  function touches(ref, id) {
    if (!ref) return false;
    if (ref.kind === "mode") return ref.name === id;
    const place = app.state.result?.places?.[id];
    if (!place) return false;
    if (ref.kind === "body") return place.body === ref.name;
    return place.kind === ref.kind && place.name === ref.name;
  }

  function mark() {
    const r = report();
    if (!r) return;
    const { selected, hovered, busy } = app.state;
    for (const card of body.querySelectorAll(".mode")) {
      const id = card.dataset.mode;
      const isOpen = selected?.kind === "mode" && selected.name === id;
      card.classList.toggle("selected", isOpen);
      card.classList.toggle("related", !isOpen && touches(selected, id));
      card.classList.toggle("hovered", touches(hovered, id));
      card.firstElementChild.setAttribute("aria-expanded", String(isOpen));
      const detail = card.lastElementChild;
      if (isOpen && detail.hidden) {
        detail.innerHTML = detailHtml(r, r.ranking.find((x) => x.mode === id), busy);
      }
      detail.hidden = !isOpen;
    }
  }

  root.addEventListener("click", (e) => {
    const at = (selector) => e.target.closest(selector);
    const head = at(".mode-head");
    if (head) {
      const name = head.parentElement.dataset.mode;
      const same = app.state.selected?.kind === "mode" && app.state.selected.name === name;
      app.select(same ? null : { kind: "mode", name });
    } else if (at("[data-fix]")) {
      app.applyChange(report().changes[Number(at("[data-fix]").dataset.fix)]);
    } else if (at("[data-ask]")) {
      app.emit("ask", { path: at("[data-ask]").dataset.ask });
    } else if (at("[data-run]")) {
      app.run();
    } else if (at("[data-more]")) {
      showAll = !showAll;
      keepFocus(drawReport);
    }
  });

  const hoverFrom = (e) => e.target.closest?.(".mode-head");
  for (const [event, on] of [["pointerover", true], ["focusin", true], ["pointerout", false], ["focusout", false]]) {
    root.addEventListener(event, (e) => {
      const head = hoverFrom(e);
      if (!head || head.contains(e.relatedTarget)) return;
      app.hover(on ? { kind: "mode", name: head.parentElement.dataset.mode } : null);
    });
  }
  root.addEventListener(
    "toggle",
    (e) => {
      const name = e.target.dataset?.details;
      if (name) open[e.target.open ? "add" : "delete"](name);
    },
    true,
  );

  app.on("result", (what) => {
    draw();
    if (what?.ran) root.firstElementChild.scrollTop = 0;
  });
  app.on("busy", draw);
  app.on("view", draw);
  app.on("loadcase", draw);
  app.on("design", draw);
  app.on("error", draw);
  app.on("hover", mark);
  app.on("select", () => {
    const chosen = app.state.selected;
    if (chosen?.kind === "mode" && !body.querySelector(`[data-mode="${CSS.escape(chosen.name)}"]`)) {
      drawReport();
    }
    mark();
    body.querySelector(".mode.selected")?.scrollIntoView({ block: "nearest" });
  });
  draw();
}
