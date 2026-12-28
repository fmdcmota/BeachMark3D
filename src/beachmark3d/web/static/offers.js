// The line under a number field that offers what was meant, with "Use it" (see typed.js). It
// stands by itself over the page, so that the panel may draw itself again underneath.

import { offer } from "./typed.js";

export function watchOffers(app) {
  let tip = null;
  let of = ""; // the id of the field
  const hide = () => {
    tip?.remove();
    tip = null;
  };

  function show(field) {
    const found = offer(field.value, field.dataset.unit);
    if (!found) {
      if (field.id === of) hide();
      return;
    }
    hide();
    of = field.id;
    tip = document.createElement("div");
    tip.className = "typed-offer";
    tip.setAttribute("role", "status");
    tip.innerHTML = `<span></span><button type="button" class="btn">Use it</button>`;
    tip.firstChild.textContent = found.says;
    // The button does not take the focus, or the field would be left before it is pressed.
    tip.addEventListener("pointerdown", (e) => e.preventDefault());
    tip.addEventListener("mousedown", (e) => e.preventDefault());
    tip.lastChild.addEventListener("click", () => {
      const now = document.getElementById(of); // the panel may have drawn it anew
      hide();
      if (!now) return;
      now.focus();
      now.value = found.use;
      now.dispatchEvent(new Event("change", { bubbles: true }));
      now.blur();
    });
    document.body.append(tip);
    place();
  }

  /** Under the field, wherever the panel has been scrolled to; gone with a field out of sight. */
  function place() {
    const field = tip && document.getElementById(of);
    const at = field?.getBoundingClientRect();
    if (!at || !at.height || at.bottom < 0 || at.top > innerHeight) return hide();
    // Below what the field itself says, so that both can be read.
    const said = document.getElementById(`${of}-said`)?.getBoundingClientRect();
    const under = Math.max(at.bottom, said?.height ? said.bottom : 0) + 4;
    const room = under + tip.offsetHeight <= innerHeight - 4; // else above the field
    tip.style.top = `${room ? under : at.top - tip.offsetHeight - 4}px`;
    tip.style.left = `${Math.max(4, Math.min(at.right - tip.offsetWidth, innerWidth - tip.offsetWidth - 4))}px`;
  }

  document.addEventListener("input", (e) => e.target.matches?.("input[data-number]") && show(e.target));
  // It stays while the field is left, so that the button can still be pressed; the next press
  // elsewhere, Escape or another design takes it away.
  document.addEventListener("pointerdown", (e) => {
    if (tip && !tip.contains(e.target) && e.target.id !== of && document.activeElement?.id !== of) hide();
  }, true);
  document.addEventListener("keydown", (e) => e.key === "Escape" && hide(), true);
  document.addEventListener("scroll", place, true);
  app.on("design", hide);
}
