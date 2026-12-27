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
.viewcube { --cube: 58px; position: absolute; top: calc(var(--cube-top, 12px) + var(--cube-under, 0px)); right: var(--cube-right, 12px);
  width: 84px; height: 84px; user-select: none; -webkit-user-select: none; touch-action: none; z-index: 1; }
.viewcube-body { position: absolute; left: 50%; top: 50%; width: 0; height: 0; }
.viewcube-face { position: absolute; left: calc(var(--cube) / -2); top: calc(var(--cube) / -2);
  width: var(--cube); height: var(--cube); padding: 0; margin: 0; border: 0; border-radius: 0;
  display: grid; grid-template: 11px 1fr 11px / 11px 1fr 11px; cursor: pointer;
  background: var(--cube-face); box-shadow: inset 0 0 0 1px var(--cube-edge);
  font: 600 11px/1 "Hanken Grotesk", "Segoe UI", system-ui, sans-serif; color: var(--text); }
.viewcube-face span.cell.lit { background: var(--cube-lit); }
.viewcube-face b { position: absolute; inset: 0; display: grid; place-items: center; font-weight: 600; pointer-events: none; }
.viewcube-face:focus-visible { outline: 2px solid var(--text); outline-offset: -3px; }
.viewcube-face.away { opacity: 0; pointer-events: none; }
.viewcube-axes { position: absolute; inset: -8px; width: 100px; height: 100px; pointer-events: none; overflow: visible; }
.viewcube-axes line { stroke: var(--text); stroke-width: 1; opacity: 0.6; }
.viewcube-axes text { fill: var(--text); font: 600 9px "Hanken Grotesk", "Segoe UI", system-ui, sans-serif; opacity: 0.8;
  text-anchor: middle; dominant-baseline: central; }
.viewcube-home { position: absolute; left: -26px; top: 0; width: 24px; height: 24px; padding: 4px; border: 0;
  border-radius: 5px; background: none; color: var(--text); opacity: 0.75; cursor: pointer; }
.viewcube-home:hover, .viewcube-home:focus-visible { opacity: 1; background: var(--cube-face); }
.viewcube-home svg { display: block; width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linejoin: round; }
.viewcube-name { position: absolute; left: 0; right: 0; top: 100%; text-align: center; font-size: 11px; line-height: 16px;
  color: var(--text); pointer-events: none; }
.viewcube { --cube-face: #34373d; --cube-edge: #565a62; --cube-lit: #5d626c; }
:root:not([data-theme="dark"]) .viewcube { --cube-face: #fbfaf8; --cube-edge: #c2beb7; --cube-lit: #d9d5ce; }
@media (max-width: 860px) {
  .viewcube { --cube: 42px; width: 64px; height: 64px; top: calc(var(--cube-top, 8px) + var(--cube-under, 0px)); right: var(--cube-right, 8px); }
  .viewcube-face { grid-template: 9px 1fr 9px / 9px 1fr 9px; font-size: 8px; }
  .viewcube-axes { inset: -6px; width: 76px; height: 76px; }
  .viewcube-home { left: -34px; width: 32px; height: 32px; padding: 8px; }
}
`;

const HOME = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 7.5 8 2.8l5.500 4.700M4 6.800V13h8V6.800M6.500 13V9.500h3V13"/></svg>';

export class ViewCube {
  /** `view` offers lookFrom(direction), home() and orbit(dx, dy). */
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
      <div class="viewcube-body">${FACES.map((face, f) => `<button type="button" class="viewcube-face" data-face="${f}"
        aria-label="Look from the ${face[0].toLowerCase()}">${[1, 0, -1].map((j) => [-1, 0, 1].map(
          (i) => `<span class="cell" data-dir="${directionOf(face, i, j).join(" ")}"></span>`).join("")).join("")}<b>${face[0]}</b></button>`).join("")}</div>
      <button type="button" class="viewcube-home" aria-label="First view" data-tip="First view">${HOME}</button>
      <div class="viewcube-name" aria-hidden="true"></div>`;
    root.append(box);
    // Messages lie along the top of the view, and the cube stands below them.
    const bars = root.querySelector(".bars");
    if (bars) new ResizeObserver(() => box.style.setProperty("--cube-under", `${bars.offsetHeight}px`)).observe(bars);
    this.faces = [...box.querySelectorAll(".viewcube-face")];
    this.lines = [...box.querySelectorAll("line")];
    this.letters = [...box.querySelectorAll("text")];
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
      if (e.target.closest(".viewcube-home")) return this.view.home();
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
  }

  /** Turn with the camera. `view` is its view matrix, 16 numbers by columns. */
  update(view) {
    const size = this.faces[0].offsetWidth || 56;
    this.faces.forEach((button, f) => {
      const [, out] = FACES[f];
      button.style.transform = faceMatrix(FACES[f], view, size);
      const facing = view[2] * out[0] + view[6] * out[1] + view[10] * out[2];
      button.classList.toggle("away", facing < 0.02);
    });
    // Three axes from the corner at the low end of each.
    const at = (x, y, z) => [
      ((view[0] * x + view[4] * y + view[8] * z) * size) / 2,
      (-(view[1] * x + view[5] * y + view[9] * z) * size) / 2,
    ];
    const from = at(-1.08, -1.08, -1.08);
    [at(0.75, -1.08, -1.08), at(-1.08, 0.75, -1.08), at(-1.08, -1.08, 0.75)].forEach((to, i) => {
      const line = this.lines[i];
      const long = Math.hypot(to[0] - from[0], to[1] - from[1]);
      line.setAttribute("x1", from[0]);
      line.setAttribute("y1", from[1]);
      line.setAttribute("x2", to[0]);
      line.setAttribute("y2", to[1]);
      const k = long ? 1 + 7 / long : 1;
      // An axis that points at the eye has no length to show.
      this.letters[i].style.display = long < 6 ? "none" : "";
      this.letters[i].setAttribute("x", from[0] + (to[0] - from[0]) * k);
      this.letters[i].setAttribute("y", from[1] + (to[1] - from[1]) * k);
    });
  }
}
