// About: the version, what the program is made of with its licences, and all of it to copy.

import { post } from "./api.js";
import { esc } from "./text.js";

/** What the program is made of. `file` is the licence, which ships beside what it covers; Python
 *  and numpy are installed by themselves and bring their own. */
export const MADE_OF = [
  { name: "three.js", version: "0.188.0", licence: "MIT", file: "vendor/three.LICENSE" },
  { name: "Manifold", version: "4.0.0", licence: "Apache-2.0", file: "vendor/manifold.LICENSE" },
  { name: "Hanken Grotesk", version: "", licence: "SIL Open Font License 1.1", file: "fonts/OFL.txt" },
  { name: "numpy", key: "numpy", licence: "BSD 3-Clause" },
  { name: "Python", key: "python", licence: "PSF License" },
];

/** The lot as text. `texts` are the licences that could be read, by file. */
export function aboutText(version, found = {}, texts = {}) {
  const lines = MADE_OF.map(({ name, key, version: own, licence }) =>
    `${[name, found[key] ?? own].filter(Boolean).join(" ")}, ${licence}`);
  const licences = MADE_OF.filter((m) => texts[m.file]).map((m) => `---- ${m.name} ----\n\n${texts[m.file].trim()}`);
  return [`BeachMark3D ${version}, Apache-2.0`, "", ...lines, "", ...licences].join("\n\n").replace(/\n{3,}/g, "\n\n");
}

const read = (file) => fetch(file).then((r) => (r.ok ? r.text() : Promise.reject())).catch(() => "");

export async function about(version) {
  const found = await post("about", {}).then((r) => (r.ok ? r : {})).catch(() => ({}));
  const texts = Object.fromEntries(await Promise.all(MADE_OF.filter((m) => m.file)
    .map(async (m) => [m.file, await read(m.file)])));
  const row = ({ name, key, version: own, licence, file }) => {
    const head = `<span>${esc([name, found[key] ?? own].filter(Boolean).join(" "))}</span><span>${licence}</span>`;
    return texts[file] ? `<li><details><summary>${head}</summary><pre tabindex="0">${esc(texts[file])}</pre></details></li>`
      : `<li><div>${head}</div></li>`;
  };
  const box = document.createElement("dialog");
  box.className = "save-dialog about";
  box.setAttribute("aria-label", "About BeachMark3D");
  box.innerHTML = `<form method="dialog"><h2>About BeachMark3D</h2>
    <p>Version ${esc(found.version ?? version)}, Apache-2.0 licence.<br>Your designs stay on this computer: nothing leaves it.</p>
    <ul>${MADE_OF.map(row).join("")}</ul>
    <div class="actions"><button type="button" class="btn plain" data-copy>Copy</button>
      <button class="btn primary">Close</button></div></form>`;
  box.querySelector("[data-copy]").addEventListener("click", async ({ target }) => {
    try {
      await navigator.clipboard.writeText(aboutText(found.version ?? version, found, texts));
      target.textContent = "Copied";
    } catch {
      target.textContent = "Not copied";
    }
  });
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
}
