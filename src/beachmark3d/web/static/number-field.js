// How every number field behaves, in the setup and in the model list: nothing is used while
// typing, the arrows step, Escape puts back, and what cannot be read is never stored.

import { parseQuantity, stepped } from "./setup-fields.js";
import { esc } from "./text.js";

/** What is wrong with the text of a field, as a sentence, or "". */
const fault = (el) => {
  const read = parseQuantity(el.value, el.dataset.unit);
  return read.kind === "bad" ? read.message : "";
};

/**
 * Look after the `input[data-number]` under `root`. `commit(el)` stores a readable value and
 * draws; `draw` draws the panel again.
 */
export function numberFields(root, commit, draw) {
  const refused = new Map(); // id -> what was not used, until the field is used again
  let start = ""; // the focused field's value on arrival, for Escape

  const mark = (el, words) => {
    if (words) el.setAttribute("aria-invalid", "true");
    else el.removeAttribute("aria-invalid");
    const line = document.getElementById(`${el.id}-said`);
    if (line) line.textContent = words;
  };

  function use(el) {
    const words = fault(el);
    mark(el, words);
    if (words) return false;
    commit(el);
    // The focused field is not drawn over, so it is given the value as it was taken.
    if (document.activeElement === el) el.value = el.dataset.full ?? el.getAttribute("value");
    return true;
  }

  const ours = (event) => event.target.matches?.("input[data-number]") && event.target;
  root.addEventListener("change", (event) => {
    const el = ours(event);
    if (el) use(el);
  });
  root.addEventListener("input", (event) => {
    const el = ours(event);
    if (el) mark(el, fault(el));
  });
  root.addEventListener("focusin", (event) => {
    const el = ours(event);
    if (!el) return;
    if (refused.delete(el.id)) {
      mark(el, "");
      draw();
    }
    if (el.dataset.full !== undefined) el.value = el.dataset.full;
    start = el.value;
    el.select();
  });
  // A click would take the selection away again as the button comes up.
  root.addEventListener("mousedown", (event) => {
    const el = ours(event);
    if (!el || document.activeElement === el) return;
    event.preventDefault();
    el.focus();
  });
  root.addEventListener("focusout", (event) => {
    const el = ours(event);
    if (!el) return;
    const words = fault(el);
    if (words) {
      refused.set(el.id, `'${el.value.trim()}' not used: ${words.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase())}`);
      el.value = el.getAttribute("value");
      draw();
    } else if (el.value === el.dataset.full) el.value = el.getAttribute("value");
  });
  root.addEventListener("keydown", (event) => {
    const el = ours(event);
    if (!el) return;
    const by = { ArrowUp: 1, ArrowDown: -1 }[event.key];
    if (by) {
      const times = event.shiftKey ? 10 : event.altKey ? 0.1 : 1;
      const next = stepped(el.value, el.dataset.unit, by * times, Number(el.dataset.step) || undefined);
      if (next !== el.value) {
        el.value = next;
        use(el);
        el.select();
      }
    } else if (event.key === "Enter" && !event.ctrlKey && !event.metaKey) {
      if (use(el)) start = el.value;
      el.select();
    } else if (event.key === "Escape") {
      if (el.value === start) el.blur();
      else {
        el.value = start;
        use(el);
        el.select();
      }
      event.stopPropagation();
    } else return;
    event.preventDefault();
  });

  return {
    clear: () => refused.clear(),
    /** The line under the field with `id`, and the attributes that tie the two together. */
    line: (id, words = "") => {
      const said = refused.get(id) ?? words;
      return `<span class="nf-said" id="${esc(id)}-said" data-key="live" role="status">${esc(said)}</span>`;
    },
    attrs: (id, unit, bad) => `data-number data-unit="${esc(unit)}" aria-describedby="${esc(id)}-said" ${
      bad || refused.has(id) ? 'aria-invalid="true"' : ""}`,
  };
}
