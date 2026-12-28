// The buttons of commands. A button anywhere on the page with data-do="<command>" does that command
// and shows whether it is on or grey; its tip comes from the table.

import { command } from "./commands.js";
import { icon } from "./icons.js";
import { large } from "./icons-large.js";
import { openMenu } from "./menus.js";
import { esc } from "./text.js";

export const CARET = '<svg class="caret" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5"/></svg>';

const state = (app, id) => ({
  hidden: !app.has(id),
  "aria-disabled": app.can(id) ? null : "true",
  "aria-pressed": app.switches(id) ? String(app.isOn(id)) : null,
  "aria-haspopup": app.opens(id) ? "menu" : null,
});

const written = (attributes) => Object.entries(attributes).map(([name, value]) =>
  (value === null || value === false ? "" : value === true ? ` ${name}` : ` ${name}="${value}"`)).join("");

/** The button of a command as HTML: "large" with the word under it, "small" with the word beside
 *  it, or "bare" with the icon alone. `word` says something else than the table does. */
export function button(app, id, size = "small", word = command(id).word) {
  const { name, icon: drawing } = command(id);
  const words = esc(word);
  const caret = app.opens(id) ? CARET : "";
  const cut = size === "large" && word.length > 9 ? words.replace(/ (?=[^ ]*$)/, " <br>") : words;
  const inside = size === "large" ? `${large(drawing)}<span class="words">${cut}${caret}</span>`
    : `${icon(drawing)}${size === "bare" ? "" : `<span class="words">${words}</span>`}${caret}`;
  return `<button type="button" class="cmd ${size}" data-do="${id}" aria-label="${esc(name)}"${
    written(state(app, id))}>${inside}</button>`;
}

export function mountButtons(app) {
  /** Set what every button of a command shows now. Those that a pane draws again are right as they come. */
  const refresh = () => {
    for (const el of document.querySelectorAll("[data-do]")) {
      for (const [name, value] of Object.entries(state(app, el.dataset.do))) {
        if (name === "hidden") el.hidden = value;
        else if (value === null) el.removeAttribute(name);
        else if (el.getAttribute(name) !== value) el.setAttribute(name, value);
      }
    }
  };
  app.on("commands", refresh);
  addEventListener("click", (e) => {
    const el = e.target.closest?.("[data-do]");
    // The second click of a double click does not take back what the first one did.
    if (el && e.detail < 2) app.do(el.dataset.do, { at: el });
  });
  refresh();
}

/** Where the menu of a command opens that was not asked for with a button: its own button if it can
 *  be seen, else over the model. */
export function openItems(id, items, at) {
  const own = [...document.querySelectorAll(`[data-do="${id}"]`)].find((el) => el.checkVisibility());
  const view = document.querySelector(".view").getBoundingClientRect();
  openMenu(at ?? own ?? { x: view.left + view.width / 2 - 110, y: view.top + 64 }, items);
}
