// The small pictures of the list of recent designs: names alone do not tell five grippers apart.

import { setThumb } from "./recent.js";

export const WIDTH = 160;
export const HEIGHT = 100;
export const MOST = 8 * 1024; // bytes of the JPEG

const bytes = (address) => ((address.length - address.indexOf(",") - 1) * 3) / 4;

/** The JPEG of `canvas`, coarser until it is small enough, or null. */
export function small(canvas) {
  for (const quality of [0.82, 0.65, 0.5, 0.35, 0.2]) {
    const address = canvas.toDataURL("image/jpeg", quality);
    if (bytes(address) < MOST) return address;
  }
  return null;
}

export function mountThumbs(app) {
  let drawn = null; // the design whose parts are on screen
  let wait;

  async function take() {
    const { design, main, filming } = app.state;
    if (!design || drawn !== design.name || filming || !app.viewer?.canvas) return;
    const { name } = design;
    const image = new Image();
    try {
      image.src = app.viewer.picture({ width: 2 * WIDTH, height: 2 * HEIGHT }); // taken at once
      await image.decode();
    } catch {
      return; // no model to see, so no picture
    }
    const canvas = Object.assign(document.createElement("canvas"), { width: WIDTH, height: HEIGHT });
    canvas.getContext("2d").drawImage(image, 0, 0, WIDTH, HEIGHT);
    const thumb = small(canvas);
    if (thumb) await setThumb(name, main, thumb);
  }

  app.on("leaving", take);
  app.on("design", ({ fresh }) => {
    if (fresh) drawn = null;
  });
  // Also a moment after it is drawn, because closing the window leaves no time for it.
  app.on("solids", () => {
    drawn = app.state.design?.name;
    clearTimeout(wait);
    wait = setTimeout(take, 1500);
  });
}
