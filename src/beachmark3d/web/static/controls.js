// What the controls of style.css need a script for: the filled part of a slider, numbers that are
// dragged by their label, and tips.

/** Keep the filled part of a slider as long as its value says. */
export function fillRange(input) {
  const { min, max, value } = input;
  const low = Number(min || 0);
  const at = (100 * (Number(value) - low)) / (Number(max || 100) - low || 1);
  input.style.setProperty("--at", `${Math.min(100, Math.max(0, at)).toFixed(1)}%`);
}

const NUMBER = /^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(.*)$/i;

/** The text of a field after a drag of `steps`: 1% of the number each, in round figures. */
export function scrubbed(text, steps) {
  const found = NUMBER.exec(text);
  if (!found || Number(found[1]) === 0) return text;
  const start = Number(found[1]);
  const grain = 10 ** Math.floor(Math.log10(Math.abs(start)) - 1);
  const next = Math.round((start + steps * Math.abs(start) * 0.01) / grain) * grain;
  const places = Math.max(0, -Math.floor(Math.log10(grain) + 1e-9));
  return `${start > 0 ? Math.max(grain, next).toFixed(places) : Math.min(-grain, next).toFixed(places)}${found[2]}`;
}

function scrubbing() {
  addEventListener("pointerdown", (e) => {
    const label = e.target.closest?.("[data-scrub]");
    const field = label && document.getElementById(label.htmlFor);
    if (!field || field.disabled || e.button) return;
    const from = field.value;
    let moved = false;
    const drag = (m) => {
      const steps = Math.round((m.clientX - e.clientX) / 3);
      if (!moved && Math.abs(m.clientX - e.clientX) < 4) return;
      moved = true;
      field.value = scrubbed(from, m.shiftKey ? steps / 10 : steps);
    };
    const done = () => {
      label.removeEventListener("pointermove", drag);
      if (!moved || field.value === from) return;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    label.setPointerCapture(e.pointerId);
    label.addEventListener("pointermove", drag);
    label.addEventListener("lostpointercapture", done, { once: true });
    label.addEventListener("click", (c) => moved && c.preventDefault(), { once: true });
  });
}

/** A tip for whatever carries `data-tip`, after a short rest on it or at once on keyboard focus. */
function tips() {
  const tip = document.createElement("div");
  tip.className = "tip";
  tip.popover = "manual";
  document.body.append(tip);
  let timer = 0;
  let over = null;
  let pressed = null; // no tip on what was just pressed, until the pointer has left it
  const hide = () => {
    clearTimeout(timer);
    over = null;
    if (tip.matches(":popover-open")) tip.hidePopover();
  };
  const show = (el) => {
    if (!el.isConnected || !el.dataset.tip) return;
    tip.textContent = el.dataset.tip;
    if (el.dataset.keys) tip.append(Object.assign(document.createElement("kbd"), { textContent: el.dataset.keys }));
    if (el.tipArt) tip.insertAdjacentHTML("beforeend", el.tipArt);
    tip.showPopover();
    const at = el.getBoundingClientRect();
    const box = tip.getBoundingClientRect();
    const below = at.bottom + 6 + box.height < innerHeight;
    const left = at.left + at.width / 2 - box.width / 2;
    tip.style.left = `${Math.min(innerWidth - box.width - 6, Math.max(6, left))}px`;
    tip.style.top = `${below ? at.bottom + 6 : at.top - box.height - 6}px`;
  };
  const wait = (el, ms) => {
    if (el === over) return;
    const soon = tip.matches(":popover-open");
    hide();
    over = el;
    if (el) timer = setTimeout(() => show(el), soon ? 0 : ms);
  };
  addEventListener("pointerover", (e) => {
    const el = e.target.closest?.("[data-tip]") ?? null;
    if (e.pointerType !== "mouse" || (el && el === pressed)) return;
    pressed = null;
    wait(el, 500);
  });
  addEventListener("pointerdown", (e) => (pressed = e.target.closest?.("[data-tip]") ?? null), true);
  addEventListener("focusin", (e) => wait(e.target.matches(":focus-visible") ? e.target.closest("[data-tip]") : null, 200));
  addEventListener("focusout", hide);
  for (const event of ["pointerdown", "keydown", "wheel"]) addEventListener(event, hide, { passive: true, capture: true });
}

export function startControls() {
  addEventListener("input", (e) => e.target.matches?.(".range") && fillRange(e.target), true);
  scrubbing();
  tips();
}
