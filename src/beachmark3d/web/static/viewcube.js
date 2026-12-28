// The view cube at the top right of the 3D view: click a face, edge or corner to look from
// there, drag to turn the view, and a button beside it goes back to the first view.

export const FACES = [
  // name, way out of the face, right and up on it, all in the axes of the model (z up)
  ["Top", [0, 0, 1], [1, 0, 0], [0, 1, 0]],
  ["Bottom", [0, 0, -1], [1, 0, 0], [0, -1, 0]],
  ["Front", [0, -1, 0], [1, 0, 0], [0, 0, 1]],
  ["Back", [0, 1, 0], [-1, 0, 0], [0, 0, 1]],
  ["Right", [1, 0, 0], [0, 1, 0], [0, 0, 1]],
  ["Left", [-1, 0, 0], [0, -1, 0], [0, 0, 1]],
];

/** The direction to look from for a cell of a face: `i` to the right and `j` up, each -1, 0 or 1.
 *  Cells on a shared edge or corner of two faces give the same direction. */
export function directionOf([, out, right, up], i, j) {
  return out.map((x, k) => x + i * right[k] + j * up[k]);
}

/** The CSS matrix that lays a face of a cube of side `size` px as the camera sees it. `view` is
 *  the camera's view matrix, 16 numbers by columns. The face element is `size` square. */
export function faceMatrix([, out, right, up], view, size) {
  const turn = ([x, y, z]) => [0, 1, 2].map((r) => view[r] * x + view[4 + r] * y + view[8 + r] * z);
  const screen = (v) => {
    const [x, y, z] = turn(v);
    return [x, -y, z]; // CSS has y downwards
  };
  const [a, b, c] = [screen(right), screen(up).map((x) => -x), screen(out)];
  const move = c.map((x) => (x * size) / 2);
  return `matrix3d(${[...a, 0, ...b, 0, ...c, 0, ...move, 1].map((x) => +x.toFixed(5)).join(",")})`;
}

const STYLE = `
.viewcube { --cube: 52px; position: absolute; top: calc(var(--cube-top, 8px) + var(--cube-under, 0px)); right: var(--cube-right, 8px);
  width: 76px; height: 76px; user-select: none; -webkit-user-select: none; touch-action: none; z-index: 1; }
.viewcube-body { position: absolute; left: 50%; top: 50%; width: 0; height: 0; }
.viewcube-face { position: absolute; left: calc(var(--cube) / -2); top: calc(var(--cube) / -2);
  width: var(--cube); height: var(--cube); padding: 0; margin: 0; border: 0; border-radius: 0;
  display: grid; grid-template: 10px 1fr 10px / 10px 1fr 10px; cursor: pointer; outline: 0;
  background: color-mix(in oklab, var(--cube-face), var(--cube-shade) var(--dim, 0%)); box-shadow: inset 0 0 0 1px var(--cube-edge);
  font: 600 10.5px/1 "Hanken Grotesk", "Segoe UI", system-ui, sans-serif; color: var(--text); }
.viewcube-face span.cell.lit { background: var(--cube-lit); }
.viewcube-face b { position: absolute; inset: 0; display: grid; place-items: center; font-weight: 600; pointer-events: none; }
.viewcube-face:focus-visible { box-shadow: inset 0 0 0 2px var(--ink); }
.viewcube-face.away { opacity: 0; pointer-events: none; }
.viewcube-axes { position: absolute; inset: -7px; width: 90px; height: 90px; pointer-events: none; overflow: visible; }
.viewcube-axes line { stroke: var(--text); stroke-width: 1; opacity: 0.6; }
.viewcube-axes text { fill: var(--text); font: 600 9px "Hanken Grotesk", "Segoe UI", system-ui, sans-serif;
  text-anchor: middle; dominant-baseline: central; paint-order: stroke; stroke: var(--view); stroke-width: 2px; }
.viewcube-home { position: absolute; left: -29px; top: -1px; width: 26px; height: 24px; padding: 4px 5px; border: 0;
  border-radius: 3px; background: none; color: var(--text); cursor: default; }
.viewcube-home:hover { background: var(--hot); box-shadow: inset 0 0 0 1px var(--edge); }
.viewcube-home:active { background: var(--selected); }
.viewcube-home:focus-visible { outline: 2px solid var(--ink); outline-offset: -2px; }
.viewcube-home svg { display: block; width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linejoin: round; }
.viewcube-name { position: absolute; left: 0; right: 0; top: 100%; text-align: center; font-size: 11px; line-height: 16px;
  color: var(--text); pointer-events: none; }
.viewcube { --cube-face: #3d4147; --cube-shade: #24272b; --cube-edge: #595e66; --cube-lit: #666c76; }
:root:not([data-theme="dark"]) .viewcube { --cube-face: #fdfcfa; --cube-shade: #cfccc6; --cube-edge: #b3b0a9; --cube-lit: #d6d2ca; }
@media (max-width: 860px) {
  .viewcube { --cube: 42px; width: 64px; height: 64px; }
  .viewcube-face { grid-template: 9px 1fr 9px / 9px 1fr 9px; font-size: 8px; }
  .viewcube-axes { inset: -6px; width: 76px; height: 76px; }
  .viewcube-home { left: -36px; width: 32px; height: 32px; padding: 8px; }
}
`;

const HOME = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 7.5 8 2.8l5.500 4.700M4 6.800V13h8V6.800M6.500 13V9.500h3V13"/></svg>';

export class ViewCube {
  /** `view` offers lookFrom(direction) and orbit(dx, dy). */
  constructor(root, view) {
    if (!document.querySelector("style[data-viewcube]")) {
      const style = document.createElement("style");
      style.dataset.viewcube = "";
      style.textContent = STYLE;
      document.head.append(style);
    }
    this.view = view;
    const box = (this.root = document.createElement("div"));
    box.className = "viewcube";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Look from");
    box.innerHTML = `
      <svg class="viewcube-axes" aria-hidden="true" viewBox="-50 -50 100 100">${["X", "Y", "Z"].map(
        (axis) => `<line/><text>${axis}</text>`).join("")}</svg>
      <div class="viewcube-body">${FACES.map((face, f) => `<button type="button" class="viewcube-face" data-face="${f}" tabindex="${f ? -1 : 0}"
        aria-label="Look from the ${face[0].toLowerCase()}">${[1, 0, -1].map((j) => [-1, 0, 1].map(
          (i) => `<span class="cell" data-dir="${directionOf(face, i, j).join(" ")}"></span>`).join("")).join("")}<b>${face[0]}</b></button>`).join("")}</div>
      <button type="button" class="viewcube-home" aria-label="First view" data-do="home">${HOME}</button>
      <div class="viewcube-name" aria-hidden="true"></div>`;
    root.append(box);
    // Messages lie along the top of the view, and the cube stands below them.
    const bars = root.querySelector(".bars");
    if (bars) new ResizeObserver(() => box.style.setProperty("--cube-under", `${bars.offsetHeight}px`)).observe(bars);
    this.faces = [...box.querySelectorAll(".viewcube-face")];
    this.lines = [...box.querySelectorAll("line")];
    this.letters = [...box.querySelectorAll("text")];
    this.side = 56; // px of a face, kept so that a turn need not ask the page for it
    new ResizeObserver(() => {
      this.side = this.faces[0].offsetWidth || this.side;
      if (this.last) this.update(this.last);
    }).observe(this.faces[0]);
    this.#listen();
  }

  #listen() {
    const box = this.root;
    const light = (dir) => {
      for (const cell of box.querySelectorAll(".cell")) cell.classList.toggle("lit", cell.dataset.dir === dir);
    };
    let drag = null;
    let turned = false;
    box.addEventListener("pointerdown", (e) => {
      if (e.target.closest(".viewcube-home") || e.button) return;
      drag = [e.clientX, e.clientY];
      turned = false;
    });
    box.addEventListener("pointermove", (e) => {
      if (!drag) return light(e.target.dataset.dir);
      const [dx, dy] = [e.clientX - drag[0], e.clientY - drag[1]];
      if (!turned && Math.hypot(dx, dy) < 4) return;
      if (!turned) box.setPointerCapture(e.pointerId);
      turned = true;
      drag = [e.clientX, e.clientY];
      this.view.orbit(dx, dy);
    });
    for (const name of ["pointerup", "pointercancel"]) box.addEventListener(name, () => (drag = null));
    box.addEventListener("pointerleave", () => light());
    box.addEventListener("click", (e) => {
      if (e.target.closest(".viewcube-home")) return; // a command of its own
      const face = e.target.closest(".viewcube-face");
      if (!face || (turned && e.detail)) return;
      // A key press lands on the face itself, a pointer on one of its cells.
      const dir = e.target.dataset.dir ?? FACES[face.dataset.face][1].join(" ");
      this.view.lookFrom(dir.split(" ").map(Number));
    });
    // A face that is turned away cannot be seen, so its name is written under the cube.
    const name = box.querySelector(".viewcube-name");
    box.addEventListener("focusin", (e) => {
      const face = e.target.closest(".viewcube-face");
      name.textContent = face?.classList.contains("away") ? FACES[face.dataset.face][0] : "";
    });
    box.addEventListener("focusout", () => (name.textContent = ""));
    // The six sides are one stop of the Tab key; arrows go from one to the next.
    box.addEventListener("keydown", (e) => {
      const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
      const here = this.faces.indexOf(e.target);
      if (!step || here < 0) return;
      e.preventDefault();
      const next = this.faces.at((here + step) % this.faces.length);
      for (const face of this.faces) face.tabIndex = face === next ? 0 : -1;
      next.focus();
    });
  }

  /** Turn with the camera. `view` is its view matrix, 16 numbers by columns. */
  update(view) {
    const size = this.side;
    this.last = view;
    this.faces.forEach((button, f) => {
      const [, out] = FACES[f];
      button.style.transform = faceMatrix(FACES[f], view, size);
      const facing = view[2] * out[0] + view[6] * out[1] + view[10] * out[2];
      button.classList.toggle("away", facing < 0.02);
      // Lit from above and the left, as the parts are.
      const [across, high] = [view[0] * out[0] + view[4] * out[1] + view[8] * out[2], view[1] * out[0] + view[5] * out[1] + view[9] * out[2]];
      button.style.setProperty("--dim", `${Math.round(100 * Math.min(1, Math.max(0, 0.5 - 0.55 * high + 0.42 * across)))}%`);
    });
    // Three axes from the corner at the low end of each.
    const at = (x, y, z) => [
      ((view[0] * x + view[4] * y + view[8] * z) * size) / 2,
      (-(view[1] * x + view[5] * y + view[9] * z) * size) / 2,
    ];
    const [low, high] = [-1.17, 0.8];
    const from = at(low, low, low);
    [at(high, low, low), at(low, high, low), at(low, low, high)].forEach((to, i) => {
      const line = this.lines[i];
      const long = Math.hypot(to[0] - from[0], to[1] - from[1]);
      line.setAttribute("x1", from[0]);
      line.setAttribute("y1", from[1]);
      line.setAttribute("x2", to[0]);
      line.setAttribute("y2", to[1]);
      const k = long ? 1 + 8 / long : 1;
      const out = 3.5 / (Math.hypot(...to) || 1); // and off the cube, which would cover it
      // An axis that points at the eye has no length to show.
      this.letters[i].style.display = long < 6 ? "none" : "";
      this.letters[i].setAttribute("x", from[0] + (to[0] - from[0]) * k + to[0] * out);
      this.letters[i].setAttribute("y", from[1] + (to[1] - from[1]) * k + to[1] * out);
    });
  }
}
