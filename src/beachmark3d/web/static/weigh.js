// Weigh it against SolidWorks: its mass or volume of each imported part beside what was read from
// the STEP file. The first check of any import, and one that needs no trust in this program.

import { parseQuantity } from "./setup-fields.js";
import { cap, esc, nice } from "./text.js";
import { materialOf } from "./words.js";

const SAME = 0.01;
const number = (x) => x.toLocaleString("en-GB", { maximumSignificantDigits: 4 });
const more = (theirs, ours) => `${Math.abs(theirs / ours - 1) * 100 < 10 ? number(Math.abs(theirs / ours - 1) * 100) : Math.round(Math.abs(theirs / ours - 1) * 100)}% ${theirs > ours ? "more" : "less"} in SolidWorks`;

/** What the two figures say, as {same, words}. `part` is what was read here: volume in mm3 (null
 *  where the shape is not whole), density in kg/m3 (null without a material), gaps: the faces that
 *  could not be read. `theirs` is {mass_g}, {volume_mm3} or both, as SolidWorks has them. */
export function verdict(part, theirs) {
  const { volume, density, gaps = 0 } = part;
  const faces = `${gaps} face${gaps === 1 ? "" : "s"} could not be read`;
  if (!volume) return { same: null, words: `Can't compare: ${gaps ? faces : "the shape read here is not closed"}` };
  const { mass_g: mass, volume_mm3: theirVolume } = theirs;
  const implied = mass > 0 ? mass / volume * 1000 : null; // g/cm3, if the shape was read right
  if (theirVolume > 0) {
    if (Math.abs(theirVolume / volume - 1) > SAME) return { same: false, words: `Not the same shape: ${more(theirVolume, volume)}` };
    const other = mass > 0 && density && Math.abs(mass / theirVolume * 1e6 / density - 1) > SAME;
    return { same: true, words: `The same shape${other
      ? `. Its density there is ${number(mass / theirVolume * 1000)} g/cm\u00b3, ${number(density / 1000)} here` : ""}` };
  }
  if (!(mass > 0)) return { same: null, words: "" };
  if (!density) return { same: null, words: `${number(implied)} g/cm\u00b3 for the shape read here. Choose the material to compare` };
  const here = volume * density * 1e-6;
  if (Math.abs(mass / here - 1) <= SAME) return { same: true, words: "The same mass" };
  return { same: false, words: `${more(mass, here)}: its density there is ${number(implied)} g/cm\u00b3 (${
    number(density / 1000)} here), or the shape differs` };
}

export function mountWeigh(app) {
  const imported = () => app.state.design?.imported;
  const typed = new Map(); // "design part" -> what was typed

  function partOf(body) {
    const chosen = materialOf(app.state.loadcase, body);
    const density = chosen === body.material ? body.density
      : app.state.schema?.materials?.find((m) => m.name === chosen)?.density;
    const volume = body.shape_complete !== false ? app.measure(body.name)?.volume_mm3 ?? null : null;
    return { volume, density: density ?? null, gaps: body.shape_gaps?.length ?? 0 };
  }

  function sheet() {
    const dialog = Object.assign(document.createElement("dialog"), { className: "save-dialog rt-sheet" });
    dialog.dataset.metric = ""; // SolidWorks gives grams here (inch.js)
    dialog.setAttribute("aria-label", "Weigh it against SolidWorks");
    const bodies = app.state.design.bodies.filter((b) => b.imported);
    const read = imported().mates?.weighed ?? {};
    const key = (name) => `${app.state.design.name} ${name}`;
    const field = (name) => typed.get(key(name)) ?? (read[name] ? String(+read[name].mass_g.toPrecision(5)) : "");
    const theirs = (name) => {
      if (!typed.has(key(name))) return read[name] ?? {};
      const given = parseQuantity(typed.get(key(name)), "g");
      return given.kind === "number" ? { mass_g: given.number } : {};
    };
    const rows = bodies.map((body) => ({ body, part: partOf(body) }));
    const said = ({ body, part }) => {
      const { same, words } = verdict(part, theirs(body.name));
      return same === false ? `<span class="near">${esc(words)}</span>` : esc(words);
    };
    dialog.innerHTML = `<form method="dialog"><h2>Weigh it against SolidWorks</h2>
      <p class="quiet small">In SolidWorks, open a part and choose Evaluate, Mass Properties. Type its mass here.${
        Object.keys(read).length ? " The figures already filled in were written by the macro, with each volume." : ""}</p>
      <div class="rt-table"><table><thead><tr><th scope="col">Part</th><th scope="col">Volume here</th><th scope="col">Mass here</th>
        <th scope="col">SolidWorks says, g</th><th scope="col">What that means</th></tr></thead><tbody>${rows.map(({ body, part }, i) => `<tr>
        <td>${esc(cap(nice(body.name)))}</td>
        <td>${part.volume ? `${number(part.volume)} mm\u00b3` : "not whole"}</td>
        <td>${part.volume && part.density ? `${number(part.volume * part.density * 1e-6)} g` : "no material"}</td>
        <td><input class="input" data-row="${i}" aria-label="Mass of ${esc(nice(body.name))} in SolidWorks, g" value="${esc(field(body.name))}"></td>
        <td data-said="${i}" aria-live="polite">${said({ body, part })}</td></tr>`).join("")}</tbody></table></div>
      <div class="actions"><button class="btn primary" value="">Close</button></div></form>`;
    dialog.addEventListener("input", ({ target }) => {
      const i = target.dataset.row;
      if (i === undefined) return;
      typed.set(key(rows[i].body.name), target.value);
      dialog.querySelector(`[data-said="${i}"]`).innerHTML = said(rows[i]);
    });
    dialog.addEventListener("keydown", (e) => e.key === "Enter" && e.target.matches("input") && e.preventDefault());
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  }

  app.provide("weigh", { run: sheet, can: () => Boolean(imported()) || "Only for a design from SolidWorks" });
}
