// Clutches and gears: the table of what each gear engages (Set up), the gear a test runs in (beside
// Run test), what is engaged or free (over the model) and a test of every gear (Results).

import { esc, fmt, nice, times } from "./text.js";

const SIZES = [
  ["surfaces", "Faces", "Pairs of faces that rub"], ["od", "Outside", "Outside diameter of the lining, such as 116 mm"],
  ["id", "Inside", "Inside diameter of the lining, such as 92 mm"], ["friction", "Friction", "Friction of the lining at rest"],
  ["force", "Clamp", "Force that clamps the plates, such as 4 kN"], ["pressure_limit", "Takes", "Largest pressure the lining takes, such as 2 MPa"],
];
const ONE_WAY = [["rating", "Rating", "Torque it is rated for, such as 300 N*m"]];
const WAYS = { against_input: "Stops it turning against the motor", with_input: "Stops it turning with the motor" };
const named = (body) => (body === "world" ? "ground" : nice(body));
const gearName = (g) => nice(g).replace(/^./, (c) => c.toUpperCase());

export function mountShift(app) {
  const table = document.querySelector(".shift-pane");
  const every = document.querySelector(".everygear-pane");
  const overlay = document.createElement("div");
  overlay.className = "sh-view";
  document.querySelector(".view").append(overlay);
  const chooser = document.createElement("label");
  chooser.className = "sh-gear";
  document.querySelector(".ribbon .under").prepend(chooser);

  let adding = false; // the form for a new clutch
  let found = null; // {rows, made} of the last test of every gear
  let running = null; // the job under way
  let why = "";

  const setup = () => app.state.loadcase ?? {};
  const clutches = () => Object.entries(app.state.design ? setup().clutch ?? {} : {});
  const gears = () => Object.keys(app.state.design ? setup().shift ?? {} : {});
  const held = (gear) => setup().shift?.[gear] ?? [];
  const current = () => setup().drive?.gear;
  // What a test of every gear rests on: all of the setup but the gear chosen.
  const made = () => JSON.stringify([app.state.design?.main, app.state.params, { ...setup(), drive: { ...setup().drive, gear: null } }]);

  // ---------------------------------------------------------------- the table

  function cell(name, clutch, [key, words, tip]) {
    return `<td><input class="input num" data-set="clutch.${esc(name)}.${key}" value="${esc(clutch[key] ?? "")}"` +
      ` aria-label="${esc(`${words} of ${nice(name)}`)}" data-tip="${tip}"></td>`;
  }

  function form() {
    const bodies = ["world", ...app.state.design.bodies.map((b) => b.name)];
    const options = (chosen) => bodies.map((b) => `<option value="${esc(b)}"${b === chosen ? " selected" : ""}>${esc(named(b))}</option>`).join("");
    return `<form class="sh-add"><label>Name <input class="input" name="name" required pattern="[A-Za-z][A-Za-z0-9_]*" data-tip="One word, such as forward"></label>
      <label>Holds <select class="select" name="b">${options(bodies[1])}</select></label>
      <label>to <select class="select" name="a">${options("world")}</select></label>
      <label>Kind <select class="select" name="type"><option value="friction">Clutch or brake</option><option value="one_way">One-way clutch</option></select></label>
      <button class="btn">Add</button><button type="button" class="btn plain" data-sh="cancel">Cancel</button></form>`;
  }

  function drawTable() {
    if (!app.state.design || (!clutches().length && !adding)) {
      table.innerHTML = "";
      return;
    }
    const focus = document.activeElement?.closest(".shift-pane") ? document.activeElement.dataset.set : null;
    const list = clutches();
    const rows = (entries, sizes, heading) => entries.length ? `<table><thead><tr><th>${heading}</th><th>Between</th>
      ${gears().map((g) => `<th class="sh-tick${g === current() ? " on" : ""}">${esc(gearName(g))}</th>`).join("")}
      ${sizes.map(([, words]) => `<th>${words}</th>`).join("")}<th></th></tr></thead><tbody>${entries.map(([name, c]) => `<tr>
      <th scope="row">${esc(nice(name))}</th><td class="quiet">${esc(named(c.b))} to ${esc(named(c.a))}${
        c.type === "one_way" ? `<select class="select" data-set="clutch.${esc(name)}.stops" aria-label="Which way ${esc(nice(name))} holds">${
          Object.entries(WAYS).map(([v, w]) => `<option value="${v}"${c.stops === v ? " selected" : ""}>${w}</option>`).join("")}</select>` : ""}</td>
      ${gears().map((g) => `<td class="sh-tick${g === current() ? " on" : ""}"><label class="check"><input type="checkbox" data-gear="${esc(g)}" data-clutch="${esc(name)}"${
        held(g).includes(name) ? " checked" : ""} aria-label="${esc(`${nice(name)} engaged in ${gearName(g)}`)}"></label></td>`).join("")}
      ${sizes.map((s) => cell(name, c, s)).join("")}
      <td><button type="button" class="link" data-remove="${esc(name)}">Remove</button></td></tr>`).join("")}</tbody></table>` : "";
    table.innerHTML = `<div class="pane-head"><h2 class="grow">Clutches</h2>
        <button type="button" class="btn plain" data-sh="gear">Add a gear</button>
        <button type="button" class="btn plain" data-sh="add">Add a clutch</button></div>
      <div class="sh-scroll">${adding ? form() : ""}${
        rows(list.filter(([, c]) => c.type !== "one_way"), SIZES, "Friction clutch")}${
        rows(list.filter(([, c]) => c.type === "one_way"), ONE_WAY, "One-way clutch")}
      <p class="quiet">A ticked clutch is engaged in that gear and carries a torque. The others are free and carry none. The heat of a change of gear is not worked out.</p></div>`;
    if (focus) table.querySelector(`[data-set="${CSS.escape(focus)}"]`)?.focus();
  }

  function addGear() {
    const words = ["first", "second", "third", "fourth", "fifth", "sixth", "reverse"];
    const next = words.find((w) => !gears().includes(w)) ?? `gear_${gears().length + 1}`;
    app.setLoadcase(`shift.${next}`, []);
    if (!current()) app.setLoadcase("drive.gear", next);
  }

  table.addEventListener("click", (e) => {
    const remove = e.target.closest("[data-remove]")?.dataset.remove;
    const act = e.target.closest("[data-sh]")?.dataset.sh;
    if (remove) {
      for (const g of gears()) if (held(g).includes(remove)) app.setLoadcase(`shift.${g}`, held(g).filter((n) => n !== remove));
      app.setLoadcase(`clutch.${remove}`, undefined);
      if (!clutches().length) {
        app.setLoadcase("shift", undefined);
        app.setLoadcase("drive.gear", undefined);
      }
    } else if (act === "gear") addGear();
    else if (act) {
      adding = act === "add";
      drawTable();
      table.querySelector("form input")?.focus();
    }
  });
  table.addEventListener("change", (e) => {
    const { set, gear, clutch } = e.target.dataset;
    if (set) app.setLoadcase(set, e.target.value.trim() || undefined);
    if (gear) {
      const rest = held(gear).filter((n) => n !== clutch);
      app.setLoadcase(`shift.${gear}`, e.target.checked ? [...rest, clutch] : rest);
    }
  });
  table.addEventListener("submit", (e) => {
    e.preventDefault();
    const { name, a, b, type } = Object.fromEntries(new FormData(e.target));
    if (setup().clutch?.[name]) return app.say(`There is a clutch called ${name} already`);
    adding = false;
    app.setLoadcase(`clutch.${name}`, type === "one_way" ? { type, a, b, stops: "against_input" } : { a, b });
    if (!gears().length) {
      app.setLoadcase("shift.first", [name]);
      app.setLoadcase("drive.gear", "first");
    }
  });

  // ---------------------------------------------------------------- the gear chosen, and the view

  function drawChosen() {
    chooser.hidden = !gears().length;
    chooser.innerHTML = gears().length ? `<span class="sr">Gear of the test</span><select class="select" data-tip="The gear a test runs in">${
      gears().map((g) => `<option value="${esc(g)}"${g === current() ? " selected" : ""}>${esc(gearName(g))}</option>`).join("")}</select>` : "";
    const on = gears().length && current() ? held(current()) : null;
    overlay.hidden = !on;
    overlay.innerHTML = on ? `<b>${esc(gearName(current()))} gear</b>${clutches().map(([name]) =>
      `<span class="${on.includes(name) ? "engaged" : "free"}">${esc(nice(name))} <i>${on.includes(name) ? "engaged" : "free"}</i></span>`).join("")}` : "";
  }
  chooser.addEventListener("change", (e) => app.setLoadcase("drive.gear", e.target.value));

  // ---------------------------------------------------------------- every gear

  function drawEvery() {
    if (!gears().length) {
      every.innerHTML = "";
      return;
    }
    const old = found && found.made !== made();
    const body = found?.rows.map((r) => `<tr${old ? ' class="quiet"' : ""}>
      <th scope="row"><button type="button" class="link" data-pick="${esc(r.gear)}" data-tip="Choose this gear for the test">${esc(gearName(r.gear))}</button></th>
      <td>${esc(r.engaged.map((n) => nice(n)).join(", "))}</td>
      <td class="num">${r.ratio === null ? "-" : `${fmt(Math.abs(r.ratio))} : 1${r.ratio < 0 ? " reversed" : ""}`}</td>
      <td class="num">${esc(Object.entries(r.torques).map(([n, t]) => `${nice(n)} ${fmt(t)} N·m`).join(", "))}</td>
      <td class="sh-why">${r.why ? `<span class="fails">${esc(r.why)}</span>` : r.first ? `<span class="${r.fails ? "fails" : ""}">${esc(r.first)}</span>` : "Nothing could be ranked"}${
        r.unassessed ? ` <span class="quiet">(${r.unassessed} not assessed)</span>` : ""}</td>
      <td class="num${r.fails ? " fails" : ""}">${r.why ? "-" : times(r.reserve)}</td></tr>`).join("") ?? "";
    every.innerHTML = `<div class="pane-head"><h2 class="grow">Every gear</h2>${old ? '<span class="quiet">Out of date</span>' : ""}
        <button type="button" class="btn plain" data-sh="${running ? "stop" : "run"}">${running ? "Stop" : "Test every gear"}</button></div>
      <div class="sh-scroll">${why ? `<p class="fails">${esc(why)}</p>` : ""}${running ? `<p role="status">Testing each of the ${gears().length} gears in turn</p>` : ""}${
        body ? `<table><thead><tr><th>Gear</th><th>Engaged</th><th>Ratio</th><th>Torque held</th><th>Fails first</th><th>Reserve</th></tr></thead><tbody>${body}</tbody></table>`
          : running ? "" : '<p class="quiet">Each gear is tested with the same setup: its ratio, what fails first in it and by how much.</p>'}</div>`;
  }

  async function run() {
    if (running || !gears().length) return;
    const job = (running = crypto.randomUUID());
    const of = made();
    why = "";
    drawEvery();
    const watch = setInterval(async () => {
      const told = await app.gearsProgress(job).catch(() => null);
      const at = every.querySelector("[role=status]");
      if (running === job && at && told?.words) at.textContent = told.words;
    }, 1500);
    try {
      const { rows } = await app.testGears(job);
      if (running === job) found = { rows, made: of };
    } catch (error) {
      if (running === job) why = error.stopped ? "The test was stopped." : [error.message, ...(error.problems ?? [])].join(" ");
    }
    clearInterval(watch);
    if (running === job) running = null;
    drawEvery();
  }

  every.addEventListener("click", (e) => {
    const pick = e.target.closest("[data-pick]")?.dataset.pick;
    const act = e.target.closest("[data-sh]")?.dataset.sh;
    if (pick) app.setLoadcase("drive.gear", pick);
    else if (act === "run") run();
    else if (act === "stop") {
      app.stopGears(running);
      running = null;
      why = "The test was stopped.";
      drawEvery();
    }
  });

  // ----------------------------------------------------------------

  const draw = () => {
    drawTable();
    drawChosen();
    drawEvery();
  };
  app.on("loadcase", draw);
  app.on("design", () => {
    found = null;
    running = null;
    adding = false;
    why = "";
    draw();
  });

  app.provide("clutches", () => {
    if (!clutches().length) adding = true;
    drawTable();
    app.layout.open("shift");
    table.querySelector("form input, input")?.focus();
  });
  app.provide("everygear", () => {
    app.layout.open("everygear");
    run();
  });
  draw();
}
