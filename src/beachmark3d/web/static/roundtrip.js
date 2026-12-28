// There and back with SolidWorks: the changes a test asks for, as a sheet to work through there, and
// the offer to read the STEP file again once it has been saved. Nothing is read without a click.

import { fileName } from "./file-names.js";
import { csvBlob, csvOf } from "./csv.js";
import { settle } from "./results.js";
import { parseQuantity } from "./setup-fields.js";
import { cap, esc, nice } from "./text.js";

const NEAR = 0.02; // mm between the size asked for and the one read from the newer file
const HEAD = ["Part or joint", "What", "From", "To", "Why", "Where it stands"];

/** The sheet with what a report suggests added. A row keeps the file it was noted against. */
export function noted(rows, report, sha1) {
  const out = [...rows];
  for (const c of report?.changes ?? []) {
    const key = `${c.parameter} ${c.change} ${c.to ?? ""}`;
    if (out.some((r) => r.key === key)) continue;
    const at = c.parameter.lastIndexOf(".");
    const what = report.names?.[c.parameter] ?? nice(c.parameter.slice(at + 1));
    out.push({
      key, sha1, name: at < 0 ? c.parameter : c.parameter.slice(0, at), size: c.parameter.slice(at + 1),
      what: cap(what), change: c.change, from: c.from ?? null, to: c.to ?? null, unit: c.unit ?? "",
      why: c.why ?? "", done: false,
    });
  }
  return out;
}

/** What the file now open says of a row: {done, words}. `draft` is the setup as measured from it.
 *  Only a length that the program reads from the drawing is ticked off by itself. */
export function standing(row, sha1, draft) {
  if (row.done) return { done: true, words: "Ticked by you" };
  if (sha1 === row.sha1) return { done: false, words: "To do in SolidWorks" };
  const table = ["joint", "part", "gear"].find((t) => draft?.[t]?.[row.name]?.[row.size] !== undefined);
  const given = table && draft[table][row.name][row.size];
  const read = given !== undefined && given !== null
    && parseQuantity(typeof given === "object" ? given.value : given, row.unit);
  if (row.to === null || row.unit !== "mm" || !read || read.kind !== "number") {
    return { done: false, words: "Newer file read: this cannot be measured here, check it yourself" };
  }
  const now = +read.number.toFixed(3);
  if (Math.abs(now - row.to) <= NEAR) return { done: true, words: `Done: the newer file gives ${now} mm` };
  if (row.from !== null && Math.abs(now - row.from) <= NEAR) return { done: false, words: `As before: ${now} mm` };
  return { done: false, words: `The newer file gives ${now} mm, not ${+row.to.toFixed(3)} mm` };
}

export function ago(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  const say = (n, word) => `${n} ${word}${n === 1 ? "" : "s"} ago`;
  if (s < 45) return "just now";
  if (s < 3600) return say(Math.max(1, Math.round(s / 60)), "minute");
  return s < 86400 ? say(Math.round(s / 3600), "hour") : say(Math.round(s / 86400), "day");
}

/** Whether a file that is watched has a newer saving that is finished: the same date and size at two
 *  looks in a row. `watch` is {read: date of what was read, seen: the look before}. */
export function settledNewer(watch, { lastModified, size }) {
  const seen = `${lastModified} ${size}`;
  const still = watch.seen === seen;
  watch.seen = seen;
  return still && lastModified > watch.read && size > 0;
}

const shown = (x, unit) => (x === null || x === undefined ? "" : `${+x.toPrecision(4)}${unit ? ` ${unit}` : ""}`);

export function mountRoundTrip(app) {
  const doc = document;
  const handles = new Map(); // name in lower case -> a file handle from a drop or a picker
  let watch = null; // {step, mates, read, seen, dismissed}
  let bar = null;

  const design = () => app.state.design;
  const imported = () => design()?.imported;
  const store = () => `beachmark3d.changes.${design().name}`;
  const kept = () => {
    try {
      return JSON.parse(localStorage.getItem(store())) ?? [];
    } catch {
      return [];
    }
  };
  const keep = (rows) => {
    try {
      localStorage.setItem(store(), JSON.stringify(rows));
    } catch {
      app.say("The sheet cannot be kept by this window: save it as CSV");
    }
  };

  // A dropped file can be looked at again later; one from the file dialog cannot.
  addEventListener("drop", (e) => {
    for (const item of e.dataTransfer?.items ?? []) {
      item.getAsFileSystemHandle?.().then((h) => {
        if (h?.kind === "file" && /\.(step|stp|mates\.json)$/i.test(h.name)) handles.set(h.name.toLowerCase(), h);
      }).catch(() => {});
    }
  }, true);

  async function follow(handle) {
    const file = await handle.getFile();
    const base = handle.name.replace(/\.(step|stp)$/i, "").toLowerCase();
    watch = { step: handle, mates: handles.get(`${base}.mates.json`) ?? null, read: file.lastModified };
  }

  async function choose() {
    try {
      const [handle] = await showOpenFilePicker({
        types: [{ description: "STEP file", accept: { "model/step": [".step", ".stp"] } }],
      });
      await follow(handle);
      app.say(`Watching ${handle.name}: you are asked when it is saved again`);
      return true;
    } catch {
      return false; // the dialog was closed
    }
  }

  function hide() {
    bar?.remove();
    bar = null;
  }

  function offer(file) {
    const words = `${watch.step.name} was saved ${ago(Date.now() - file.lastModified)}. Read it again?`;
    if (bar) return void (bar.querySelector("span").textContent = words);
    bar = Object.assign(doc.createElement("div"), { className: "rt-bar" });
    bar.setAttribute("role", "status");
    bar.innerHTML = `<span></span><button type="button" class="btn primary" data-rt="read">Read it again</button>
      <button type="button" class="btn plain" data-rt="later">Not now</button>`;
    bar.querySelector("span").textContent = words;
    bar.addEventListener("click", async ({ target }) => {
      const act = target.closest("[data-rt]")?.dataset.rt;
      if (!act) return;
      const now = await watch.step.getFile().catch(() => null);
      hide();
      if (act === "later" || !now) {
        watch.read = now?.lastModified ?? watch.read;
        return;
      }
      watch.read = now.lastModified;
      const mates = watch.mates && (await watch.mates.getFile().catch(() => null));
      app.importStep(now.name, await now.text(), mates ? { name: mates.name, text: await mates.text() } : null);
    });
    doc.body.append(bar);
  }

  async function look() {
    if (!watch || doc.hidden || !imported()) return;
    if (imported().file.toLowerCase() !== watch.step.name.toLowerCase()) return hide();
    const file = await watch.step.getFile().catch(() => null); // moved or deleted: nothing is said
    if (!file) return hide();
    if (settledNewer(watch, file)) offer(file);
  }
  setInterval(look, 2000);
  addEventListener("focus", look);

  app.on("design", ({ fresh } = {}) => {
    if (!imported()) return hide();
    const name = imported().file.toLowerCase();
    const handle = handles.get(name);
    if (handle && (fresh || watch?.step !== handle)) follow(handle).catch(() => {});
  });

  // ------------------------------------------------------------ the sheet

  function sheet() {
    const dialog = Object.assign(doc.createElement("dialog"), { className: "save-dialog rt-sheet" });
    dialog.setAttribute("aria-label", "Changes for SolidWorks");
    const result = app.state.result;
    const report = settle(result?.report ?? (result?.ranking ? result : null));
    let rows = noted(kept(), app.state.stale ? null : report, imported().sha1);
    keep(rows);
    const stands = () => rows.map((r) => standing(r, imported().sha1, app.state.draft));
    const table = () => {
      const at = stands();
      return rows.map((r, i) => [cap(nice(r.name)), r.what, shown(r.from, r.unit), shown(r.to, r.unit) || r.change, r.why, at[i].words]);
    };
    const draw = () => {
      const at = stands();
      dialog.innerHTML = `<form method="dialog"><h2>Changes for SolidWorks</h2>
        <p class="quiet small">What the tests of this design asked for. Make each change in SolidWorks, save the STEP file
          again and read it here: sizes that are measured from the drawing are then ticked off.</p>
        ${rows.length ? `<div class="rt-table"><table><thead><tr><th scope="col">Done</th>${HEAD.map((h) => `<th scope="col">${h}</th>`).join("")}<th></th></tr></thead>
          <tbody>${table().map((cells, i) => `<tr class="${at[i].done ? "rt-done" : ""}">
            <td><input type="checkbox" aria-label="Done: ${esc(rows[i].what)}" data-done="${i}"${at[i].done ? " checked" : ""}></td>
            ${cells.map((c) => `<td>${esc(c)}</td>`).join("")}
            <td><button type="button" class="link small" data-drop="${i}">Remove</button></td></tr>`).join("")}</tbody></table></div>`
        : `<p>${report ? "The last test suggests no change." : "Run a test: the changes it suggests are listed here."}</p>`}
        ${globalThis.showOpenFilePicker ? `<p class="small">${watch ? `Watching <strong>${esc(watch.step.name)}</strong> for a newer saving.`
          : '<button type="button" class="link" data-watch>Watch the STEP file, and ask when it is saved again</button>'}</p>` : ""}
        <div class="actions"><button type="button" class="btn plain" data-copy${rows.length ? "" : " disabled"}>Copy</button>
          <button type="button" class="btn plain" data-csv${rows.length ? "" : " disabled"}>Save as CSV</button>
          <button class="btn primary" value="">Close</button></div></form>`;
    };
    dialog.addEventListener("click", async ({ target }) => {
      if (target.dataset.drop !== undefined) {
        rows = rows.filter((_, i) => i !== +target.dataset.drop);
        keep(rows);
        draw();
      } else if (target.closest("[data-watch]")) {
        if (await choose()) draw();
      } else if (target.closest("[data-copy]")) {
        const text = [HEAD, ...table()].map((r) => r.join("\t")).join("\n");
        target.textContent = await navigator.clipboard.writeText(text).then(() => "Copied", () => "Not copied");
      } else if (target.closest("[data-csv]")) {
        const link = Object.assign(doc.createElement("a"), {
          href: URL.createObjectURL(csvBlob(csvOf([HEAD, ...table()]))),
          download: `${fileName(design())} changes.csv`,
        });
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        app.say(`Saved ${link.download}`);
      }
    });
    dialog.addEventListener("change", ({ target }) => {
      if (target.dataset.done === undefined) return;
      rows[+target.dataset.done].done = target.checked;
      keep(rows);
      draw();
    });
    dialog.addEventListener("close", () => dialog.remove());
    draw();
    doc.body.append(dialog);
    dialog.showModal();
  }

  app.provide("changesheet", { run: sheet, can: () => Boolean(imported()) || "Only for a design from SolidWorks" });
}
