// The frame as the user left it: panel widths, hidden panels, the height of the parts list, the
// grid and the samples. Kept in this browser.

const KEY = "beachmark-layout";
const SIDES = { left: 324, right: 392 }; // the usual widths, as in style.css
const [NARROWEST, WIDEST, STEP] = [240, 520, 16];

const $ = (selector) => document.querySelector(selector);

function stored() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) ?? {};
  } catch {
    return {}; // no storage, or nothing sensible in it
  }
}

export function mountLayout(app) {
  const page = $("#app");
  const left = $(".left");
  const edges = Object.fromEntries(Object.keys(SIDES).map((side) => [side, $(`.edge.${side}-edge`)]));

  const width = (side) => parseFloat(page.style.getPropertyValue(`--${side}-w`)) || $(`.${side}`).offsetWidth;

  function widen(side, to) {
    const now = Math.round(Math.min(WIDEST, Math.max(NARROWEST, to)));
    page.style.setProperty(`--${side}-w`, `${now}px`);
    edges[side].setAttribute("aria-valuenow", String(now));
  }

  function usualWidth(side) {
    page.style.removeProperty(`--${side}-w`);
    edges[side].setAttribute("aria-valuenow", String(SIDES[side]));
  }

  const split = $(".split");
  function setTree(share) {
    const now = Math.min(0.8, Math.max(0.12, share));
    left.style.setProperty("--tree", `${(100 * now).toFixed(1)}%`);
    split.setAttribute("aria-valuenow", String(Math.round(100 * now)));
  }
  const treeShare = () => $(".tree-pane").offsetHeight / left.offsetHeight;

  function keep() {
    const widths = Object.keys(SIDES).map((side) => [side, parseFloat(page.style.getPropertyValue(`--${side}-w`)) || null]);
    const now = {
      ...Object.fromEntries(widths),
      tree: parseFloat(left.style.getPropertyValue("--tree")) / 100 || null,
      hidden: Object.keys(SIDES).filter((side) => page.classList.contains(`no-${side}`)),
      grid: app.state.view.grid !== false,
      samples: app.state.view.samples,
    };
    try {
      localStorage.setItem(KEY, JSON.stringify(now));
    } catch {
      // Private windows may refuse storage. The layout then lasts for this page.
    }
  }

  /** A line that is dragged or moved with the arrow keys. `to` takes the pointer's event. */
  function movable(line, to, keys, by, usual) {
    line.addEventListener("pointerdown", (e) => {
      line.setPointerCapture(e.pointerId);
      const move = (m) => to(m);
      line.addEventListener("pointermove", move);
      line.addEventListener("lostpointercapture", () => {
        line.removeEventListener("pointermove", move);
        keep();
      }, { once: true });
    });
    line.addEventListener("keydown", (e) => {
      const way = { [keys[0]]: -1, [keys[1]]: 1 }[e.key];
      if (!way) return;
      e.preventDefault();
      by(way);
      keep();
    });
    line.addEventListener("dblclick", () => {
      usual();
      keep();
    });
  }

  movable(edges.left, (e) => widen("left", e.clientX), ["ArrowLeft", "ArrowRight"],
    (way) => widen("left", width("left") + way * STEP), () => usualWidth("left"));
  // The right line moves against its panel: to the left makes the results wider.
  movable(edges.right, (e) => widen("right", page.clientWidth - e.clientX), ["ArrowLeft", "ArrowRight"],
    (way) => widen("right", width("right") - way * STEP), () => usualWidth("right"));
  movable(split, (e) => {
    const box = left.getBoundingClientRect();
    setTree((e.clientY - box.top) / box.height);
  }, ["ArrowUp", "ArrowDown"], (way) => setTree(treeShare() + way * 0.05), () => left.style.removeProperty("--tree"));

  const was = stored();
  for (const side of Object.keys(SIDES)) {
    if (was[side]) widen(side, was[side]);
    page.classList.toggle(`no-${side}`, Boolean(was.hidden?.includes(side)));
  }
  if (was.tree) setTree(was.tree);
  app.state.view.grid = was.grid !== false;
  app.state.view.samples = was.samples ?? app.state.view.samples;
  app.emit("view", app.state.view);
  app.on("view", keep);
  app.on("ask", () => page.classList.remove("no-left"));

  return {
    toggle(side) {
      page.classList.toggle(`no-${side}`);
      keep();
    },
    usual() {
      for (const side of Object.keys(SIDES)) {
        usualWidth(side);
        page.classList.remove(`no-${side}`);
      }
      left.style.removeProperty("--tree");
      const fold = $(".tm-fold[aria-expanded=false]");
      fold?.click(); // the chart keeps its own fold
      app.state.view.grid = true;
      app.state.view.samples = 400;
      app.emit("view", app.state.view);
    },
  };
}
