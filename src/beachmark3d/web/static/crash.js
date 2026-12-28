// When something inside goes wrong: say so, and give the details to copy. The box shows every
// word that "Copy the details" takes, and nothing is sent anywhere.

import { onCrash, post } from "./api.js";
import { esc } from "./text.js";

const MOST_PRESSED = 8;
const pressed = []; // the last commands done, the newest at the end

export function press(id) {
  pressed.push(id);
  if (pressed.length > MOST_PRESSED) pressed.shift();
}

/** The whole of what is copied: the version, Windows, what was pressed and the lines. */
export function detailsText({ version, system, lines }) {
  return [
    `BeachMark3D ${version ?? ""}`.trim(),
    system ?? "",
    `Pressed: ${pressed.join(", ") || "nothing"}`,
    "",
    ...lines,
  ].join("\n");
}

/** The lines of an error of the page, without the address of the server. */
export function linesOf(error, at = "") {
  const text = error?.stack || `${error?.name ?? "Error"}: ${error?.message ?? error}${at ? ` at ${at}` : ""}`;
  return String(text).replace(/https?:\/\/(127\.0\.0\.1|localhost):\d+\//g, "").split("\n").slice(0, 30);
}

/** Faults that are not ours: a browser says these of its own accord. */
export const harmless = (message) => /ResizeObserver loop|AbortError|^Script error\.?$/.test(String(message));

let open = false;

function show(app, info) {
  if (open) return;
  open = true;
  app.keepWork?.(); // so that what the box says is so
  const text = detailsText(info);
  const box = document.createElement("dialog");
  box.className = "save-dialog crash";
  box.setAttribute("aria-label", "Something went wrong");
  box.innerHTML = `<form method="dialog"><h2>Something went wrong inside BeachMark3D. Your setup is kept.</h2>
    <p>These are the details: the version, Windows, what was pressed, and the lines where it failed. A line may
      name a part or a file of your design. Nothing is sent anywhere.</p>
    <pre tabindex="0">${esc(text)}</pre>
    <div class="actions"><button type="button" class="btn plain" data-copy>Copy the details</button>
      <button class="btn primary">Close</button></div></form>`;
  box.querySelector("[data-copy]").addEventListener("click", async ({ target }) => {
    try {
      await navigator.clipboard.writeText(text);
      target.textContent = "Copied";
    } catch {
      getSelection().selectAllChildren(box.querySelector("pre"));
      target.textContent = "Selected: press Ctrl+C";
    }
  });
  box.addEventListener("close", () => {
    box.remove();
    open = false;
  });
  document.body.append(box);
  box.showModal();
}

export function watchFaults(app) {
  const done = app.do;
  app.do = (id, detail) => {
    press(id);
    return done(id, detail);
  };
  const seen = new Set(); // the same fault is shown once
  async function fault(error, at) {
    if (harmless(error?.message ?? error)) return;
    const lines = linesOf(error, at);
    const which = lines.slice(0, 2).join();
    if (seen.has(which)) return;
    seen.add(which);
    let about = { version: "", system: navigator.userAgent };
    try {
      const { version, system } = await post("fault", { lines, pressed: [...pressed] });
      about = { version, system };
    } catch {
      // The program behind the page does not answer: the browser says what it is.
    }
    show(app, { ...about, lines });
  }
  addEventListener("error", (e) => fault(e.error ?? e.message, `${e.filename}:${e.lineno}`));
  addEventListener("unhandledrejection", (e) => fault(e.reason));
  app.on("fault", (error) => fault(error));
  onCrash((info) => show(app, info));
}
