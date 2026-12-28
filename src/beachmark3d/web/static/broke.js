// It broke: what broke, how and when, and what the test has to say to it. A panel beside the model.
// No input is ever picked out as the one to blame.

import { joinPath } from "./setup-fields.js";
import { esc } from "./text.js";

export const HOWS = [
  ["worn", "Worn"], ["cracked", "Cracked"], ["snapped", "Snapped at once"], ["bent", "Bent"],
  ["softened", "Softened"], ["loose", "Came loose"], ["jammed", "Jammed"],
];

/** Hours of running from what was typed: hours, or weeks or days at so many hours a day. */
export function hours(count, unit, aDay) {
  const n = Number(count);
  const day = Number(aDay);
  if (!(n > 0)) return null;
  if (unit === "h") return n;
  if (!(day > 0 && day <= 24)) return null;
  return n * (unit === "weeks" ? 7 : 1) * day;
}

export function page(found) {
  const rows = found.rows.map((row) =>
    `<tr><th scope="row">${esc(row.label)}<span>${esc(row.note)}</span></th>` +
    `<td>${esc(row.need)}<span>${esc(row.times)}</span></td>` +
    `<td>${esc(row.now)}<span>${esc(row.range)}</span></td></tr>`).join("");
  const unlooked = `<h3>What the test does not look at here</h3><ul>${
    found.unlooked.map((text) => `<li>${esc(text)}</li>`).join("")}</ul>`;
  const needed = rows
    ? `<h3>What each thing would have to be, alone</h3><table class="jam-table broke-table"><thead><tr><th></th><th>Would have to be</th><th>Now</th></tr></thead><tbody>${rows}</tbody></table>`
    : "";
  const take = found.take
    ? `<p><button type="button" class="btn" data-take>${esc(found.take.label)}</button></p>` +
      `<p class="jam-note">${esc(found.take.warning)} Undo takes it back.</p>`
    : "";
  return `<h3>Did the test see it coming?</h3><p class="jam-answer">${esc(found.answer)}</p>` +
    (found.seen ? needed + take + unlooked : unlooked + needed + take);
}

const panels = new WeakMap();

function make(app) {
  const box = document.createElement("dialog");
  box.className = "jam-panel";
  box.setAttribute("aria-label", "It broke");
  box.innerHTML = `<div class="pane-head"><h2 class="grow">It broke</h2>
      <button type="button" class="btn plain" data-close>Close</button></div>
    <form class="broke-form">
      <label>What <select class="select" name="where"></select></label>
      <label>How <select class="select" name="how">${HOWS.map(([v, w]) => `<option value="${v}">${w}</option>`).join("")}</select></label>
      <label>After <input class="input" name="count" type="number" min="0" step="any" required></label>
      <label>&nbsp;<select class="select" name="unit" aria-label="Hours, days or weeks">
        <option value="h">hours of running</option><option value="days">days</option><option value="weeks">weeks</option></select></label>
      <label class="broke-day" hidden>Hours a day <input class="input" name="day" type="number" min="0" max="24" step="any" value="3"></label>
      <button type="submit" class="btn primary">Look at it</button>
    </form>
    <div class="scroll jam-body" tabindex="-1" aria-live="polite"></div>`;
  document.body.append(box);
  const [form, body] = [box.querySelector("form"), box.querySelector(".jam-body")];
  let found = null;
  let turn = 0;

  const say = (text) => (body.innerHTML = `<p class="jam-note">${esc(text)}</p>`);
  const places = async () => {
    const answer = await app.whatif("broke_places").catch((error) => ({ ok: false, error: error.message }));
    if (!answer.places) return say(answer.error);
    form.where.innerHTML = answer.places.map((p) => `<option value="${esc(p.name)}">${esc(p.label)}</option>`).join("");
    const chosen = app.state.selected;
    const name = chosen?.kind === "mode" ? chosen.name.slice(0, chosen.name.lastIndexOf(".")) : chosen?.name;
    if (answer.places.some((p) => p.name === name)) form.where.value = name;
  };
  form.unit.addEventListener("change", () => (box.querySelector(".broke-day").hidden = form.unit.value === "h"));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const low = hours(form.count.value, form.unit.value, form.day.value);
    if (low === null) return say("Say how long it had run, and for days or weeks how many hours a day.");
    const mine = ++turn;
    found = null;
    say("Trying it on a thousand samples. This can take a minute.");
    const answer = await app.whatif("broke", { where: form.where.value, how: form.how.value, low })
      .catch((error) => ({ ok: false, error: error.message }));
    if (mine !== turn) return;
    found = answer.broke ?? null;
    if (found) body.innerHTML = page(found);
    else say([answer.error, ...(answer.problems ?? [])].join(" "));
  });
  app.on("design", () => box.close());
  box.addEventListener("keydown", (event) => event.key === "Escape" && box.close());
  box.addEventListener("click", (event) => {
    if (event.target.closest("[data-close]")) return box.close();
    const button = event.target.closest("[data-take]");
    if (button && found?.take) {
      app.setLoadcase(joinPath(found.take.path), found.take.value);
      button.disabled = true;
      button.textContent = "Taken. Run the test to see what follows";
    }
  });
  return {
    open() {
      if (!box.open) {
        for (const other of document.querySelectorAll("dialog.jam-panel[open]")) other.close();
        box.show();
        places();
      }
      form.where.focus();
    },
  };
}

/** Put the command in the program's table of what it can do. */
export function provide(app) {
  app.provide("broke", () => {
    if (!panels.has(app)) panels.set(app, make(app));
    panels.get(app).open();
  });
}
