// An assembly that was saved as STEP: reading it, and saying what moves. A STEP file holds the
// parts and where they are, and no mates, so every joint is a proposal that the person decides.

import { post } from "./api.js";
import { morph } from "./dom.js";
import { unpack } from "./solid.js";
import { cap, esc, nice } from "./text.js";
import { joinPath } from "./setup-fields.js";
import { materialEdits, materialOf, sidesOf } from "./words.js";

// The part that holds, and the part that moves. Nothing green.
export const COLOURS = ["#3f7fd6", "#ef8d22"];
export const KINDS = {
  revolute: "Turning joint",
  prismatic: "Slide",
  cylindrical: "Turns and slides",
  fixed: "No movement",
  ball: "Ball joint",
  pin_slot: "Pin in a slot",
};
const VERBS = {
  revolute: "turns on", prismatic: "slides on", cylindrical: "turns and slides on",
  fixed: "is held by", ball: "swivels on", pin_slot: "runs in",
};
const RANK = { ask: 0, check: 1, likely: 2 };
const TRUST = {
  likely: "The shapes leave one answer",
  check: "Something is not settled by the shapes",
  ask: "The shapes do not say",
};

const MATE_TRUST = {
  likely: "The mates say this",
  check: "Something is not settled",
  ask: "The mates and the shapes do not settle it",
};

// ---------------------------------------------------------------- what follows from the answers

/** The sides of joints and gear pairs that have no material and whose part has one: {path, value}.
 *  A joint is made of what its parts are made of until the person says otherwise. */
export function fromParts(design, loadcase) {
  return (design?.bodies ?? []).flatMap((body) => {
    const material = materialOf(loadcase, body);
    if (!material) return [];
    return sidesOf(design, loadcase, body.name)
      .filter(({ path }) => !loadcase[path[0]][path[1]][path[2]])
      .map(({ path }) => ({ path, value: material }));
  });
}

/** The proposals as listed: those that a newer file left in doubt (`look`), then those that must
 *  be asked, then those to check. */
export function orderRows(proposals) {
  const rank = (p) => (p.look ? -1 : RANK[p.trust] ?? 0);
  return proposals.map((p, i) => [p, i])
    .sort(([a, i], [b, j]) => rank(a) - rank(b) || i - j)
    .map(([p]) => p);
}

/** The ids that "accept the likely ones" takes: never "check" or "ask". */
export const likelyOpen = (proposals) =>
  proposals.filter((p) => p.trust === "likely" && (p.state ?? "open") === "open").map((p) => p.id);

/** The other open copies of a proposal, as the finder marked them with `like`. */
export const alike = (proposals, p) =>
  proposals.filter((q) => q.id !== p.id && p.like && q.like === p.like && (q.state ?? "open") === "open");

/** The part that stands still, as the joints of the design say. */
export const groundOf = (design) => design.joints.find((j) => j.parent === "world")?.child ?? null;

/** The parts that the joints tie to `from`, itself with them. */
function tied(joints, from) {
  const found = new Set(from);
  for (let more = true; more;) {
    more = false;
    for (const { parent, child } of joints) {
      for (const [a, b] of [[parent, child], [child, parent]]) {
        if (found.has(a) && !found.has(b)) {
          found.add(b);
          more = true;
        }
      }
    }
  }
  return found;
}

/** The parts that no joint ties to the one that stands still. */
export function looseParts(design, ground = groundOf(design)) {
  if (!ground) return [];
  const held = tied(design.joints, ["world", ground]);
  return design.bodies.map((b) => b.name).filter((name) => !held.has(name));
}

/** How many joints, accepted or proposed, lie between each part and the one that stands still. */
function steps(design, ground) {
  const links = [...design.joints, ...(design.proposals ?? []).filter((p) => p.state !== "rejected")
    .map((p) => ({ parent: p.parts[0], child: p.parts[1] }))];
  const far = new Map(ground ? [[ground, 0]] : []);
  for (let at = [...far.keys()], n = 1; at.length; n++) {
    at = links.flatMap(({ parent, child }) => [[parent, child], [child, parent]])
      .filter(([a, b]) => at.includes(a) && !far.has(b)).map(([, b]) => b);
    for (const name of at) far.set(name, n);
  }
  return far;
}

/** Which of the two parts of a joint moves: the one further from the frame. A part held without
 *  movement is held by its holder, where one was said. */
export function moverOf(design, ground, parts, holder = null, kind = null) {
  if (parts.includes(ground)) return parts.find((p) => p !== ground);
  if (kind === "fixed" && parts.includes(holder)) return parts.find((p) => p !== holder);
  const far = steps(design, ground);
  const [a, b] = parts.map((name) => far.get(name) ?? Infinity);
  return a > b ? parts[0] : parts[1];
}

/** "crank turns on frame". */
export function sentence(p, design, ground) {
  const moves = moverOf(design, ground, p.parts, p.holder, p.kind);
  const other = nice(p.parts.find((q) => q !== moves));
  if (!p.kind || !VERBS[p.kind]) return `${cap(nice(moves))} and ${other}: kind not known`;
  return `${cap(nice(moves))} ${VERBS[p.kind]} ${other}`;
}

// ---------------------------------------------------------------- the drawings of the parts

const turn = ([x, y, z, w], [a, b, c]) => {
  const [u, v, s] = [2 * (y * c - z * b), 2 * (z * a - x * c), 2 * (x * b - y * a)];
  return [a + w * u + y * s - z * v, b + w * v + z * u - x * s, c + w * s + x * v - y * u];
};

/** The .mesh file of each part, by the name of the body, as far as the files hold them. */
export function drawings(files, main) {
  const out = {};
  try {
    const folder = main.replace(/[^/]*$/, ""); // the drawings are beside the design file
    for (const [name, body] of Object.entries(JSON.parse(files[main]).bodies)) {
      const text = body.drawing && files[folder + body.drawing];
      if (text) out[name] = { ...JSON.parse(text), drawing: body.drawing };
    }
  } catch {
    // Not a design with drawings: nothing is known about its shapes.
  }
  return out;
}

const AXES = ["X", "Y", "Z"];
const alongWords = (axis) => {
  const at = axis.findIndex((v) => Math.abs(v) > 0.999);
  return at < 0 ? "slanting" : `along ${AXES[at]}`;
};

/** The round faces of the named parts, where they stand: what an axis can be taken from. */
export function cylinders(design, meshes, names) {
  const out = [];
  for (const name of names) {
    const body = design.bodies.find((b) => b.name === name);
    for (const row of meshes[name]?.cylinders ?? []) {
      const [ox, oy, oz, ax, ay, az, radius, start, end, hole] = row;
      const { pos, quat } = body.placement;
      const axis = turn(quat, [ax, ay, az]);
      const origin = turn(quat, [ox, oy, oz]).map((v, k) => v + pos[k]);
      const at = origin.map((v, k) => v + (axis[k] * (start + end)) / 2);
      out.push({
        part: name, hole: Boolean(hole), radius, at, axis, length: end - start,
        text: `${cap(nice(name))}: ${hole ? "hole" : "round"} ${+(2 * radius).toFixed(2)} mm, ${alongWords(axis)}`,
      });
    }
  }
  return out;
}

/** The cylinder of `list` whose surface is nearest to a point of the model. */
export function nearest(list, point) {
  let [best, found] = [Infinity, -1];
  list.forEach((c, i) => {
    const d = point.map((v, k) => v - c.at[k]);
    const along = d.reduce((s, v, k) => s + v * c.axis[k], 0);
    const out = Math.hypot(...d.map((v, k) => v - along * c.axis[k]));
    const off = Math.hypot(out - c.radius, Math.max(0, Math.abs(along) - c.length / 2));
    if (off < best) [best, found] = [off, i];
  });
  return found;
}

// ---------------------------------------------------------------- reading the file

const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function box(label, className = "") {
  const dialog = document.createElement("dialog");
  dialog.className = `save-dialog ${className}`;
  dialog.setAttribute("aria-label", label);
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove());
  return dialog;
}

function saveText({ name, text }) {
  const link = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob([text], { type: "text/plain" })), download: name,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/** What to do in SolidWorks, and what comes across. */
export function showFromSolidWorks(open) {
  const dialog = box("From SolidWorks", "im-help");
  dialog.innerHTML = `<form method="dialog"><h2>From SolidWorks</h2>
    <ol class="im-how">
      <li>Open the assembly in SolidWorks.</li>
      <li>Choose <strong>File, Save As</strong>, and as the type <strong>STEP AP214 (*.step, *.stp)</strong>.</li>
      <li>Save it as one file, and open that file here.</li>
    </ol>
    <section class="im-macro"><h3>For the mates, materials and masses too</h3>
      <p>A macro writes them to <span class="mono">name.mates.json</span> beside your assembly. It changes nothing in the model.</p>
      <ol class="im-how">
        <li><button type="button" class="btn" data-im="macro">Save the macro</button></li>
        <li>In SolidWorks, with the assembly open and saved: <strong>Tools, Macro, Run</strong>, and pick <span class="mono">beachmark3d-mates.swb</span>.</li>
        <li>Open the STEP file and the .mates.json here together: pick both, or drop both.</li>
      </ol>
      <p class="small near">The macro has not yet been run in SolidWorks. It was written from SolidWorks' API help, and what
        it writes is checked against the shapes. A .swb file is plain text: you can read it before you run it.</p></section>
    <div class="im-cross">
      <section><h3>Comes across</h3><ul>
        <li>The tree of parts and their names</li><li>Where each part is</li><li>Units</li>
        <li>Exact holes, shafts and flat faces</li><li>Colours</li></ul></section>
      <section><h3>Does not</h3><ul>
        <li><strong>Mates.</strong> Without the macro, joints are proposed from the shapes.</li>
        <li>Materials, without the macro</li><li>Sizes that can be changed</li><li>Motors and loads</li></ul></section>
    </div>
    <p class="quiet small">.sldasm and .sldprt files cannot be read. The file stays on this computer.</p>
    <div class="actions"><button class="btn plain" value="">Close</button>${
      open ? '<button class="btn primary" value="open">Choose a STEP file</button>' : ""}</div></form>`;
  dialog.addEventListener("click", async ({ target }) => {
    if (target.closest("[data-im=macro]")) saveText(await post("solidworks_macro", {}));
  });
  dialog.addEventListener("close", () => dialog.returnValue === "open" && open());
  dialog.showModal();
}

/** A part's name without its place among copies: "side.arm[2]" is "arm". */
const stem = (name) => name.split(".").at(-1).replace(/\[\d+\]$/, "");

const FRAME_NAMES = /(^|[^a-z])(frame|base|housing|chassis|mount|ground|stand)([^a-z]|$)/;
/** 1 for a part whose name says that it is what stands still. */
export const framed = (name) => (FRAME_NAMES.test(stem(name).toLowerCase()) ? 1 : 0);

/** Parts of one shape together: {key, names, material}. `material` is what all of them have
 *  ("" for none), or null where they differ, and then they are listed one by one. */
export function alikeParts(names, shapeOf, materialFor) {
  const groups = new Map();
  for (const name of names) {
    const key = shapeOf(name) ?? name;
    groups.set(key, [...(groups.get(key) ?? []), name]);
  }
  return [...groups].map(([key, list]) => {
    const given = new Set(list.map((n) => materialFor(n) ?? ""));
    return { key, names: list, material: given.size === 1 ? [...given][0] : null };
  });
}

/** Whether a file looks like a newer one of the design that is open: by its name, or because
 *  half of its parts or more are already there. */
export function sameAssembly(design, name, parts) {
  const bare = (s) => s.toLowerCase().replace(/\.(step|stp)$/, "").replace(/[ _-]*(v|rev)?[ _.-]*\d+$/, "");
  const there = new Set(design.bodies.map((b) => stem(b.name)));
  return bare(name) === bare(design.imported?.file ?? "") || parts.filter((p) => there.has(p.name)).length * 2 >= parts.length;
}

/** The list of parts, then the reading of their shapes, which can be stopped. */
function readStep(app, name, text, mates = null) {
  const dialog = box(`Open ${name}`, "im-read");
  const out = new Set(); // the parts to leave out
  // With an imported design open, this file may be a newer one of the same assembly.
  const old = app.state.design?.imported ? app.state.design : null;
  let keep = false; // whether that design is being updated
  let listed = null;
  let job = null;
  let closed = false;
  dialog.addEventListener("close", () => {
    closed = true;
    if (job) post("stop", { job }).catch(() => {});
  });
  const frame = (body, buttons) => {
    morph(dialog, `<form method="dialog"><h2>${esc(name)}</h2>${body}<div class="actions">${buttons}</div></form>`);
  };
  const cancel = '<button class="btn plain" value="">Cancel</button>';

  const failed = (words) => frame(
    `<p class="fails" role="alert">${esc(cap(words))}</p>
     <p class="quiet">Nothing was opened.</p>`,
    `${cancel.replace("Cancel", "Close")}<button type="button" class="btn" data-im="help">From SolidWorks</button>`);

  const alikeOld = () => Boolean(old) && sameAssembly(old, name, listed.parts);

  const list = (stopped) => {
    const { parts, writer, notes = [] } = listed;
    const chosen = parts.filter((p) => !out.has(p.name));
    const faces = chosen.reduce((sum, p) => sum + p.faces * p.count, 0);
    frame(`
      <p class="quiet">${esc([writer && !/^(none|unknown)$/i.test(writer) && `Saved by ${writer}`, count(parts.length, "part")].filter(Boolean).join(". "))}.
        Untick what has no work to do, such as labels or cables.</p>
      ${alikeOld() ? `<p><strong>This looks like a newer file of ${esc(cap(old.name))}.</strong> Updating keeps its joints, materials
        and setup where the parts still fit, and Undo takes it back.</p>` : ""}
      <div class="im-table" role="group" aria-label="Parts to read"><table>
        <thead><tr><th scope="col">Part</th><th scope="col">How many</th><th scope="col">Faces</th></tr></thead>
        <tbody>${parts.map((p) => `<tr data-key="${esc(p.name)}"><td><label class="check"><input type="checkbox" data-part="${esc(p.name)}"${
          out.has(p.name) ? "" : " checked"}><span>${esc(cap(p.name))}</span></label></td><td class="num">${p.count}</td><td class="num">${
          p.faces.toLocaleString("en-GB")}</td></tr>`).join("")}</tbody></table></div>
      ${mates ? `<p>Mates, materials and masses from <strong>${esc(mates.name)}</strong>.</p>`
      : `<label class="small quiet im-mates">Mates file from the SolidWorks macro, if you have one
        <input type="file" data-mates accept=".json"></label>`}
      ${notes.map((n) => `<p class="small near">${esc(cap(n))}</p>`).join("")}
      <p class="quiet small" role="status">${stopped ? "Stopped. Nothing was opened." : `${count(faces, "face")} to read.`}</p>`,
    alikeOld()
      ? `${cancel}<button type="button" class="btn" data-im="read"${chosen.length ? "" : " disabled"}>Open as a new one</button>
         <button type="button" class="btn primary" data-im="update"${chosen.length ? "" : " disabled"}>Update this design</button>`
      : `${cancel}<button type="button" class="btn primary" data-im="read"${chosen.length ? "" : " disabled"}>Read ${
        count(chosen.length, "part")}</button>`);
  };

  const reading = ({ share = null, words = "" }) => frame(`
      <p role="status">${esc(words || "Reading the shapes")}</p>
      <progress aria-label="Reading the shapes"${share === null ? "" : ` max="1" value="${share}"`}></progress>`,
    `<button type="button" class="btn" data-im="stop">Stop</button>`);

  async function ask() {
    frame('<p role="status">Reading the list of parts</p><progress aria-label="Reading"></progress>', cancel);
    const answer = await post("import_list", { name, text }).catch(() => null);
    if (closed) return;
    if (!answer?.ok) return failed(answer?.error ?? "the program behind this page does not answer.");
    listed = answer;
    list();
    (dialog.querySelector("[data-im=update]") ?? dialog.querySelector("[data-im=read]"))?.focus();
  }

  async function read() {
    const id = (job = crypto.randomUUID());
    reading({});
    dialog.querySelector("[data-im=stop]").focus();
    const follow = setInterval(async () => {
      const at = await post("progress", { job: id }).catch(() => null);
      if (job === id && !closed && at?.words) reading({ share: at.share ?? null, words: at.words });
    }, 400);
    const before = keep ? { files: app.state.files, main: app.state.main, loadcase: app.state.loadcase } : null;
    const answer = await (before
      // What was left out before stays out, along with anything unticked now.
      ? post("reimport", { name, text, mates, ...before, job: id,
        leave_out: out.size ? [...(old.imported.left_out ?? []), ...out] : null })
      : post("import", { name, text, mates, leave_out: [...out], job: id })).catch(() => null);
    clearInterval(follow);
    if (closed || job !== id) return;
    job = null;
    if (answer?.stopped) return list(true);
    if (!answer?.ok) return failed(answer?.error ?? "the program behind this page does not answer.");
    dialog.close();
    if (!before) return void await app.openImported(answer.files, answer.main);
    if (!await app.updateImported(answer.files, answer.loadcase, `Update from ${name}`)) return;
    app.reopened({ changes: answer.changes, matches: answer.matches, name, text, mates, before });
  }

  dialog.addEventListener("click", ({ target }) => {
    const act = target.closest("[data-im]")?.dataset.im;
    if (act === "read" || act === "update") {
      keep = act === "update";
      read();
    }
    if (act === "stop" && job) {
      post("stop", { job }).catch(() => {});
      target.closest("button").textContent = "Stopping";
    }
    if (act === "help") {
      dialog.close();
      showFromSolidWorks(() => document.querySelector("#picker").click());
    }
  });
  dialog.addEventListener("change", ({ target }) => {
    if (target.dataset.mates !== undefined && target.files[0]) {
      const file = target.files[0];
      return void file.text().then((found) => {
        mates = { name: file.name, text: found };
        list();
      });
    }
    if (!target.dataset.part) return;
    if (target.checked) out.delete(target.dataset.part);
    else out.add(target.dataset.part);
    list();
  });
  dialog.showModal();
  return ask();
}

// ---------------------------------------------------------------- the panel

const STEPS = [
  ["parts", "Parts"], ["ground", "Stands still"], ["joints", "Joints"],
  ["loose", "Loose parts"], ["materials", "Materials"], ["drive", "Drive"],
];
const STATES = { accepted: "Accepted", changed: "Changed", rejected: "Not a joint" };

/**
 * The steps from a read file to a design that can be tested, drawn in `root`, a pane of the frame.
 * The pane is there while something is drawn in it: closing the steps empties it. Returns {render}.
 */
export function createImport(app, root) {
  const doc = root.ownerDocument;
  const el = root;
  el.classList.add("im");

  let ui = fresh();
  let meshes = {};
  let read = null; // the files that `meshes` were read from
  let shown = ""; // what the view was last told to show

  function fresh() {
    return {
      step: null, open: null, row: null, hover: null, edit: null, gap: null, candidate: null,
      part: null, said: null, again: null, error: null, waiting: false, picking: false,
    };
  }

  const design = () => app.state.design;
  const proposals = () => design()?.proposals ?? [];
  const ground = () => groundOf(design()) ?? (design().imported?.ground || null);
  const loose = () => looseParts(design(), ground());
  const bare = () => design().bodies.filter((b) => !materialOf(app.state.loadcase, b));
  const driven = () => app.state.loadcase?.drive?.joint;
  const state = (p) => p.state ?? "open";

  const done = () => ({
    parts: true,
    ground: Boolean(ground()),
    joints: Boolean(ground()) && proposals().length > 0 && proposals().every((p) => state(p) !== "open"),
    loose: Boolean(ground()) && !loose().length,
    materials: !bare().length,
    drive: Boolean(driven()) && app.state.typed.has("drive.joint"),
  });
  const next = (from = null) => {
    const is = done();
    const order = STEPS.map(([id]) => id);
    const later = order.slice(from ? order.indexOf(from) + 1 : 1);
    return [...later, ...order.slice(1)].find((id) => !is[id] && id !== from) ?? null;
  };

  // ------------------------------------------------------------ the steps

  /** What the SolidWorks file gave, and everything in it that was not used. */
  const fromMates = () => {
    const said = design().imported?.mates;
    if (!said) return "";
    const fixed = said.fixed.map(nice).join(", ");
    return `<h3>From SolidWorks</h3>
      <p>${esc(count(said.read, "mate"))} read from <strong>${esc(said.file)}</strong>.${fixed ? ` Fixed there: ${esc(fixed)}.` : ""}</p>
      ${said.notes.length ? `<ul class="im-notes">${said.notes.map((n) => `<li>${esc(cap(nice(n)))}</li>`).join("")}</ul>`
      : '<p class="quiet">Every mate was used.</p>'}`;
  };

  const partsStep = () => {
    const gaps = design().bodies.flatMap((b) => (meshes[b.name]?.gaps ?? []).map((g, i) => ({ part: b.name, i, ...g })));
    const { remarks = [], left_out: gone = [] } = design().imported ?? {};
    const notes = [...remarks.map(nice), ...gone.map((n) => `${nice(n)} was left out`)];
    return `
      ${fromMates()}<p class="im-lead">${esc(count(design().bodies.length, "part"))} read from
        <strong>${esc(design().imported?.file ?? design().name)}</strong>. ${design().imported?.mates
          ? "The joints are proposed from your mates: you accept each one."
          : "Mates are not in a STEP file, so you decide what moves."}</p>
      ${gaps.length ? `<h3>Could not be read</h3><ul class="im-list">${gaps.map((g) => `
        <li data-key="gap ${esc(g.part)} ${g.i}"><button type="button" class="im-item" data-gap="${esc(g.part)}|${g.i}" aria-pressed="${ui.gap === `${g.part}|${g.i}`}">
          <span><strong>${esc(cap(nice(g.part)))}</strong>: ${esc(g.what)}</span>
          <span class="small quiet">${esc(cap(g.effect))}. Show</span></button></li>`).join("")}</ul>
        <p class="small quiet">A part with a face missing has no weight of its own: give its mass under Parts, or
          drop an STL of it on the window.</p>`
      : '<p class="quiet">Every face was read.</p>'}
      ${notes.length ? `<h3>Remarks</h3><ul class="im-notes">${notes.map((n) => `<li>${esc(cap(n))}</li>`).join("")}</ul>` : ""}`;
  };

  /** Parts that could be the frame, those that touch most others first. */
  const candidates = () => {
    const touches = new Map(design().bodies.map((b) => [b.name, 0]));
    for (const p of proposals()) for (const name of p.parts) touches.set(name, (touches.get(name) ?? 0) + 1);
    const likely = design().imported?.likely_ground; // what the finder would hold still
    return [...touches].filter(([name]) => design().bodies.some((b) => b.name === name))
      .sort((a, b) => (b[0] === likely) - (a[0] === likely) || b[1] - a[1] || framed(b[0]) - framed(a[0]));
  };

  const groundStep = () => {
    const now = ground();
    const list = candidates();
    const chosen = ui.candidate ?? now ?? (list[0]?.[1] ? list[0][0] : null); // nothing where nothing is known
    return `
      <h3>What stands still?</h3>
      <p class="quiet">Click the part in the view, or pick it here. Everything else is measured from it.</p>
      <div class="im-list im-radios" role="radiogroup" aria-label="The part that stands still">${list.map(([name, n], i) => `
        <label class="im-item" data-key="${esc(name)}" data-show="${esc(name)}">
          <input type="radio" name="im-ground" value="${esc(name)}"${name === chosen ? " checked" : ""}>
          <span class="grow clip">${esc(cap(nice(name)))}</span>
          <span class="small quiet">${n ? `in ${count(n, "proposed joint")}${i === 0 && !now ? ", offered first" : ""}` : "in none proposed"}</span>
        </label>`).join("")}</div>
      <button type="button" class="btn" data-im="ground" data-part="${esc(chosen ?? "")}"${chosen ? "" : " disabled"}>${
        chosen ? `${esc(cap(nice(chosen)))} stands still` : "Pick the part that stands still"}</button>`;
  };

  // A joint that a newer file left in doubt says why, in the words of the change.
  /** What the last update said, while the design is still of that file. */
  const newer = () => (ui.newer && ui.newer.sha1 === design().imported?.sha1 ? ui.newer : null);
  const rows = () => {
    const doubts = new Set((newer()?.changes ?? []).filter((c) => c.status === "look").map((c) => c.proposal));
    return orderRows(proposals().map((p) => ({ ...p, look: doubts.has(p.id) })));
  };
  const current = () => rows().find((p) => p.id === ui.row) ?? rows().find((p) => state(p) === "open") ?? rows()[0];

  const swatch = (i) => `<i class="im-swatch" style="background:${COLOURS[i]}"></i>`;

  const detail = (p) => {
    const moves = moverOf(design(), ground(), p.parts, p.holder, p.kind);
    const other = p.parts.find((q) => q !== moves);
    const is = state(p);
    const same = ui.again?.id === p.id ? alike(proposals(), ui.again.was) : [];
    const holders = is === "open" && p.holders?.length > 1 ? p.holders : [];
    const off = ground() ? "" : " disabled";
    const accept = holders.length
      ? holders.map((name) => `<button type="button" class="btn" data-im="hold" data-part="${esc(name)}"${off}>Held by ${esc(nice(name))}</button>`).join("")
      : p.kind ? `<button type="button" class="btn" data-im="accept" data-tip="Accept" data-keys="Enter"${off}>Accept</button>` : "";
    return `<div class="im-detail">
      <p class="im-pair"><span>${swatch(1)}${esc(nice(moves))}</span><span>${swatch(0)}${esc(nice(other))}</span></p>
      <p class="small">${esc(cap(nice(p.why ?? "")))}</p>
      <p class="small quiet">${esc((design().imported?.mates ? MATE_TRUST : TRUST)[p.trust] ?? "")}.</p>
      <div class="im-acts">
        ${is === "open"
          ? `${accept}
             <button type="button" class="btn" data-im="change" data-keys="C">${p.kind ? "Change" : "Say what it is"}</button>
             <button type="button" class="btn plain" data-im="reject" data-keys="N"${off}>Not a joint</button>`
          : `<button type="button" class="btn" data-im="change" data-keys="C">Change</button>
             <button type="button" class="btn plain" data-im="reopen">Ask again</button>`}
      </div>
      ${same.length ? `<button type="button" class="link small" data-im="same">Do the same for the ${same.length} like it</button>` : ""}
    </div>`;
  };

  const editor = () => {
    const e = ui.edit;
    const names = design().bodies.map((b) => b.name);
    const option = (value, text, on) => `<option value="${esc(value)}"${on ? " selected" : ""}>${esc(text)}</option>`;
    const part = (key, label, i) => `<label class="im-field">${swatch(i)}<span>${label}</span>
      <select class="select" data-edit="${key}">${names.map((n) => option(n, cap(nice(n)), n === e[key])).join("")}</select></label>`;
    const round = cylinders(design(), meshes, [e.a, e.b]);
    const same = (c) => String([c.at, c.axis]) === String([e.axis?.at, e.axis?.axis]);
    const own = e.axis && !round.some(same);
    return `<form class="im-edit" aria-label="${e.id ? "Change the joint" : "Add a joint"}">
      <h3>${e.id ? "Change the joint" : "Add a joint"}</h3>
      <label class="im-field"><span>Kind</span><select class="select" data-edit="kind">
        ${e.kind ? "" : option("", "choose a kind", true)}${Object.entries(KINDS).map(([k, text]) => option(k, text, k === e.kind)).join("")}</select></label>
      ${part("b", "Part", 1)}${part("a", e.kind === "fixed" ? "Held by" : "On", 0)}
      ${e.kind === "fixed" ? "" : `<label class="im-field"><span>Axis</span><select class="select" data-edit="axis">
        ${e.axis ? (own ? option("keep", "as proposed", true) : "") : option("", "choose an axis", true)}
        ${round.map((c, i) => option(String(i), c.text, i === round.findIndex(same))).join("")}</select></label>
      <button type="button" class="btn" data-im="pick"${round.length ? "" : " disabled"}>Pick a hole or pin in the view</button>
      ${round.length ? "" : '<p class="small near">Neither part has a round face.</p>'}`}
      ${e.kind === "fixed" ? "" : `<label class="im-field"><span>Pin fixed in</span><select class="select" data-edit="holder">
        ${option("", "as the shapes say", !e.holder)}${[e.a, e.b].map((n) => option(n, cap(nice(n)), n === e.holder)).join("")}</select></label>`}
      <div class="im-acts">
        <button type="button" class="btn" data-im="save"${
          e.kind && e.a !== e.b && (e.kind === "fixed" || e.axis) && ground() ? "" : " disabled"}>Use this joint</button>
        <button type="button" class="btn plain" data-im="cancel">Cancel</button></div>
      ${e.a === e.b ? '<p class="small near">A joint needs two parts.</p>' : ""}
    </form>`;
  };

  const jointsStep = () => {
    if (ui.edit) return editor();
    const list = rows();
    const add = '<button type="button" class="btn plain" data-im="add">Add a joint</button>';
    const first = ground() ? "" : `<p class="near">Say <button type="button" class="link near" data-step="ground">what stands still</button> first.</p>`;
    if (!list.length) {
      return `<div class="im-none"><h3>No joints found</h3>
        <p>No pin sits in a hole and no part is held by a bolt, as the parts are placed in this file.</p>
        <p class="quiet">Check in SolidWorks that the pins are drawn and mated into their holes, then save the STEP
          file again. Or say yourself what moves.</p>${first}${add}</div>`;
    }
    const open = list.filter((p) => state(p) === "open");
    const sure = likelyOpen(list);
    const n = (trust) => open.filter((p) => p.trust === trust).length;
    const now = current();
    const summary = open.length
      ? ["ask", "check", "likely"].filter(n).map((t) => `${n(t)} ${t === "ask" ? "to ask" : t === "check" ? "to check" : "likely"}`).join(", ")
      : "All decided";
    return `${first}${keptList()}
      <div class="im-sum"><p><strong>${esc(summary)}</strong><span class="quiet small">, ${list.length - open.length} of ${list.length} decided</span></p>
        ${sure.length ? `<button type="button" class="btn" data-im="likely"${ground() ? "" : " disabled"}>Accept the ${
          count(sure.length, "likely one")}</button>` : ""}</div>
      <ul class="im-rows" role="listbox" aria-label="Proposed joints" aria-activedescendant="">${list.map((p) => {
        const on = p.id === now?.id;
        return `<li data-key="${esc(p.id)}" class="im-row${on ? " on" : ""} ${state(p)}">
          <button type="button" role="option" class="im-head" data-row="${esc(p.id)}" aria-selected="${on}" tabindex="${on ? 0 : -1}">
            <span class="im-trust t-${esc(p.trust)}">${esc(cap(p.trust))}</span>
            <span class="im-words"><span>${esc(sentence(p, design(), ground()))}</span>
              <span class="small quiet">${esc(KINDS[p.kind] ?? "Kind not known")}${STATES[p.state] ? `, <strong>${STATES[p.state].toLowerCase()}</strong>` : ""}</span></span>
          </button>${on ? detail(p) : ""}</li>`;
      }).join("")}</ul>
      <div class="im-after">${add}<span class="quiet small">↑ ↓ step, Enter accept, C change, N not a joint</span></div>`;
  };

  /** What a newer file of the assembly kept of the work done on the one before, and what no
   *  longer fits, which is listed first. */
  const keptList = () => {
    const said = newer();
    if (!said) return "";
    const kept = said.changes.filter((c) => c.what === "joint" && c.status !== "look").length;
    const look = said.changes.filter((c) => c.status === "look");
    const moved = said.changes.filter((c) => c.status === "moved");
    const line = (c) => `<li><strong>${esc(cap(nice(c.name)))}</strong>: ${esc(c.words)}</li>`;
    // A match is a guess by shape, put as a question while nothing else has been done since.
    const asks = said.files === app.state.files ? said.matches : [];
    return `<section class="im-kept" aria-label="From the file before">
      <p><strong>${count(kept, "joint")} kept</strong>${look.length ? `, ${look.length} need${look.length === 1 ? "s" : ""} a look` : ""}</p>
      ${asks.map((m, i) => `<div class="im-match"><p class="small">${esc(cap(nice(m.new)))} looks like the old ${esc(nice(m.old))}. Same part?</p>
        <button type="button" class="btn" data-im="match" data-match="${i}">Same part</button>
        <button type="button" class="btn plain" data-im="differ" data-match="${i}">No</button></div>`).join("")}
      ${look.length ? `<ul class="small near">${look.map(line).join("")}</ul>` : ""}
      ${moved.length ? `<details><summary class="small">${moved.length} changed with the drawing</summary><ul class="small quiet">${
        moved.map(line).join("")}</ul></details>` : ""}</section>`;
  };

  /** The newer file read again, with a part said to be an old one under a new name. It takes
   *  the place of the update before, so that one Undo still takes back the whole. */
  async function match(button) {
    const { name, text, mates, before, matches, said = {} } = ui.newer;
    const one = matches[button.dataset.match];
    const all = { ...said, [one.old]: one.new };
    [ui.waiting, ui.said] = [true, null];
    render();
    const answer = await post("reimport", { name, text, mates, ...before, matches: all }).catch(() => null);
    ui.waiting = false;
    if (!answer?.ok) return render(),  app.say(answer?.error ?? "The program behind this page does not answer");
    app.undo();
    if (!await app.updateImported(answer.files, answer.loadcase, `Update from ${name}`)) return;
    app.reopened({ changes: answer.changes, matches: answer.matches, name, text, mates, before, said: all });
  }

  const looseStep = () => {
    if (ui.edit) return editor();
    if (!ground()) return `<p class="near">Say <button type="button" class="link near" data-step="ground">what stands still</button> first.</p>`;
    const list = loose();
    if (!list.length) return `<h3>Every part is held</h3><p class="quiet">Each part is joined to ${esc(nice(ground()))}, directly or through others.</p>`;
    return `<h3>${esc(count(list.length, "part"))} ${list.length === 1 ? "is" : "are"} not held</h3>
      <p class="quiet">Nothing accepted ties ${list.length === 1 ? "it" : "them"} to ${esc(nice(ground()))}. The test stays shut until
        each is joined or left out. Accepting more joints may hold them.</p>
      <ul class="im-list">${list.map((name) => `<li class="im-item im-loose" data-key="${esc(name)}" data-show="${esc(name)}">
        <span class="grow clip">${esc(cap(nice(name)))}</span>
        <button type="button" class="btn" data-im="join" data-part="${esc(name)}">Join</button>
        <button type="button" class="btn plain" data-im="leave" data-part="${esc(name)}">Leave out</button></li>`).join("")}</ul>`;
  };

  const materialSelect = (label, value, attribute) => `<select class="select" aria-label="${esc(label)}" ${attribute}>
    ${value ? "" : '<option value="">no material</option>'}${(app.state.schema?.materials ?? []).map(({ name }) =>
      `<option value="${esc(name)}"${name === value ? " selected" : ""}>${esc(nice(name))}</option>`).join("")}</select>`;

  const materialsStep = () => {
    const none = bare();
    return `<h3>Materials</h3>
      <p class="quiet">A STEP file has none, and nothing is guessed from a colour or a name.</p>
      ${none.length > 1 ? `<label class="im-field im-all"><span>All ${none.length} without one</span>${
        materialSelect("Material for every part without one", "", "data-all-material")}</label>` : ""}
      <div class="im-mats">${materialRows()}</div>`;
  };

  /** The parts of one shape as they are listed in the materials step. */
  const shapes = () => alikeParts(design().bodies.map((b) => b.name), (n) => meshes[n]?.drawing,
    (n) => materialOf(app.state.loadcase, design().bodies.find((b) => b.name === n)));

  const materialRows = () => {
    const one = (name, value) => `<label class="im-field" data-key="${esc(name)}" data-show="${esc(name)}">
      <span class="clip">${esc(cap(nice(name)))}</span>${materialSelect(`Material of ${nice(name)}`, value, `data-material="${esc(name)}"`)}</label>`;
    return shapes().map(({ key, names, material }) => {
      if (names.length === 1 || material === null || ui.apart?.has(key)) {
        return names.map((n) => one(n, materialOf(app.state.loadcase, design().bodies.find((b) => b.name === n)))).join("");
      }
      const called = `${cap(nice(stem(names[0])))}, ${names.length} of them`;
      return `<div class="im-alike" data-key="${esc(key)}"><label class="im-field" data-show="${esc(names[0])}">
        <span class="clip">${esc(called)}</span>${materialSelect(`Material of ${called}`, material, `data-group="${esc(key)}"`)}</label>
        <button type="button" class="link small" data-im="apart" data-group="${esc(key)}">Choose for each</button></div>`;
    }).join("");
  };

  const jointWords = (j) => `${cap(nice(j.child))} ${VERBS[j.kind] ?? "moves on"} ${nice(j.parent)}`;

  const driveStep = () => {
    const moving = design().joints.filter((j) => j.kind !== "fixed" && j.parent !== "world");
    return `<h3>What does the motor move?</h3>
      ${moving.length ? `<p class="quiet">One joint is driven. Speed, loads and life are set in the setup.</p>
        <select class="select" aria-label="Driven joint" data-drive>${driven() ? "" : '<option value="">choose a joint</option>'}
          ${moving.map((j) => `<option value="${esc(j.name)}"${j.name === driven() ? " selected" : ""}>${esc(jointWords(j))}</option>`).join("")}</select>
        ${driven() && !app.state.typed.has("drive.joint") ? `<p class="small near">A guess: choose it to confirm.</p>
        <button type="button" class="btn" data-im="drive">Use this joint</button>` : ""}
        <button type="button" class="btn" data-im="setup"${driven() ? "" : " disabled"}>Open the setup</button>`
      : `<p class="near">No joint that moves has been accepted. <button type="button" class="link near" data-step="joints">Look at the joints</button></p>`}`;
  };

  const VIEWS = { parts: partsStep, ground: groundStep, joints: jointsStep, loose: looseStep, materials: materialsStep, drive: driveStep };

  // ------------------------------------------------------------ drawing the panel and the model

  function summaryLine() {
    const n = proposals().filter((p) => ["accepted", "changed"].includes(state(p))).length;
    const open = proposals().filter((p) => state(p) === "open").length;
    const left = ground() ? loose().length : 0;
    return [count(n, "joint"), open && `${open} undecided`, left && `${left} not held`, !ground() && "nothing stands still"]
      .filter(Boolean).join(", ");
  }

  function render() {
    const imported = design()?.imported;
    if (!imported) return empty();
    if (read !== app.state.files) [meshes, read] = [drawings(app.state.files, app.state.main), app.state.files];
    ui.step ??= next() ?? "drive";
    ui.open ??= Boolean(next());
    const is = done();
    if (!ui.open) return empty();
    const following = next(ui.step);
    morph(el, `
      <div class="pane-head"><h2 class="grow clip">Joints from SolidWorks</h2>
        <button type="button" class="btn plain" data-im="close">Close</button></div>
      <nav class="im-steps" aria-label="Steps">${STEPS.map(([id, label], i) => `<button type="button" data-step="${id}"
        class="${is[id] ? "is-done" : ""}"${id === ui.step ? ' aria-current="step"' : ""}><i>${is[id] ? "✓" : i + 1}</i><span>${label}</span></button>`).join("")}</nav>
      ${ui.error ? `<p class="im-error" role="alert">${esc(cap(ui.error))}</p>` : ""}
      <div class="im-body scroll" data-key="body ${ui.step}"${ui.waiting ? ' aria-busy="true"' : ""}>${VIEWS[ui.step]()}</div>
      <div class="im-said" role="status">${ui.waiting ? "<span>Working it out</span>"
        : ui.said ? `<span class="grow">${esc(ui.said)}</span><button type="button" class="link" data-im="undo">Undo</button>` : ""}</div>
      <div class="im-foot">
        <span class="grow quiet small">${esc(summaryLine())}</span>
        <button type="button" class="btn" data-im="next">${
          following ? `Next: ${STEPS.find(([id]) => id === following)[1].toLowerCase()}` : "Go to the setup"}</button>
      </div>`);
    view();
  }

  function empty() {
    el.replaceChildren();
    view();
  }

  /** The pane brought into sight, from wherever the person is. */
  function reveal() {
    app.go?.("design");
    app.layout?.open("import");
  }

  app.showJoints = () => {
    ui.open = true;
    render();
    reveal();
  };

  /** What the model is to show for the step that is open. */
  function picture() {
    if (!design()?.imported || !ui.open) return null;
    const pair = (moves, other, kind, axis) => ({
      parts: [other, moves].filter(Boolean),
      colours: COLOURS,
      moving: [...tied(design().joints.filter((j) => j.kind === "fixed" && j.parent !== "world"
        && j.parent !== other && j.child !== other), [moves])].filter((n) => n !== ground()),
      turn: kind === "revolute" || kind === "cylindrical",
      slide: kind === "prismatic" || kind === "cylindrical",
      axis: kind === "fixed" ? null : axis,
    });
    if (ui.edit && (ui.step === "joints" || ui.step === "loose")) {
      return pair(ui.edit.b, ui.edit.a, ui.edit.kind, ui.edit.axis);
    }
    if (ui.step === "joints") {
      const p = rows().find((q) => q.id === ui.hover) ?? current();
      if (!p) return null;
      const moves = moverOf(design(), ground(), p.parts, p.holder, p.kind);
      const axis = p.kind && p.at && p.axis ? { at: p.at.map((v) => 1000 * v), axis: p.axis } : null;
      return pair(moves, p.parts.find((q) => q !== moves), p.kind, axis);
    }
    const one = (name, colour = 1) => (name ? { parts: [name], colours: [COLOURS[colour]], moving: [] } : null);
    if (ui.step === "loose") {
      const names = ui.hover ? [ui.hover] : ground() ? loose() : [];
      return names.length ? { parts: names, colours: names.map(() => COLOURS[1]), moving: [] } : null;
    }
    if (ui.step === "materials") {
      const name = ui.hover ?? ui.part;
      const names = shapes().find((g) => g.names.includes(name) && !ui.apart?.has(g.key) && g.material !== null)?.names;
      return names ? { parts: names, colours: names.map(() => COLOURS[1]), moving: [] } : one(name);
    }
    if (ui.step === "ground") {
      const [first, joints] = candidates()[0] ?? [];
      return one(ui.hover ?? ui.candidate ?? ground() ?? (joints ? first : null), 0);
    }
    if (ui.step === "parts" && ui.gap) {
      const [name, i] = ui.gap.split("|");
      const gap = meshes[name]?.gaps[i];
      const found = one(name);
      // Where the file says which triangles stand in for the faces, they are hatched.
      if (gap?.triangles) found.faces = { name, ...unpack(meshes[name]), ranges: gap.triangles };
      return found;
    }
    return null;
  }

  function view() {
    const spec = app.viewer ? picture() : null;
    const key = spec ? JSON.stringify([spec.parts, spec.moving, spec.turn, spec.slide, spec.axis, spec.faces?.ranges]) : "";
    if (key === shown) return;
    shown = key;
    app.viewer?.showPair(spec && { ...spec, look: spec.parts.length === 2 });
    if (spec && app.clock.playing) app.clock.set({ playing: false });
  }

  // ------------------------------------------------------------ deciding

  async function decide(answers, label, more = {}) {
    if (ui.waiting) return false;
    ui.waiting = true;
    ui.error = null;
    render();
    const ok = await app.decide(answers, label, { ground: ground(), ...more });
    ui.waiting = false;
    if (ok) say(label);
    render();
    return ok;
  }

  const byId = (id) => proposals().find((p) => p.id === id);

  /** Accept, reject or open again the row in hand, and go on to the next open one. */
  async function answer(id, what, holder = null) {
    const p = byId(id);
    if (!p || !ground() || (what === "accepted" && !p.kind)) return;
    const after = rows().filter((q) => q.id !== id && state(q) === "open");
    const at = rows().findIndex((q) => q.id === id);
    const then = after.find((q) => rows().indexOf(q) > at) ?? after[0];
    const words = { accepted: "Accepted", rejected: "Not a joint", open: "To be asked again" }[what];
    const given = { state: what, ...(holder ? { holder } : {}) };
    const said = sentence(holder ? { ...p, parts: [holder, p.parts.find((n) => n !== p.holder)], holder } : p, design(), ground());
    if (!await decide({ [id]: given }, `${words}: ${said}`)) return;
    const same = what === "open" ? [] : alike(proposals(), p);
    ui.again = same.length && !holder ? { id, was: p, what: { state: what } } : null;
    ui.row = same.length ? id : then?.id ?? id;
    render();
    focusRow();
  }

  const focusRow = () => el.querySelector(".im-row.on .im-head")?.focus();

  function step(by) {
    const list = rows();
    const at = list.indexOf(current());
    ui.row = list[by === "first" ? 0 : by === "last" ? list.length - 1
      : Math.min(list.length - 1, Math.max(0, at + by))]?.id;
    [ui.hover, ui.again] = [null, null];
    render();
    focusRow();
    el.querySelector(".im-row.on")?.scrollIntoView({ block: "nearest" });
  }

  function edit(p, partName) {
    const has = p?.at && p?.axis;
    const b = p ? moverOf(design(), ground(), p.parts, p.holder, p.kind) : partName ?? design().bodies[1]?.name;
    const a = p ? p.parts.find((q) => q !== b) : ground() && ground() !== b ? ground() : design().bodies[0]?.name;
    ui.edit = {
      id: p?.id ?? null, kind: p?.kind || (p ? "" : "fixed"), a, b, holder: p?.holder ?? "",
      axis: has ? { at: p.at.map((v) => 1000 * v), axis: p.axis } : null,
    };
    render();
    el.querySelector("[data-edit=kind]")?.focus();
  }

  async function save() {
    const e = ui.edit;
    let id = e.id;
    for (let i = 1; !id || (!e.id && byId(id)); i++) id = `u${i}`;
    const holder = e.kind === "fixed" ? e.a : e.holder;
    const answer = { state: "changed", kind: e.kind, parts: [e.a, e.b], ...(holder ? { holder } : {}) };
    if (e.axis && e.kind !== "fixed") Object.assign(answer, { at: e.axis.at.map((v) => v / 1000), axis: e.axis.axis });
    const p = byId(id);
    ui.edit = null;
    if (await decide({ [id]: answer }, `${e.id ? "Changed" : "Added"}: ${sentence({ parts: [e.a, e.b], kind: e.kind }, design(), ground())}`)) {
      const same = p ? alike(proposals(), p) : [];
      ui.again = same.length ? { id, was: p, what: { state: "changed", kind: e.kind } } : null;
      ui.row = id;
      render();
      focusRow();
    } else {
      ui.edit = e;
      render();
    }
  }

  function same() {
    const { was, what } = ui.again;
    const answers = Object.fromEntries(alike(proposals(), was).map((q) => [q.id, what]));
    const n = Object.keys(answers).length;
    ui.again = null;
    return decide(answers, `The same for ${count(n, "joint")}`);
  }

  /** The pick is ended by asking for it again, as the view has it. */
  const stopPick = () => ui.picking && app.emit("pick", { want: "body" });

  function pickAxis() {
    if (ui.picking) return stopPick();
    const e = ui.edit;
    ui.picking = true;
    app.emit("pick", {
      want: "body",
      words: "Click the hole or pin that the joint turns or slides on",
      done(ref) {
        ui.picking = false;
        if (!ref || ui.edit !== e) return;
        const round = cylinders(design(), meshes, [e.a, e.b]).filter((c) => c.part === ref.name);
        const hit = app.viewer.lastHit;
        const found = hit ? round[nearest(round, [hit.x, hit.y, hit.z])] : null;
        if (found) e.axis = { at: found.at, axis: found.axis };
        render();
      },
    });
  }

  function choose(to) {
    stopPick();
    [ui.step, ui.edit, ui.hover, ui.gap, ui.again, ui.open] = [to, null, null, null, null, true];
    render();
    if (to === "joints") focusRow();
  }

  const ACTS = {
    close: () => ((ui.open = false), render()),
    next() {
      const to = next(ui.step);
      if (to) return choose(to);
      ui.open = false;
      render();
      app.emit("ask", { path: "drive.speed" });
    },
    undo: () => ((ui.said = null), app.undo()),
    async ground(button) {
      const name = button.dataset.part;
      ui.candidate = null;
      if (await decide({}, `${cap(nice(name))} stands still`, { ground: name })) choose(next("ground") ?? "joints");
    },
    async likely() {
      const ids = likelyOpen(proposals());
      ui.again = null;
      const answers = Object.fromEntries(ids.map((id) => [id, { state: "accepted" }]));
      if (!await decide(answers, `Accepted ${count(ids.length, "likely joint")}`)) return;
      ui.row = null; // on to the first that is still open
      render();
      focusRow();
    },
    accept: () => answer(current().id, "accepted"),
    hold: (button) => answer(current().id, "accepted", button.dataset.part),
    reject: () => answer(current().id, "rejected"),
    reopen: () => answer(current().id, "open"),
    change: () => edit(current()),
    add: () => edit(null),
    join: (button) => edit(null, button.dataset.part),
    leave: (button) => decide({}, `Left out ${nice(button.dataset.part)}`, { leave_out: [button.dataset.part] }),
    // The joint offered is the one already set, so what confirms it is the mark that a
    // person gave it.
    drive() {
      app.setLoadcase("drive.joint", driven());
      app.state.typed.add("drive.joint");
      app.emit("loadcase");
    },
    cancel: () => (stopPick(), (ui.edit = null), render(), focusRow()),
    save,
    same,
    pick: pickAxis,
    match,
    apart: (button) => ((ui.apart = new Set(ui.apart).add(button.dataset.group)), render()),
    differ: (button) => (ui.newer.matches.splice(button.dataset.match, 1), render()),
    setup: () => ((ui.open = false), render(), app.emit("ask", { path: "drive.speed" })),
  };

  el.addEventListener("click", ({ target }) => {
    const button = target.closest("button");
    if (!button) return;
    if (button.dataset.step) return choose(button.dataset.step);
    if (button.dataset.row) {
      [ui.row, ui.hover, ui.again] = [button.dataset.row, null, null];
      return render();
    }
    if (button.dataset.gap) {
      ui.gap = ui.gap === button.dataset.gap ? null : button.dataset.gap;
      return render();
    }
    ACTS[button.dataset.im]?.(button);
  });

  el.addEventListener("change", ({ target }) => {
    const { edit: key, material, allMaterial } = target.dataset;
    if (target.name === "im-ground") ui.candidate = target.value;
    if (material !== undefined && target.value) {
      const { edits, label } = materialEdits(design(), app.state.loadcase, material, target.value);
      app.change(edits, label);
    }
    if (target.dataset.group !== undefined && target.value) {
      const names = shapes().find((g) => g.key === target.dataset.group)?.names ?? [];
      const edits = names.flatMap((n) => materialEdits(design(), app.state.loadcase, n, target.value).edits);
      app.change(edits, `${count(names.length, "part")} in ${nice(target.value)}`);
    }
    if (allMaterial !== undefined && target.value) {
      const edits = bare().flatMap((b) => materialEdits(design(), app.state.loadcase, b.name, target.value).edits);
      app.change(edits, `${count(bare().length, "part")} in ${nice(target.value)}`);
    }
    if (target.dataset.drive !== undefined && target.value) app.setLoadcase("drive.joint", target.value);
    if (key) {
      const e = ui.edit;
      if (key === "axis") {
        const found = cylinders(design(), meshes, [e.a, e.b])[target.value];
        e.axis = found ? { at: found.at, axis: found.axis } : e.axis;
      } else {
        e[key] = target.value;
        if ((key === "a" || key === "b") && ![e.a, e.b].includes(e.holder)) e.holder = "";
        if (key === "a" || key === "b") e.axis = null;
      }
    }
    render();
  });
  el.addEventListener("submit", (e) => e.preventDefault());

  // Pointing at a row or a part shows it, and leaving it goes back to the one in hand.
  const hovered = (target) => target.closest?.("[data-row], [data-show]");
  el.addEventListener("pointerover", ({ target }) => {
    const at = hovered(target);
    const name = at?.dataset.row ?? at?.dataset.show ?? null;
    if (name === ui.hover) return;
    ui.hover = name;
    view();
  });
  el.addEventListener("pointerleave", () => ((ui.hover = null), view()));
  el.addEventListener("focusin", ({ target }) => {
    const name = hovered(target)?.dataset.show;
    if (name) [ui.part, ui.hover] = [name, null];
    view();
  });

  el.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && ui.edit && !ui.picking) {
      e.stopPropagation();
      return ACTS.cancel();
    }
    if (!e.target.matches?.(".im-head") || e.ctrlKey || e.metaKey || e.altKey) return;
    const by = { ArrowUp: -1, ArrowDown: 1, Home: "first", End: "last" }[e.key];
    const act = { Enter: "accept", c: "change", n: "reject", Delete: "reject" }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (by === undefined && !act) return;
    e.preventDefault();
    e.stopPropagation();
    if (by !== undefined) return step(by);
    ui.row = e.target.dataset.row;
    if (act === "change") return edit(current());
    // Enter does not answer for the person who could hold a pin.
    if (act === "accept" && current().holders?.length > 1) return el.querySelector("[data-im=hold]")?.focus();
    if (state(current()) === "open" && !e.repeat) ACTS[act]();
  });

  // ------------------------------------------------------------ what happens elsewhere

  app.importStep = (name, text, mates) => readStep(app, name, text, mates);
  app.reopened = (answer) => {
    ui.newer = { ...answer, sha1: design().imported?.sha1, files: app.state.files };
    say(`Updated from ${answer.name}`);
    [ui.step, ui.open] = ["joints", true];
    render();
    reveal();
  };

  app.blocked = () => {
    if (!design()?.imported) return null;
    const left = loose();
    if (ground() && !left.length) return null;
    choose(ground() ? "loose" : "ground");
    reveal();
    return ground()
      ? `Join or leave out ${left.length === 1 ? nice(left[0]) : `${left.length} parts that nothing holds`} first`
      : "Say what stands still first";
  };

  app.on("design", ({ fresh: opened } = {}) => {
    if (opened) {
      ui = fresh();
      [read, shown] = [null, ""];
      if (design()?.imported) queueMicrotask(reveal);
    }
    ui.edit = null;
    if (!design()?.imported || !follow()) render();
  });
  app.on("solids", () => {
    shown = ""; // the model was drawn anew, without what was shown
    view();
  });
  // Filled in without a step of its own: it belongs to the choice of material or of joint.
  function follow() {
    const edits = fromParts(design(), app.state.loadcase);
    if (!edits.length) return false;
    const loadcase = structuredClone(app.state.loadcase);
    for (const { path: [table, name, key], value } of edits) {
      loadcase[table][name][key] = value;
      app.state.typed.add(joinPath([table, name, key]));
    }
    app.state.loadcase = loadcase;
    app.emit("loadcase");
    return true;
  }

  app.on("loadcase", () => design()?.imported && !follow() && render());
  /** The line at the foot, with its Undo, stands only while its step is the last one. */
  function say(words) {
    [ui.said, ui.saidStep] = [words, app.lastStep()];
    render();
  }

  app.on("history", () => {
    if (ui.said && ui.saidStep !== app.lastStep()) {
      ui.said = null;
      render();
    }
  });
  app.on("error", (error) => {
    if (!design()?.imported) return;
    ui.error = error?.message;
    render();
  });
  app.on("result", (what) => {
    if (!what?.ran || !design()?.imported) return;
    ui.open = false;
    render();
  });
  // A click on a part in the view goes to what the step is about.
  app.on("select", (ref) => {
    if (!design()?.imported || !ui.open || ref?.kind !== "body" || ui.edit) return;
    if (ui.step === "ground") ui.candidate = ref.name;
    else if (ui.step === "joints") {
      const found = rows().find((p) => p.parts.includes(ref.name) && p.id !== ui.row);
      if (!found || current()?.parts.includes(ref.name)) return;
      ui.row = found.id;
    } else if (ui.step === "loose" || ui.step === "materials") ui.part = ref.name;
    else return;
    render();
  });
  return { render };
}
