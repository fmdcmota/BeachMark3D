// Standard parts, materials of one's own and the printer's gauge.

import { post } from "./api.js";
import { getPath, joinPath, parseQuantity, splitPath } from "./setup-fields.js";
import { cap, esc, nice } from "./text.js";

let parts = [];

// ---------------------------------------------------------------- where a value came from

/** What to say of a value that the parts table or the printer's gauge gave, or null. */
export function fromTable(state, path) {
  const [table, name, key] = splitPath(path);
  if (key === "print_loss" && state.loadcase?.printer && getPath(state.loadcase, path) === undefined) {
    return { from: "design", words: "From your printer's gauge, where a side is printed" };
  }
  if (table !== "joint" && table !== "part") return null;
  const held = state.loadcase?.[table]?.[name];
  const part = held?.standard && parts.find((p) => p.name === held.standard);
  if (!part) return null;
  const value = part.fits[table === "part" ? "shaft" : held.type]?.[key];
  if (value === undefined || value !== held[key]) return null;
  return { from: "design", words: `From the parts table: ${part.name}. ${part.source}` };
}

// ---------------------------------------------------------------- putting a part in

/** The joints and parts that can take `part`: [{path, type, label}]. */
export function places(part, state) {
  const out = [];
  for (const joint of state.design?.joints ?? []) {
    for (const type of Object.keys(part.fits)) {
      if (state.schema?.interfaces?.[type]?.joints?.includes(joint.kind)) {
        out.push({ path: ["joint", joint.name], type, label: cap(nice(joint.name)) });
        break;
      }
    }
  }
  if (part.fits.shaft) {
    for (const [name, t] of Object.entries(state.loadcase?.part ?? {})) {
      if (t.type === "shaft") out.push({ path: ["part", name], type: "shaft", label: `${cap(nice(name))}, shaft` });
    }
  }
  return out;
}

/** The table of a joint or part once `part` is in it. What it held and still means something stays. */
export function withPart(held, part, type, spec) {
  if (type === "shaft") return { ...held, ...part.fits.shaft, standard: part.name };
  const known = new Set([...Object.keys(spec?.dims ?? {}), ...Object.keys(spec?.options ?? {}), ...(spec?.roles ?? [])]);
  const kept = Object.entries(held ?? {}).filter(([k]) => known.has(k));
  return { type, ...Object.fromEntries(kept), ...part.fits[type], standard: part.name };
}

// ---------------------------------------------------------------- the printer

/** The loss that the gauge showed. `over` are the holes' extra sizes in mm; `turned` is the
 *  smallest hole that turned freely and `held` the largest that did not, by number from 0, or -1
 *  for none. Returns {value, low, high} as the setup writes them, or a sentence saying why not. */
export function lossFrom(over, turned, held) {
  if (turned < 0) return "No hole turned freely, so the gauge cannot say. Print it again, or look at the printer.";
  if (held >= turned) return "The largest hole that held must be smaller than the smallest that turned.";
  const high = over[turned];
  const low = held < 0 ? 0.01 : over[held];
  const round = (x) => `${Number(x.toFixed(3))} mm`;
  return { value: round(held < 0 ? high / 2 : (low + high) / 2), low: round(low), high: round(high) };
}

// ---------------------------------------------------------------- kept on this computer

async function kept(name) {
  const reply = await post("kept", { name });
  return reply.value ?? null;
}
const keep = (name, value) => post("kept", { name, value });

const KINDS = [["bearing", "Bearings"], ["screw", "Screws"], ["pin", "Dowel pins"], ["bush", "Bushes"], ["shaft", "Round bar"]];
const OWN = [
  ["density", "Density", "kg/m3"], ["E", "Stiffness E", "GPa"], ["yield_strength", "Yield strength", "MPa"],
  ["ultimate", "Breaking strength", "MPa"], ["fatigue_1e6", "Fatigue at a million cycles", "MPa"],
  ["layer_ratio", "Strength across layers", ""], ["max_temp", "Highest temperature", "degC"],
  ["pressure_limit", "Bearing pressure", "MPa"], ["speed_limit", "Rubbing speed", "m/s"], ["pv_limit", "PV limit", "MPa m/s"],
];

const linked = (text) => esc(text).replace(/https?:\/\/[^\s,]+/g,
  (url) => `<a href="${url}" target="_blank" rel="noreferrer">${new URL(url).hostname.replace(/^www\./, "")}</a>`);

const hoursSaid = (h) => (h === null || h > 1e6 ? "over a million" : Math.round(h).toLocaleString("en-GB"));

function dialog(label, html) {
  const box = document.createElement("dialog");
  box.className = "lib-dialog";
  box.dataset.metric = ""; // makers' data and what is typed here are metric (inch.js)
  box.setAttribute("aria-label", label);
  box.innerHTML = `<div class="pane-head"><h2 class="grow">${label}</h2></div>${html}
    <form method="dialog"><button class="btn primary">Done</button></form>`;
  document.body.append(box);
  return box;
}

export function mountLibrary(app) {
  let own = [];
  let printer = null;

  const loaded = (async () => {
    parts = (await post("parts_table", {})).parts ?? [];
    own = (await kept("materials")) ?? [];
    printer = await kept("printer");
    takeIn();
  })().catch(() => {});

  /** The materials of one's own, and those a setup brings, stand in every list of materials; the
   *  printer's reading goes into a setup that has none. */
  function takeIn() {
    const { schema, loadcase } = app.state;
    if (schema?.materials) {
      for (const m of [...(loadcase?.material ?? []), ...own]) {
        if (schema.materials.some((x) => x.name === m.name)) continue;
        const base = schema.materials.find((x) => x.name === m.copy_of);
        const typed = parseQuantity(m.density?.value ?? m.density ?? "", "kg/m3");
        schema.materials.push({ name: m.name, family: base?.family ?? "polymer",
          density: typed.kind === "number" ? typed.number : (base?.density ?? null) });
      }
    }
    if (printer && app.state.design && loadcase && !loadcase.printer) {
      loadcase.printer = structuredClone(printer);
      if (app.state.draft) app.state.draft.printer = structuredClone(printer);
      app.emit("loadcase");
    }
  }
  app.on("design", () => loaded.then(takeIn));

  // ------------------------------------------------------------ standard parts

  let table = null;

  function standardParts() {
    if (!table) table = partsDialog();
    table.open();
  }

  function partsDialog() {
    const box = dialog("Standard parts", `
      <div class="lib-bar">
        <label>Kind <select class="select" data-f="kind">${KINDS.map(([v, w]) => `<option value="${v}">${w}</option>`).join("")}</select></label>
        <label>For <select class="select" data-f="at"></select></label>
        <label>Find <input class="input" data-f="find" autocomplete="off" spellcheck="false"></label>
      </div>
      <div class="lib-bar" data-search>
        <label>Which last <input class="input lib-num" data-f="hours" inputmode="numeric"> h here?</label>
        <label class="check"><input type="checkbox" data-f="bore" checked><span data-bore></span></label>
        <button type="button" class="btn" data-try>Try them all</button>
      </div>
      <p class="lib-said" role="status"></p>
      <div class="lib-scroll"></div>
      <p class="lib-note"></p>`);
    const q = (s) => box.querySelector(s);
    const [scroll, said, at, kind] = [q(".lib-scroll"), q(".lib-said"), q('[data-f="at"]'), q('[data-f="kind"]')];
    let found = null; // the answer of the last search

    const targets = () => {
      const seen = new Map();
      for (const part of parts.filter((p) => p.kind === kind.value)) {
        for (const p of places(part, app.state)) seen.set(joinPath(p.path), p.label);
      }
      return seen;
    };
    const chosenJoint = () => {
      const [t, name] = at.value ? splitPath(at.value) : [];
      return t === "joint" ? app.state.design?.joints.find((j) => j.name === name) : null;
    };
    const boreOf = () => {
      const joint = chosenJoint();
      if (!joint) return null;
      const typed = parseQuantity(app.state.loadcase?.joint?.[joint.name]?.d ?? "", "mm");
      return typed.kind === "number" ? typed.number : (joint.measured?.d ?? null);
    };

    function fillTargets() {
      const seen = targets();
      const chosen = app.state.selected;
      const was = at.value;
      at.innerHTML = [...seen].map(([v, w]) => `<option value="${esc(v)}">${esc(w)}</option>`).join("")
        || `<option value="">No joint takes these</option>`;
      const picked = chosen?.kind === "joint" ? joinPath(["joint", chosen.name]) : chosen?.kind === "body" ? joinPath(["part", chosen.name]) : "";
      at.value = seen.has(picked) ? picked : seen.has(was) ? was : (seen.keys().next().value ?? "");
    }

    function draw() {
      const list = parts.filter((p) => p.kind === kind.value);
      const words = q('[data-f="find"]').value.trim().toLowerCase();
      const searching = kind.value === "bearing" && chosenJoint();
      q("[data-search]").hidden = !searching;
      const bore = boreOf();
      q("[data-bore]").textContent = bore ? `Only bores of ${Number(bore.toFixed(2))} mm` : "Any bore";
      q('[data-f="bore"]').disabled = !bore;
      const fits = (p) => places(p, app.state).find((x) => joinPath(x.path) === at.value);
      const button = (p) => (fits(p) ? `<button type="button" class="btn plain" data-use="${esc(p.name)}">Use</button>` : "");
      const shown = list.filter((p) => !words || `${p.name} ${p.what}`.toLowerCase().includes(words));
      if (found && searching) {
        const rows = found.rows.map((r) => {
          const why = r.lasts ? "" : r.fast ? "turns too fast for grease" : r.static !== null && r.static < 1 ? "dented by the largest load" : "wears out sooner";
          const part = list.find((p) => p.name === r.name);
          return `<tr class="${r.lasts ? "" : "lib-not"}"><th scope="row">${esc(r.name)}</th><td>${r.d} \u00d7 ${r.outside} \u00d7 ${r.width}</td>
            <td>${hoursSaid(r.hours)} h</td><td>${r.static === null || r.static > 100 ? ">100" : r.static.toFixed(1)}</td><td>${esc(why)}</td><td>${button(part)}</td></tr>`;
        }).join("");
        scroll.innerHTML = `<table class="lib-table"><thead><tr><th>Bearing</th><th>Sizes, mm</th><th>L10 life</th><th>Static</th><th></th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
      } else {
        scroll.innerHTML = `<table class="lib-table"><tbody>${shown.map((p) =>
          `<tr><th scope="row">${esc(p.name)}</th><td class="lib-what">${esc(p.what)}</td><td>${button(p)}</td></tr>`).join("")}</tbody></table>`;
      }
      q(".lib-note").innerHTML = `${linked(list[0]?.source ?? "")}. ${searching && found
        ? "Nine bearings in ten reach the L10 life, under the loads of the present setup at typical values. Static is the rating over the largest load."
        : "Sizes are written into the setup, so that it gives the same answer anywhere."}`;
    }

    const fresh = () => {
      found = null;
      said.textContent = "";
      draw();
    };
    box.addEventListener("change", (event) => {
      const f = event.target.dataset.f;
      if (f === "kind") fillTargets();
      if (f && f !== "find" && f !== "hours") fresh();
    });
    box.addEventListener("input", (event) => event.target.dataset.f === "find" && draw());
    box.addEventListener("click", async (event) => {
      const use = event.target.closest("[data-use]")?.dataset.use;
      if (use) {
        const part = parts.find((p) => p.name === use);
        const place = places(part, app.state).find((x) => joinPath(x.path) === at.value);
        const held = getPath(app.state.loadcase, joinPath(place.path));
        const value = withPart(held, part, place.type, app.state.schema.interfaces?.[place.type]);
        app.change([{ path: place.path, value }], `${part.name} at ${nice(place.path[1])}`, joinPath(place.path));
        said.textContent = `${part.name} is in ${place.label}. Undo takes it out again.`;
      }
      if (event.target.closest("[data-try]")) {
        const hours = Number(q('[data-f="hours"]').value);
        if (!(hours > 0)) return void (said.textContent = "Give the hours as a number.");
        const bore = q('[data-f="bore"]').checked ? boreOf() : null;
        said.textContent = "Working out the loads\u2026";
        event.target.disabled = true;
        const answer = await app.partsSearch(chosenJoint().name, hours, bore).catch((error) => ({ ok: false, error: error.message, problems: error.problems }));
        event.target.disabled = false;
        if (answer.ok === false) {
          said.textContent = [answer.error, ...(answer.problems ?? []).slice(0, 2)].join(" ");
          return;
        }
        found = answer.rows.length ? answer : null;
        const last = answer.rows.filter((r) => r.lasts).length;
        said.textContent = answer.why || `${last} of ${answer.rows.length} last ${hours} h here. The smallest comes first.`;
        draw();
      }
    });

    return {
      async open() {
        await loaded;
        fillTargets();
        const life = parseQuantity(app.state.loadcase?.duty?.life ?? "", "h");
        q('[data-f="hours"]').value = life.kind === "number" ? life.number : 1000;
        found = null;
        said.textContent = "";
        draw();
        box.showModal();
      },
    };
  }

  // ------------------------------------------------------------ materials

  let materials = null;

  function materialsDialog() {
    const box = dialog("Materials library", `
      <div class="lib-bar"><label>Material <select class="select" data-f="name"></select></label>
        <button type="button" class="btn" data-copy>Make my own from this</button>
        <button type="button" class="btn plain" data-delete>Delete</button></div>
      <p class="lib-said" role="status"></p>
      <div class="lib-scroll"></div>`);
    const q = (s) => box.querySelector(s);
    const [scroll, said, pick] = [q(".lib-scroll"), q(".lib-said"), q('[data-f="name"]')];
    let list = [];
    let copying = null;

    async function read(name) {
      const answer = await post("materials", { own: [...own, ...(app.state.loadcase?.material ?? []).filter((m) => !own.some((o) => o.name === m.name))] });
      list = answer.materials ?? [];
      pick.innerHTML = list.map((m) => `<option value="${esc(m.name)}">${esc(cap(m.name))}${m.own ? " (yours)" : ""}</option>`).join("");
      pick.value = list.some((m) => m.name === name) ? name : (list[0]?.name ?? "");
      draw();
    }

    function draw() {
      const m = list.find((x) => x.name === pick.value);
      if (!m) return;
      q("[data-copy]").hidden = Boolean(copying) || m.own;
      q("[data-delete]").hidden = Boolean(copying) || !own.some((o) => o.name === m.name);
      if (copying) return form(list.find((x) => x.name === copying));
      const row = (p) => `<tr><th scope="row">${esc(p.label)}</th><td class="lib-value">${p.value} ${esc(p.unit)}</td>
        <td>${p.low} to ${p.high}</td><td class="lib-source">${linked(p.source)}</td></tr>`;
      scroll.innerHTML = `<p class="lib-kind">${{ metal: "Metal", wood: "Wood" }[m.kind] ?? "Plastic"}, ${m.printed ? "values of printed pieces" : "not printed"}</p>
        <table class="lib-table"><thead><tr><th>Property</th><th>Value</th><th>Likely range</th><th>Source</th></tr></thead>
        <tbody>${[...m.props, ...m.pairs].map(row).join("")}</tbody></table>`;
    }

    function form(base) {
      const has = Object.fromEntries(base.props.map((p) => [p.key, p.value]));
      scroll.innerHTML = `<form class="lib-form" novalidate>
        <p>A copy of ${esc(base.name)}. Type only what you know from your own sheet or test; the rest stays as ${esc(base.name)} has it.</p>
        <label>Name <input class="input" data-own="name" maxlength="40" autocomplete="off"></label>
        <label>The parts are <select class="select" data-made><option value="">Choose</option>
          <option value="printed">Printed</option><option value="moulded">Moulded or machined</option></select></label>
        <p data-warn hidden>Give figures measured on printed pieces. A data sheet for moulded pieces overstates a print.</p>
        ${OWN.map(([key, label, unit]) => `<label>${label}${unit ? `, ${unit}` : ""}
          <input class="input lib-num" data-own="${key}" inputmode="decimal" placeholder="${has[key] ?? "not known"}"></label>`).join("")}
        <div><button type="submit" class="btn">Save it</button> <button type="button" class="btn plain" data-cancel>Cancel</button></div></form>`;
    }

    async function save() {
      const form = q(".lib-form");
      const value = (key) => form.querySelector(`[data-own="${key}"]`).value.trim();
      const made = form.querySelector("[data-made]").value;
      if (!value("name")) return void (said.textContent = "Give it a name.");
      if (!made) return void (said.textContent = "Say whether the parts are printed.");
      const entry = { name: value("name"), copy_of: copying, printed: made === "printed" };
      for (const [key, label, unit] of OWN) {
        if (!value(key)) continue;
        const read = parseQuantity(value(key), unit);
        if (read.kind !== "number" || !(read.number > 0)) return void (said.textContent = `${label}: give a number above zero.`);
        entry[key] = unit ? `${read.number} ${unit}` : String(read.number);
      }
      const next = [...own.filter((o) => o.name !== entry.name), entry];
      const answer = await post("materials", { own: next });
      if (answer.problems?.length || answer.ok === false) return void (said.textContent = answer.problems?.[0] ?? answer.error);
      own = next;
      copying = null;
      const reply = await keep("materials", own);
      takeIn();
      said.textContent = reply.kept ? "Kept on this computer. A setup that uses it carries it along." : "It could not be kept on this computer.";
      app.emit("loadcase");
      await read(entry.name);
    }

    box.addEventListener("submit", (event) => {
      if (event.target.matches(".lib-form")) {
        event.preventDefault();
        save();
      }
    });
    box.addEventListener("change", (event) => {
      if (event.target === pick) {
        copying = null;
        said.textContent = "";
        draw();
      }
      if (event.target.matches("[data-made]")) q("[data-warn]").hidden = event.target.value !== "printed";
    });
    box.addEventListener("click", async (event) => {
      if (event.target.closest("[data-copy]")) {
        copying = pick.value;
        draw();
      }
      if (event.target.closest("[data-cancel]")) {
        copying = null;
        draw();
      }
      if (event.target.closest("[data-delete]")) {
        const gone = pick.value;
        own = own.filter((o) => o.name !== gone);
        await keep("materials", own);
        const all = app.state.schema?.materials;
        if (all) app.state.schema.materials = all.filter((m) => m.name !== gone);
        takeIn(); // a setup that names it keeps its own copy
        said.textContent = `${gone} is gone from this computer.`;
        await read();
      }
    });

    return {
      async open() {
        await loaded;
        copying = null;
        said.textContent = "";
        const body = app.state.selected?.kind === "body" && app.state.design?.bodies.find((b) => b.name === app.state.selected.name);
        await read(body?.material);
        box.showModal();
      },
    };
  }

  // ------------------------------------------------------------ the printer's gauge

  let gauge = null;

  async function printerFit() {
    await loaded;
    gauge ??= gaugeDialog();
    gauge.open();
  }

  function gaugeDialog() {
    const over = [0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5];
    const holes = (none) => `<option value="-1">${none}</option>${over.map((o, i) => `<option value="${i}">${i + 1}: ${o} mm over</option>`).join("")}`;
    const box = dialog("Your printer's fit", `
      <div class="lib-scroll lib-form">
        <p>Print the gauge flat, as it comes, with the settings you print joints with. It has seven holes, from
          0.05 to 0.5 mm wider than 8 mm, the narrowest at the pointed end, and one 8 mm pin. Let it cool,
          then try the pin in each hole by hand.</p>
        <div><button type="button" class="btn" data-stl>Save the gauge as STL</button></div>
        <label>Pin used <select class="select" data-f="side">
          <option value="both_sides">The printed pin, for printed on printed</option>
          <option value="one_side">An 8 mm metal rod or drill, for metal in a printed hole</option></select></label>
        <label>Smallest hole it turned in freely <select class="select" data-f="turned">${holes("None did")}</select></label>
        <label>Largest hole that held it <select class="select" data-f="held">${holes("None did")}</select></label>
        <p data-result></p>
        <div><button type="button" class="btn" data-use>Use this</button> <button type="button" class="btn plain" data-forget>Forget my printer</button></div>
        <p data-now class="quiet"></p>
      </div>
      <p class="lib-said" role="status"></p>`);
    const q = (s) => box.querySelector(s);
    const said = q(".lib-said");
    const reading = () => lossFrom(over, Number(q('[data-f="turned"]').value), Number(q('[data-f="held"]').value));
    const WORDS = { one_side: "metal in a printed hole", both_sides: "printed on printed" };

    function draw() {
      const loss = reading();
      q("[data-result]").textContent = typeof loss === "string" ? loss : `Your printer takes ${loss.value} from a drawn clearance, likely ${loss.low} to ${loss.high}.`;
      q("[data-use]").disabled = typeof loss === "string";
      const now = Object.entries(printer ?? {}).map(([side, v]) => `${WORDS[side]}: ${v.value}`);
      q("[data-now]").textContent = now.length ? `In use now, ${now.join("; ")}.` : "Until then the program assumes 0.15 mm a printed side or so, with a wide range.";
      q("[data-forget]").hidden = !now.length;
    }

    async function hold(next, words) {
      printer = next;
      const reply = await keep("printer", printer);
      if (app.state.design && app.state.loadcase) app.setLoadcase("printer", printer ? structuredClone(printer) : undefined);
      said.textContent = reply.kept ? words : `${words} It could not be kept on this computer.`;
      draw();
    }

    box.addEventListener("change", draw);
    box.addEventListener("click", async (event) => {
      if (event.target.closest("[data-stl]")) {
        const file = await post("gauge", {});
        if (file.ok === false) return void (said.textContent = file.error);
        const bytes = Uint8Array.from(atob(file.data), (c) => c.charCodeAt(0));
        const link = Object.assign(document.createElement("a"), {
          href: URL.createObjectURL(new Blob([bytes], { type: "model/stl" })), download: file.name,
        });
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 5000);
        said.textContent = `Saved ${file.name}`;
      }
      if (event.target.closest("[data-use]")) {
        hold({ ...printer, [q('[data-f="side"]').value]: reading() }, "Every fit now uses it. Run the test again to see.");
      }
      if (event.target.closest("[data-forget]")) hold(null, "Forgotten. The usual figures are assumed again.");
    });

    return {
      open() {
        said.textContent = "";
        draw();
        box.showModal();
      },
    };
  }

  app.provide("stdparts", standardParts);
  app.provide("printerfit", printerFit);
  app.provide("library", () => (materials ??= materialsDialog()).open());
}
