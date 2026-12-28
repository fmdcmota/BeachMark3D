// Find it by experiment: one page for an experiment at home, fields for its readings, and what
// they do to the answer. The program behind the page does the arithmetic (experiments.py).

import { post } from "./api.js";
import { esc } from "./text.js";

const WORDS = {
  friction: { title: "Friction by tilting", value: "friction", readings: "friction_readings" },
  wear: { title: "Wear by running one pin", value: "wear rate", readings: "wear_readings" },
};

/** Values that the page holds for each pair; the rest of a `[[pair]]` is the program's. */
const OWN = {
  friction: ["mu", "static_friction", "friction_readings"],
  wear: ["wear_rate", "wear_readings"],
};

export const isMeasured = (input) => input.from?.startsWith("measured by you");

/** The button under an input that an experiment can find. */
export const offerButton = (input) =>
  input.experiment
    ? `<button type="button" class="btn find" data-experiment="${esc(input.key)}" data-key="find">` +
      `${isMeasured(input) ? "Do the experiment again" : "Find it by experiment"}</button>`
    : "";

// ---- The setup ----

const sameSides = (entry, offer) =>
  entry.a === offer.a && entry.b === offer.b && (entry.lubrication ?? "dry") === "dry";

export const entryOf = (loadcase, offer) => loadcase?.pair?.find((e) => sameSides(e, offer));

/** The `[[pair]]` tables with what was found for this pair put in, or taken out if `values` is null. */
export function withValues(pairs = [], offer, values) {
  const old = pairs.find((e) => sameSides(e, offer));
  const entry = { a: offer.a, b: offer.b, lubrication: "dry", ...old };
  for (const key of OWN[offer.kind]) delete entry[key];
  Object.assign(entry, values ?? {});
  const holds = entry.mu || entry.wear_rate;
  const next = pairs.flatMap((e) => (e === old ? (holds ? [entry] : []) : [e]));
  if (!old && holds) next.push(entry);
  return next.length ? next : undefined;
}

// ---- Before and after ----

const round = (x) => (x === null || x === undefined ? "no limit" : x >= 100 ? `${Math.round(x)}` : x.toPrecision(2));
const percent = (x) => `${Math.round(100 * x)}%`;

/** How the answer moved between the last test without these readings and this one. */
export function beforeAfter(tests = [], result) {
  const at = tests.findIndex((t) => t.result === result);
  const now = tests[at];
  const pairs = (t) => JSON.stringify(t.loadcase.pair ?? []);
  if (!now?.loadcase.pair?.length) return null;
  const was = tests.slice(0, at).reverse().find((t) => pairs(t) !== pairs(now));
  if (!was) return null;
  const [a, b] = [was.result.report ?? was.result, now.result.report ?? now.result];
  const used = new Set(
    now.loadcase.pair.flatMap((e) => [
      ...(e.mu ? [`${e.a} on ${e.b}.friction`] : []),
      ...(e.wear_rate ? [`${e.a} on ${e.b}.wear_rate`] : []),
    ]),
  );
  const rests = new Set((b.modes ?? []).filter((m) => m.inputs.some((k) => used.has(k))).map((m) => m.mode));
  const all = b.ranking
    .filter((r) => rests.has(r.mode))
    .flatMap((r) => {
      const old = a.ranking.find((o) => o.mode === r.mode);
      return old ? [{ mode: r.mode, name: r.name, was: old.reserve, is: r.reserve }] : [];
    });
  // What moved; if nothing did, the nearest failure that rests on the readings says so.
  const moved = all.filter((r) => JSON.stringify(span(r.was)) !== JSON.stringify(span(r.is)));
  const rows = moved.length ? moved.slice(0, 3) : all.slice(0, 1);
  return {
    test: was.n,
    rows,
    fails: [a.survive_share, b.survive_share].map((s) => (s === null || s === undefined ? null : 1 - s)),
    first: [a.ranking[0]?.name, b.ranking[0]?.name],
  };
}

const span = (r) => [r.unlimited?.low ? null : r.low, r.unlimited?.high ? null : r.high];

/** Ranges as bars on one log scale, with the reserve of 1 marked where there is one. */
export function rangeBars(bars, { one = false, show = round } = {}) {
  const ends = bars.flatMap((b) => [b.low, b.high]).filter((x) => x > 0);
  if (one) ends.push(1);
  if (!ends.length) return "";
  const lo = Math.log10(Math.min(...ends)) - 0.08;
  const hi = Math.log10(Math.max(...ends)) + 0.08;
  const x = (v) => (v === null || v === undefined ? 100 : (100 * (Math.log10(v) - lo)) / (hi - lo)).toFixed(2);
  const line = (b) => {
    const [from, to] = [x(b.low), x(b.high)];
    return (
      `<div class="xp-bar${b.now ? " now" : ""}" data-key="${esc(b.label)}"><span class="of">${esc(b.label)}</span>` +
      `<svg viewBox="0 0 100 12" preserveAspectRatio="none" aria-hidden="true">` +
      `<line class="axis" x1="0" x2="100" y1="6" y2="6"/>` +
      (one ? `<line class="one" x1="${x(1)}" x2="${x(1)}" y1="0" y2="12"/>` : "") +
      `<rect x="${from}" y="3" width="${Math.max(0.8, to - from).toFixed(2)}" height="6"/>` +
      (b.nominal ? `<path class="mid" d="M${x(b.nominal)} 0V3M${x(b.nominal)} 9V12"/>` : "") +
      `</svg><span class="num">${esc(show(b.low))} to ${esc(show(b.high))}</span></div>`
    );
  };
  return `<div class="xp-bars">${bars.map(line).join("")}</div>`;
}

export function beforeAfterHtml(change) {
  if (!change) return "";
  const [was, is] = change.fails;
  const failing = was === null || is === null ? "" :
    `<p>Something fails in <b class="num">${percent(is)}</b> of samples; before, ${percent(was)}.</p>`;
  const [first, now] = change.first;
  const lead = !now ? "" : first === now
    ? `<p>Still first to fail: ${esc(now)}.</p>`
    : `<p>First to fail now: <b>${esc(now)}</b>; before, ${esc(first ?? "nothing")}.</p>`;
  const rows = change.rows.map((r) => {
    const [a, b] = [span(r.was), span(r.is)];
    return (
      `<div class="xp-moved" data-key="${esc(r.mode)}"><p class="name">${esc(r.name)}, reserve</p>` +
      rangeBars(
        [{ label: "As it was", low: a[0], high: a[1] }, { label: "As it is", low: b[0], high: b[1], now: true }],
        { one: true },
      ) + `</div>`
    );
  }).join("");
  return (
    `<section class="part experiment-change" data-key="experiment-change" aria-label="With your readings">` +
    `<h3 tabindex="-1">With your readings</h3>` +
    `<p class="quiet small note">5 to 95% ranges, against test ${change.test}. ` +
    `The line marks a reserve of 1: left of it, it fails.</p>` +
    rows + failing + lead + `</section>`
  );
}

// ---- The drawings, in the program's own line style ----

const draw = (box, label, body) =>
  `<svg class="drawing" viewBox="${box}" role="img" aria-label="${label}">${body}</svg>`;

const DRAWINGS = {
  friction: draw(
    "0 54 320 100",
    "A printed block on a strip, one end of the strip raised",
    `<path class="floor" d="M12 128H308"/>` +
    `<path d="M40 128 264 70 267 81 53 137 40 128Z" class="solid"/>` +
    `<path d="M128 105.2 182 91.2 176.500 70 122.500 84Z" class="print"/>` +
    `<path class="thin" d="M128 100 176 87.6M127 95.5 175 83M125.500 91 173 78.700M124 87.500 172 75"/>` +
    `<path class="thin" d="M104 128A64 64 0 0 0 102 112"/>` +
    `<path class="thin dash" d="M264 70V128"/><path class="thin" d="M260 76 264 70 268 76M260 122 264 128 268 122"/>` +
    `<path class="thin" d="M200 78 162 88M169 80 162 88 172 90"/>` +
    `<text x="82" y="145">angle</text><text x="272" y="103">height</text>` +
    `<text x="92" y="66">flat print</text><text x="150" y="144">strip of the other material</text>` +
    `<text x="22" y="145">pivot</text>`,
  ),
  wear: draw(
    "0 18 320 118",
    "A short bush on a pin that a drill turns, a weight hung from the bush",
    `<path class="solid" d="M14 42H70L82 50H104V74H82L70 82H46L40 104H24L30 82H14Z"/>` +
    `<path class="solid" d="M104 56H262V68H104Z"/>` +
    `<path class="print" d="M160 46H212V78H160Z"/><path class="thin dash" d="M160 56H212M160 68H212"/>` +
    `<path class="thin" d="M186 78V98"/>` +
    `<path class="solid" d="M168 98H204L210 130H162Z"/>` +
    `<path class="thin" d="M128 46A10 18 0 1 0 128 78M123 41 130 46 123 51"/>` +
    `<path class="solid" d="M262 44H276V128H262Z"/><path class="floor" d="M12 128H308"/>` +
    `<text x="14" y="30">drill or motor</text><text x="166" y="38">bush, held still</text>` +
    `<text x="102" y="94">pin turns</text><text x="216" y="118">weight</text>`,
  ),
};

// ---- The page of one experiment ----

const list = (tag, items) => `<${tag}>${items.map((i) => `<li>${i}</li>`).join("")}</${tag}>`;

const field = (name, label, unit, value = "", more = `inputmode="decimal"`) =>
  `<label class="xp-field"><span>${label}</span>` +
  `<input class="input" name="${name}" value="${esc(value)}" autocomplete="off" ${more}>` +
  `<span class="unit">${unit}</span></label>`;

const PROSE = {
  friction: (offer) => ({
    need: [
      `A flat print in ${esc(offer.a)}, about 40 × 40 mm, printed as your parts are, on the face that rubs.`,
      `A flat strip of ${esc(offer.b)}, 200 mm or longer. Or print the strip and slide a flat piece of the other on it.`,
      "A phone with a level, or a ruler and a stack of books.",
    ],
    steps: [
      "Wipe both faces dry. Do not touch them again.",
      "Lay the print on the flat strip. Raise one end slowly, the other resting on the table.",
      "Note the angle, or the height of the raised end, when it starts to slide by itself.",
      "Set it lower. Tap the strip lightly at each angle: note the lowest at which the print goes on sliding steadily.",
      "Do it five times or more, on a fresh place each time.",
    ],
    spoils: [
      "Fingerprints, dust or oil on either face.",
      "Elephant's foot or a brim: trim the edge so the print sits flat.",
      "Raising with a jerk, or a print so tall that it tips.",
      "Always the same place, which polishes itself.",
    ],
  }),
  wear: (offer) => ({
    need: [
      `The real ${esc(offer.b)} pin and a short bush of ${esc(offer.a)} printed as the real one is.`,
      "Kitchen scales, a bag or bucket for the weight, a calliper.",
      "A drill or gear motor that runs at a speed you know, and something to stop the bush turning.",
    ],
    steps: [
      "Run the pin in the bush for a minute, then measure the play with the calliper and note it.",
      "Weigh the weight on the kitchen scales, with its bag and string.",
      "Chuck the pin in the drill, fix the drill level, hang the weight from the bush. Stop the bush from turning with a strip of card or a string.",
      "Run it for some hours. Feel the bush now and then: warm is too fast or too heavy.",
      "Let it cool, clean out the dust, and measure the play again at the same place.",
    ],
    spoils: [
      "The bush turning with the pin: then nothing rubs where you think.",
      "Running it hot: softened plastic flows rather than wears.",
      "Grit or oil, unless the machine will have it too.",
      "Measuring the play at another place or with another grip on the calliper.",
    ],
  }),
};

export function sheetHtml(offer, key, input, rank, entry) {
  const text = PROSE[offer.kind](offer);
  const kept = entry?.[WORDS[offer.kind].readings] ?? {};
  const why = rank === 0 ? "it moves the ranking most" : input?.has_effect ? "it moves the ranking" : "it does not move the ranking now";
  const today = new Date();
  const date = kept.date ?? [today.getFullYear(), today.getMonth() + 1, today.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
  let form;
  if (offer.kind === "friction") {
    const read = kept.read ?? "angle";
    const seg = (value, label) =>
      `<label><input type="radio" name="read" value="${value}"${read === value ? " checked" : ""}><span>${label}</span></label>`;
    const rows = Math.max(5, kept.keeps?.length ?? 0, kept.starts?.length ?? 0);
    const cell = (name, i) =>
      `<td><input class="input" name="${name}" value="${esc(kept[name]?.[i] ?? "")}" inputmode="decimal" ` +
      `aria-label="${name === "starts" ? "Starts by itself" : "Keeps sliding"}, reading ${i + 1}" autocomplete="off"></td>`;
    form =
      `<div class="seg" role="radiogroup" aria-label="How you read the tilt">${seg("angle", "Angle in degrees")}${seg("height", "Height in mm")}</div>` +
      `<div class="strip-length">${field("length", "Strip, pivot to ruler", "mm", kept.length ?? "")}</div>` +
      `<table><thead><tr><th scope="col"></th><th scope="col">Starts by itself</th>` +
      `<th scope="col">Keeps sliding after a tap</th></tr></thead><tbody>` +
      Array.from({ length: rows }, (_, i) => `<tr><th scope="row">${i + 1}</th>${cell("starts", i)}${cell("keeps", i)}</tr>`).join("") +
      `</tbody></table><button type="button" class="btn plain more-rows" data-row>Another reading</button>`;
  } else {
    const list = (v) => (v ?? []).join("  ");
    form =
      field("d", "Pin diameter", "mm", kept.d ?? "") +
      field("length", "Bush length", "mm", kept.length ?? "") +
      field("mass", "Weight hung", "kg", kept.mass === undefined ? "" : Number(kept.mass.toPrecision(3))) +
      field("rpm", "Speed", "rpm", kept.rpm ?? "") +
      field("hours", "Time run", "h", kept.hours ?? "") +
      field("before", "Play before", "mm", list(kept.before), "") +
      field("after", "Play after", "mm", list(kept.after), "") +
      `<p class="quiet small">Several readings of the play may be given, with spaces between.</p>`;
  }
  return (
    `<header><div><h2 id="experiment-title">${WORDS[offer.kind].title}</h2>` +
    `<p class="quiet">${esc(offer.a)} on ${esc(offer.b)}, dry. Why it counts: ${why}.</p></div>` +
    `<div class="tools"><button type="button" class="btn plain" data-print>Print</button>` +
    `<button type="button" class="btn plain" data-close>Close</button></div></header>` +
    DRAWINGS[offer.kind] +
    `<div class="how"><h3>You need</h3>${list("ul", text.need)}<h3>Do this</h3>${list("ol", text.steps)}` +
    `<h3>What spoils it</h3>${list("ul", text.spoils)}</div>` +
    `<form novalidate><h3>Your readings</h3>${form}` +
    `<div class="when">${field("date", "Date", "", date, `type="date"`)}` +
    `${field("temperature", "Room temperature", "°C", kept.temperature ?? "")}</div></form>` +
    `<div class="outcome" aria-live="polite"></div>` +
    `<div class="actions"><button type="button" class="btn primary use" data-use aria-disabled="true">Use it</button>` +
    (entry?.[offer.kind === "friction" ? "mu" : "wear_rate"]
      ? `<button type="button" class="btn plain" data-remove>Go back to the table's value</button>`
      : "") +
    `</div>`
  );
}

/** The readings in the form, as the program takes them. */
export function readingsOf(kind, entries) {
  const out = {};
  for (const [name, value] of entries) {
    const text = String(value).trim();
    if (name === "starts" || name === "keeps") {
      out[name] ??= [];
      if (text) out[name].push(text);
    } else out[name] = text;
  }
  if (kind === "friction" && out.read !== "height") delete out.length;
  return out;
}

export function outcomeHtml(kind, answer) {
  if (!answer.ok) return `<p class="refused">${esc(answer.error)}</p>`;
  const show = kind === "friction" ? (x) => x.toFixed(2) : (x) => x.toExponential(1).replace(".0e", "e");
  const { table } = answer;
  const bars = rangeBars(
    [
      { label: "Table", low: table.low ?? table.nominal, high: table.high ?? table.nominal },
      { label: "Yours", low: answer.low, high: answer.high, nominal: answer.nominal, now: true },
    ],
    { show },
  );
  return (
    `<p class="found">${esc(answer.said)}</p><p class="quiet">${esc(answer.was)}</p>${bars}` +
    (answer.static ? `<p>${esc(answer.static)}</p>` : "") +
    (answer.outside ? `<p class="outside">${esc(answer.outside)}</p>` : "") +
    answer.remarks.map((r) => `<p class="quiet">${esc(r)}</p>`).join("")
  );
}

/** Whether "The results are out of date" no longer holds: a test runs, or they are of this setup again. */
export const overtaken = ({ busy, stale }) => busy === "Testing" || !stale;

/** Open the page of the experiment for the input `key` over `root`. */
export function openExperiment(app, root, report, key) {
  const input = report.inputs.find((i) => i.key === key);
  const offer = input?.experiment;
  if (!offer) return;
  if (root.querySelector(":scope > .experiment")) return;
  const rank = report.inputs.filter((i) => i.has_effect).findIndex((i) => i.key === key);
  const came = document.activeElement;
  const sheet = document.createElement("section");
  sheet.className = "experiment";
  sheet.dataset.metric = ""; // you measure it in millimetres and kilograms (inch.js)
  sheet.tabIndex = -1;
  sheet.setAttribute("aria-labelledby", "experiment-title");
  sheet.innerHTML = `<div class="page">${sheetHtml(offer, key, input, rank, entryOf(app.state.loadcase, offer))}</div>`;
  const beneath = [...root.children];
  for (const el of beneath) el.inert = true;
  root.append(sheet);
  const form = sheet.querySelector("form");
  const outcome = sheet.querySelector(".outcome");
  const use = sheet.querySelector("[data-use]");
  let answer = null;
  let asked = 0;
  let timer = 0;
  let given = false; // the value is in the setup, and only a test is left to do

  const close = () => {
    const here = sheet.contains(document.activeElement);
    clearTimeout(timer);
    for (const off of heard) off();
    sheet.remove();
    for (const el of beneath) el.inert = false;
    if (here) (came?.isConnected ? came : root.querySelector(`[data-experiment="${CSS.escape(key)}"]`))?.focus?.();
  };
  // Once a test runs, or the results are up to date again, what the page says is no longer so and
  // the results under it are what is wanted.
  const settled = () => given && overtaken(app.state) && close();
  const heard = [
    app.on("design", (what) => what?.fresh && close()), app.on("busy", settled), app.on("result", settled),
  ];

  async function evaluate() {
    const turn = ++asked;
    const readings = readingsOf(offer.kind, new FormData(form));
    const given = Object.entries(readings).some(([n, v]) => !["date", "temperature", "read"].includes(n) && v.length);
    if (!given) {
      answer = null;
      outcome.innerHTML = `<p class="quiet hint">The result shows here as you type.</p>`;
    } else {
      let got;
      try {
        got = await post("experiment", { kind: offer.kind, a: offer.a, b: offer.b, readings });
      } catch {
        got = { ok: false, error: "The program behind this page did not answer." };
      }
      if (turn !== asked) return;
      answer = got.ok ? got : null;
      outcome.innerHTML = outcomeHtml(offer.kind, got);
    }
    use.setAttribute("aria-disabled", String(!answer));
  }
  const soon = () => {
    answer = null; // what stands there is no longer of what is typed
    use.setAttribute("aria-disabled", "true");
    clearTimeout(timer);
    timer = setTimeout(evaluate, 250);
  };
  const mode = () => {
    const height = new FormData(form).get("read") === "height";
    sheet.querySelector(".strip-length")?.toggleAttribute("hidden", !height);
  };

  function put(values, label, said) {
    if (app.state.busy) return;
    app.change([{ path: ["pair"], value: withValues(app.state.loadcase.pair, offer, values) }], label);
    given = true;
    sheet.querySelector(".actions").innerHTML =
      `<p>${said} The results are out of date.</p>` +
      `<button type="button" class="btn primary" data-run>Run the test</button>` +
      `<button type="button" class="btn plain" data-close>Close</button>`;
    sheet.querySelector("[data-run]").focus();
    settled(); // the same value again changes nothing
  }

  form.addEventListener("input", () => {
    mode();
    soon();
  });
  form.addEventListener("submit", (e) => e.preventDefault());
  sheet.addEventListener("click", (e) => {
    const at = (selector) => e.target.closest(selector);
    if (at("[data-close]")) close();
    else if (at("[data-use]")) {
      if (answer) put(answer.values, `Use the ${WORDS[offer.kind].value} you found`, "It is in the setup.");
    } else if (at("[data-remove]")) {
      put(null, `Back to the table's ${WORDS[offer.kind].value}`, "The table's value is used again.");
    } else if (at("[data-run]")) {
      close();
      app.run();
    } else if (at("[data-print]")) print(sheet);
    else if (at("[data-row]")) {
      const body = sheet.querySelector("tbody");
      const row = body.lastElementChild.cloneNode(true);
      const n = body.children.length + 1;
      row.firstElementChild.textContent = n;
      for (const box of row.querySelectorAll("input")) {
        box.value = "";
        box.setAttribute("aria-label", box.getAttribute("aria-label").replace(/\d+$/, n));
      }
      body.append(row);
      row.querySelector("input").focus();
    }
  });
  sheet.addEventListener("keydown", (e) => {
    e.stopPropagation(); // the program's keys are not for typing readings
    if (e.key === "Escape") close();
  });
  mode();
  evaluate();
  sheet.focus({ preventScroll: true });
}

/** The page alone on paper, with the readings to fill in by hand. */
function print(sheet) {
  const paper = sheet.cloneNode(true);
  paper.className = "experiment on-paper";
  paper.querySelector("#experiment-title").removeAttribute("id");
  // A copy keeps what the fields were made with, not what was typed since.
  const typed = sheet.querySelectorAll("input");
  paper.querySelectorAll("input").forEach((box, i) => {
    box.setAttribute("value", typed[i].value);
    box.toggleAttribute("checked", typed[i].checked);
    box.removeAttribute("name");
  });
  document.body.append(paper);
  document.body.classList.add("printing-experiment");
  const done = () => {
    paper.remove();
    document.body.classList.remove("printing-experiment");
  };
  addEventListener("afterprint", done, { once: true });
  window.print();
}
