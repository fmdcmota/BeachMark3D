// The bar over the view: how the model is shown and what is looked at. Every button is a command of
// the table. Under it stands what Section and Exploded can be set to, while they are on.

import { button } from "./buttons.js";
import { fillRange } from "./controls.js";
import { arrowKey } from "./legend.js";
import { numberFields } from "./number-field.js";
import { parseQuantity } from "./setup-fields.js";
import { shown, typedUnit } from "./inch.js";

const BAR = ["fit look", "solid reserve clear wire", "forces joints paths", "section exploded measure hide"];

/** Where a cut stands, in mm along its axis, and back: from 0 to 1 through the design. */
export const cutPlace = ({ min, max }, axis, share) => min[axis] + (max[axis] - min[axis]) * share;
export function cutShare({ min, max }, axis, mm) {
  const long = max[axis] - min[axis];
  return long > 0 ? Math.min(1, Math.max(0, (mm - min[axis]) / long)) : 0.5;
}

/** `placesOf(ref)` names the parts and joints of the model that stand for a ref. */
export function viewHead(strip, root, app, viewer, placesOf) {
  const line = '<span class="sep"></span>';
  strip.innerHTML = BAR.map((ids) => ids.split(" ").map((id) => button(app, id, "bare")).join("")).join(line);
  strip.querySelector('[data-do="forces"]').tipArt = arrowKey();

  const set = document.createElement("div");
  set.className = "substrip";
  set.setAttribute("role", "group");
  set.setAttribute("aria-label", "Section and exploded view");
  set.innerHTML = `
    <div class="cut">
      <span class="name">Cut</span>
      <div class="seg" role="group" aria-label="Cut across">${["x", "y", "z"].map(
        (a) => `<button type="button" data-axis="${a}" aria-label="Across ${a.toUpperCase()}">${a.toUpperCase()}</button>`).join("")}</div>
      <input type="range" class="range" min="0" max="1" step="0.002" value="0.5" data-at aria-label="Where to cut">
      <span class="field"><input class="num" type="text" id="cut-at" data-place data-number data-unit="mm" autocomplete="off"
        spellcheck="false" aria-label="Where to cut, in mm"><span class="unit">mm</span></span>
      <button type="button" class="btn plain" data-flip data-tip="Keep the other side">Flip</button>
    </div>
    ${line}
    <label class="apart"><span class="name">Apart</span><input type="range" class="range" min="0.05" max="1" step="0.01" value="1"
      data-explode></label>`;
  root.append(set);

  const o = viewer.options;
  const $ = (selector) => set.querySelector(selector);
  const [at, place, apart] = [$("[data-at]"), $("[data-place]"), $("[data-explode]")];
  const cut = { axis: "y", flip: false };
  const section = () => ({ ...cut, at: Number(at.value) });
  const press = (el, on) => el.setAttribute("aria-pressed", String(on));

  const update = () => {
    for (const b of set.querySelectorAll("[data-axis]")) press(b, b.dataset.axis === cut.axis);
    press($("[data-flip]"), cut.flip);
    $(".apart").hidden = !o.explode;
    $(".cut").hidden = !o.section;
    $(".sep").hidden = !(o.explode && o.section);
    set.hidden = viewer.canvas.hidden || !(o.explode || o.section);
    for (const input of [at, apart]) fillRange(input);
    if (viewer.box && document.activeElement !== place) {
      place.value = place.dataset.full = Number(shown(cutPlace(viewer.box, cut.axis, Number(at.value)), "mm").toFixed(typedUnit("mm") === "mm" ? 1 : 3)).toString();
      place.nextElementSibling.textContent = typedUnit("mm");
      place.setAttribute("value", place.value);
    }
    viewer.invalidate(); // labels keep clear of the bars
  };

  /** Show the model in another way, and let every button and the key know. */
  const show = (change) => {
    viewer.setOptions(change);
    update();
    app.emit("shown");
  };

  numberFields(set, (el) => {
    const read = parseQuantity(el.value, "mm");
    if (read.kind !== "number" || !viewer.box) return;
    at.value = cutShare(viewer.box, cut.axis, read.number);
    el.dataset.full = String(Number(shown(read.number, "mm").toPrecision(5)));
    show({ section: section() });
  }, update);

  set.addEventListener("click", (e) => {
    const data = e.target.closest("button")?.dataset;
    if (!data) return;
    if (data.axis) cut.axis = data.axis;
    else cut.flip = !cut.flip;
    show({ section: section() });
  });
  set.addEventListener("input", (e) => {
    if (e.target === apart) viewer.setOptions({ explode: Number(apart.value) });
    else if (e.target === at) viewer.setOptions({ section: section() });
    else return;
    update();
  });
  // Several of X, Y and Z are one stop of the Tab key.
  set.addEventListener("keydown", (e) => {
    const axes = [...set.querySelectorAll("[data-axis]")];
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step || !axes.includes(e.target)) return;
    e.preventDefault();
    axes.at((axes.indexOf(e.target) + step) % axes.length).focus();
  });

  for (const [id, mode] of [["solid", "solid"], ["reserve", "risk"], ["clear", "xray"], ["wire", "wire"]]) {
    app.provide(id, { run: () => show({ mode }), on: () => o.mode === mode });
  }
  for (const id of ["forces", "joints", "paths"]) app.provide(id, { run: () => show({ [id]: !o[id] }), on: () => o[id] });
  app.provide("section", { run: () => show({ section: o.section ? null : section() }), on: () => Boolean(o.section) });
  app.provide("exploded", { run: () => show({ explode: o.explode ? 0 : Number(apart.value) }), on: () => o.explode > 0 });
  app.provide("fit", () => viewer.fit());
  app.provide("home", () => viewer.home());
  app.provide("look", { can: () => placesOf(app.state.selected).length > 0 || "Its place is not known",
    run: () => viewer.focus(placesOf(app.state.selected), { always: true }) });

  // A saved view or a project put the model this way (project.js).
  app.on("restored-view", () => {
    if (o.section) {
      Object.assign(cut, { axis: o.section.axis, flip: o.section.flip });
      at.value = o.section.at;
    }
    if (o.explode) apart.value = o.explode;
    update();
    app.emit("shown");
  });

  update();
  return { update, show };
}
