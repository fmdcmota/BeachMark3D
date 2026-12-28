// The two-minute tour on the slider-crank: look, move, test, read, change, compare. The person does
// each step, can leave at any time, and is offered it once.

import { command } from "./commands.js";
import { lasting } from "./lasting.js";
import { esc } from "./text.js";

const SEEN = "beachmark-tour";
const SAMPLE = "slider_crank";

const key = (id) => (command(id).key ? ` (${command(id).key})` : "");

/** Each step: what to do, and whether it has been done. `was` is what `from` saw when it began. */
export const STEPS = [
  { title: "Look", words: () => "Drag the model to turn it. The wheel of the mouse brings it nearer. The keys work too, with the model chosen.",
    from: () => ({ turned: false }), done: (app, was) => was.turned },
  { title: "Move", words: () => `Press Play${key("play")} under the model and watch it go round.`,
    from: (app) => {
      app.clock.set({ playing: false });
      return {};
    },
    done: (app) => app.clock.playing },
  { title: "Test", words: () => `Press Run test${key("run")}. The motion, the forces and every check are worked out.`,
    from: (app) => ({ result: app.state.result }),
    done: (app, was) => Boolean(app.state.result) && app.state.result !== was.result && !app.state.busy },
  { title: "Read", words: () => "The answer is at the right. Click the first failure in the list to see where it is and why.",
    from: (app) => {
      app.select(null);
      return {};
    },
    done: (app) => app.state.selected?.kind === "mode" },
  { title: "Change", words: () => `Change something: press Apply beside a suggestion, or choose a part and type a new size in Properties. Find a command${key("search")} also takes a size and its value.`,
    from: (app) => ({ result: app.state.result }),
    done: (app, was) => app.state.stale || app.state.result !== was.result },
  { title: "Compare", words: () => `Run the test again if it has not run, then open Compare beside the failures to see what your change did.`,
    done: (app) => app.state.tests?.length > 1 && Boolean(document.querySelector('[data-page="compare"][aria-selected="true"]')) },
];

const seen = () => {
  try {
    return localStorage.getItem(SEEN) !== null;
  } catch {
    return true; // with nowhere to remember it, it is not pushed on anybody
  }
};
function remember() {
  try {
    localStorage.setItem(SEEN, "offered");
    lasting("tour", SEEN, 0);
  } catch {
    // No storage.
  }
}

export function mountTour(app) {
  let card = null;
  let timer = 0;
  let at = 0;
  let was = {};

  function shut() {
    clearInterval(timer);
    card?.remove();
    card = null;
  }
  /** At the lower left of the model, clear of the player and of the results. */
  function place() {
    const view = document.querySelector(".view")?.getBoundingClientRect();
    if (!view) return; // not laid out yet: the style sheet's own place will do
    card.style.left = `${view.left + 12}px`;
    card.style.bottom = `${Math.max(12, innerHeight - view.bottom + 52)}px`; // above the bar of what is chosen
  }

  function make(label) {
    shut();
    card = document.createElement("section");
    card.className = "tour";
    card.setAttribute("aria-label", label);
    card.setAttribute("role", "region");
    document.body.append(card);
    place();
    return card;
  }

  function step(n) {
    at = n;
    const s = STEPS[at];
    if (!s) {
      card.innerHTML = `<h3>That is the tour</h3><p>F1 explains whatever you point at. Open your own design from the File menu.</p>
        <div class="actions"><span class="grow"></span><button type="button" class="btn primary" data-leave>Done</button></div>`;
      clearInterval(timer);
      return;
    }
    was = s.from?.(app) ?? {};
    card.innerHTML = `<p class="quiet small">Step ${at + 1} of ${STEPS.length}</p><h3>${s.title}</h3><p role="status">${esc(s.words())}</p>
      <div class="actions"><button type="button" class="btn plain" data-leave>Leave the tour</button><span class="grow"></span>
        <button type="button" class="btn plain" data-skip>Skip this step</button></div>`;
  }

  async function start() {
    remember();
    make("Tour");
    card.innerHTML = '<p role="status">Opening the slider-crank.</p>';
    const mine = card;
    app.go("design");
    await app.openSample(SAMPLE);
    if (card !== mine) return; // left, or started again
    if (!app.state.design) return shut();
    card.addEventListener("click", (e) => {
      if (e.target.closest("[data-leave]")) shut();
      else if (e.target.closest("[data-skip]")) step(at + 1);
    });
    step(0);
    timer = setInterval(() => {
      place();
      if (STEPS[at]?.done(app, was)) step(at + 1);
    }, 400);
  }

  // Looking: a drag or the wheel over the model, or an arrow key on it.
  const turned = () => (was.turned = true);
  const onModel = (e) => e.target.matches?.(".view canvas");
  let down = null;
  addEventListener("pointerdown", (e) => (down = onModel(e) ? [e.clientX, e.clientY] : null), true);
  addEventListener("pointerup", (e) => down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 20 && turned(), true);
  addEventListener("wheel", (e) => onModel(e) && turned(), { capture: true, passive: true });
  addEventListener("keydown", (e) => onModel(e) && /^(Arrow|\+|-)/.test(e.key) && turned(), true);

  function offer() {
    if (seen() || app.state.design || app.state.busy) return;
    remember();
    make("Tour").innerHTML = `<h3>New here?</h3><p>A two-minute tour on a small mechanism: look, move, test, read, change and compare.</p>
      <div class="actions"><button type="button" class="btn plain" data-leave>No thanks</button><span class="grow"></span>
        <button type="button" class="btn primary" data-take>Take the tour</button></div>`;
    card.addEventListener("click", (e) => {
      if (e.target.closest("[data-leave]")) shut();
      else if (e.target.closest("[data-take]")) start();
    }, { once: false });
    app.on("design", () => card?.querySelector("[data-take]") && shut());
  }

  app.provide("tour", start);
  // After a design named on the command line or in the address has had its chance to open.
  setTimeout(async () => {
    await app.opening;
    offer();
  }, 1500);
  return { start, shut };
}
