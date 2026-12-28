// The drawing sheet: front, top, side and isometric views with hidden lines left out, true to a
// stated scale, with overall sizes, pin and hole diameters, balloons, the parts list and a title
// block. It is one SVG in mm, saved as it is or printed to PDF.

import { anchors, balloonPlaces, dot, extent, jointCircles, project, seen, VIEWS } from "./drawing.js";
import { fileName } from "./file-names.js";
import { partLines } from "./parts-list.js";
import { esc, nice } from "./text.js";
import * as T from "./vendor/three.js";

export const PAPERS = { A4: [297, 210], A3: [420, 297] };
export const SCALES = [20, 10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02];
export const scaleName = (s) => (s >= 1 ? `${s}:1` : `1:${Math.round(1 / s)}`);
/** A size in mm as written on the sheet: to a hundredth, without noughts at the end. */
export const size = (mm) => String(Number(mm.toFixed(2)));

const MARGIN = 10;
const COLUMN = 110; // the parts list and title block
const TITLE = 32;
const ROOM = 17; // round a view, for its sizes
const ISO_ROOM = 15; // for its balloons
const PX = 8; // pixels of the picture of depths to a mm of paper

const n = (x) => Number(x.toFixed(2));
const family = (name) => name.replace(/\[\d+\]$/, "");
const line = (x1, y1, x2, y2, cls = "thin") => `<line class="${cls}" x1="${n(x1)}" y1="${n(y1)}" x2="${n(x2)}" y2="${n(y2)}"/>`;
const text = (x, y, words, more = "") => `<text x="${n(x)}" y="${n(y)}"${more}>${esc(words)}</text>`;
const MIDDLE = ' text-anchor="middle"';

/** A size between two places, `off` from them: below them, or to their left if `upright`. */
function dimension(a, b, at, off, upright, words) {
  const p = (along, across) => (upright ? [across, along] : [along, across]);
  const to = at + off;
  const sign = Math.sign(off);
  const arrow = (end, way) => `<path class="solid" d="M${p(end, to).map(n)} L${p(end + 2.4 * way, to - 0.45).map(n)} L${
    p(end + 2.4 * way, to + 0.45).map(n)} Z"/>`;
  const middle = p((a + b) / 2, to - 1);
  return [a, b].map((x) => line(...p(x, at + sign), ...p(x, to + 1.5 * sign))).join("") +
    line(...p(a, to), ...p(b, to)) + arrow(a, 1) + arrow(b, -1) +
    text(...middle, words, `${MIDDLE} class="size"${upright ? ` transform="rotate(-90 ${middle.map(n).join(" ")})"` : ""}`);
}

/** The largest standard scale at which the four views fit a space of `w` by `h` mm. */
export function fitScales(views, w, h) {
  for (const s of SCALES) {
    for (const iso of SCALES.filter((x) => x <= s).slice(0, 3)) {
      const columns = [
        Math.max(views.front.width, views.top.width) * s + 2 * ROOM,
        Math.max(views.side.width * s + 2 * ROOM, views.iso.width * iso + 2 * ISO_ROOM),
      ];
      const rows = [
        Math.max(views.front.height, views.side.height) * s + 2 * ROOM,
        Math.max(views.top.height * s + 2 * ROOM, views.iso.height * iso + 2 * ISO_ROOM),
      ];
      if (columns[0] + columns[1] <= w && rows[0] + rows[1] <= h) return { s, iso, columns, rows };
    }
  }
  return null;
}

/** The cone and circles that say which projection it is, 20 by 8 mm from x, y. */
function symbol(x, y, first) {
  const cone = (at) => `<path class="thin" d="M${at} ${y + 2} L${at + 8} ${y} L${at + 8} ${y + 8} L${at} ${y + 6} Z"/>`;
  const rings = (at) => `<circle class="thin" cx="${at}" cy="${y + 4}" r="4"/><circle class="thin" cx="${at}" cy="${y + 4}" r="2"/>`;
  const marks = first ? cone(x) + rings(x + 16) : rings(x + 4) + cone(x + 12);
  return marks + line(x - 1, y + 4, x + 21, y + 4, "axis");
}

function wrap(words, letters) {
  const out = [""];
  for (const word of words.split(" ")) {
    if (out.at(-1) && out.at(-1).length + word.length >= letters) out.push("");
    out[out.length - 1] += `${out.at(-1) ? " " : ""}${word}`;
  }
  return out;
}

/** The sheet as SVG. `parts` are {name, positions, index, edges, away} as they stand, `lines` the
 *  parts list, `joints` {name, parent, child, pos, axis, d}, `missing` parts that are not drawn.
 *  Returns {svg, scale, isoScale, sizes, diameters}, or throws where it cannot be fitted. */
export function compose({ parts, lines, joints = [], missing = [], name = "" },
  { paper = "A4", upright = false, angle = "third", exploded = false, title = name, date = "" } = {}) {
  const [W, H] = upright ? [...PAPERS[paper]].reverse() : PAPERS[paper];
  const first = angle === "first";
  const ways = { front: VIEWS.front, top: VIEWS.top, side: first ? VIEWS.left : VIEWS.right, iso: VIEWS.iso };
  const shown = exploded
    ? parts.map((p) => ({ ...p, positions: p.positions.map((x, i) => x + p.away[i % 3]), edges: p.edges.map((x, i) => x + p.away[i % 3]) }))
    : parts;

  // Pins and holes, by joint: every one is written out, whether or not a view shows it end on.
  const circles = jointCircles(parts, joints);
  const byJoint = new Map();
  for (const c of circles) {
    const key = family(c.joint);
    byJoint.set(key, (byJoint.get(key) ?? new Set()).add(size(c.d)));
  }
  const notes = [];
  if (byJoint.size) {
    notes.push(`Pins and holes at the joints, mm: ${[...byJoint].map(([joint, all]) =>
      `${nice(joint)} ${[...all].map((d) => `⌀${d}`).join(" and ")}`).join("; ")}.`);
  }
  if (missing.length) notes.push(`Not drawn, for want of a shape: ${missing.map(nice).join(", ")}.`);
  notes.push("Sizes are of the shapes as drawn, standing as shown. No tolerances are given. Print at 100 % to keep the scale.");
  const noted = notes.flatMap((words) => wrap(words, upright ? 52 : 74));

  const row = Math.max(3.4, Math.min(5, (H - 2 * MARGIN - TITLE - (upright ? 0 : noted.length * 3.2 + 4)) / (lines.length + 1)));
  const most = upright ? lines.length : Math.max(1, Math.floor((H - 2 * MARGIN - TITLE - noted.length * 3.2 - 4) / row) - 1);
  const listed = lines.length > most ? lines.slice(0, most - 1) : lines;
  const listHeight = row * (listed.length + 1 + (listed.length < lines.length));
  const strip = upright ? Math.max(TITLE + listHeight, noted.length * 3.2 + 6) : 0;
  const area = { x: MARGIN, y: MARGIN, w: W - 2 * MARGIN - (upright ? 0 : COLUMN), h: H - 2 * MARGIN - strip };

  const boxes = Object.fromEntries(Object.entries(ways).map(([key, way]) => [key, extent(key === "iso" ? shown : parts, way)]));
  const fit = fitScales(boxes, area.w, area.h);
  if (!fit) throw new Error(`It does not fit ${paper}${upright ? " upright" : ""} at any standard scale`);
  // Where each view stands: front with the side view beside it, top above it or below it.
  const [c0, c1] = fit.columns;
  const [frontRow, topRow] = fit.rows;
  const left = area.x + (area.w - c0 - c1) / 2;
  const top = area.y + (area.h - frontRow - topRow) / 2;
  const frontY = first ? top + frontRow / 2 : top + topRow + frontRow / 2;
  const topY = first ? top + frontRow + topRow / 2 : top + topRow / 2;
  const centres = { front: [left + c0 / 2, frontY], side: [left + c0 + c1 / 2, frontY], top: [left + c0 / 2, topY], iso: [left + c0 + c1 / 2, topY] };

  // Lying down, the column over the parts list is mostly free: the fourth view may use it.
  if (!upright) {
    // In first angle the side view is up there, so it stands to the right of that.
    const under = MARGIN + 5 + noted.length * 3.2;
    const high = under;
    const low = Math.min(H - MARGIN - TITLE - listHeight, first ? H - MARGIN : top + topRow);
    const from = first ? centres.side[0] + (boxes.side.width * fit.s) / 2 + 8 : left + c0;
    const to = W - MARGIN;
    const larger = SCALES.find((x) => x <= fit.s && x > fit.iso &&
      boxes.iso.width * x + 2 * ISO_ROOM <= to - from && boxes.iso.height * x + 2 * ISO_ROOM <= low - high);
    if (larger) {
      fit.iso = larger;
      centres.iso = [(from + to) / 2, (high + low) / 2];
    }
  }
  const views = Object.fromEntries(Object.entries(ways).map(([key, way]) =>
    [key, project(key === "iso" ? shown : parts, way, PX * (key === "iso" ? fit.iso : fit.s))]));

  const out = [];
  const places = {};
  for (const [key, view] of Object.entries(views)) {
    const s = key === "iso" ? fit.iso : fit.s;
    const [w, h] = [view.width * s, view.height * s];
    const [x, y] = [centres[key][0] - w / 2, centres[key][1] - h / 2];
    places[key] = { x, y, w, h, s };
    out.push(`<g class="view" data-view="${key}" data-scale="${s}"><path class="seen" d="${view.lines.map(([x1, y1, x2, y2]) =>
      `M${n(x + x1 * s)} ${n(y + y1 * s)}L${n(x + x2 * s)} ${n(y + y2 * s)}`).join("")}"/></g>`);
  }

  const sizes = { x: boxes.front.width, y: boxes.top.height, z: boxes.front.height };
  const f = places.front;
  out.push(dimension(f.x, f.x + f.w, f.y + f.h, 6, false, size(sizes.x)));
  out.push(dimension(f.y, f.y + f.h, f.x, -6, true, size(sizes.z)));
  out.push(dimension(places.top.y, places.top.y + places.top.h, places.top.x, -6, true, size(sizes.y)));

  // Diameters, each in the first view that shows such a circle end on.
  const diameters = [];
  const labels = { front: [], top: [], side: [] };
  for (const d of [...new Set(circles.map((c) => size(c.d)))].sort((a, b) => a - b)) {
    for (const key of Object.keys(labels)) {
      const view = views[key];
      const found = new Map(); // by the place of the axis in this view
      for (const c of circles.filter((c) => size(c.d) === d && Math.abs(dot(c.normal, ways[key].eye)) > 0.999)) {
        const across = ways[key].right.map((r, k) => (r + ways[key].up[k]) * Math.SQRT1_2);
        const ring = [...Array(8).keys()].map((i) => {
          const a = (i * Math.PI) / 4;
          const other = ways[key].up.map((u, k) => (u - ways[key].right[k]) * Math.SQRT1_2);
          return view.onto(c.centre.map((x, k) => x + (c.d / 2) * (Math.cos(a) * across[k] + Math.sin(a) * other[k])));
        });
        const visible = ring.filter(([, , px, py, depth]) => seen(view.picture, px, py, depth, 1.5 / (PX * fit.s)));
        const middle = view.onto(c.centre);
        if (visible.length >= 3) found.set(`${middle[0].toFixed(1)} ${middle[1].toFixed(1)}`, visible[0]);
      }
      if (!found.size) continue;
      const [at] = found.values();
      const p = places[key];
      labels[key].push({ at: [p.x + at[0] * fit.s, p.y + at[1] * fit.s], words: `${found.size > 1 ? `${found.size}× ` : ""}⌀${d}`, d });
      diameters.push(d);
      break;
    }
  }
  for (const [key, all] of Object.entries(labels)) {
    if (!all.length) continue;
    const at = balloonPlaces(all.map((l) => l.at), places[key], 5.5, 11);
    all.forEach((l, i) => {
      const [x, y] = at[i];
      const way = x < l.at[0] ? "end" : "start";
      out.push(line(...l.at, x, y), `<circle class="solid" cx="${n(l.at[0])}" cy="${n(l.at[1])}" r="0.5"/>`,
        text(x + (way === "end" ? -0.8 : 0.8), y + 1, l.words, ` class="size halo" text-anchor="${way}"`));
    });
  }

  // Balloons on the isometric view, one for each line of the parts list.
  const iso = views.iso;
  const p = places.iso;
  const names = shown.map((part) => part.name);
  const points = anchors(iso.picture, lines.map((l) => l.bodies.map((b) => names.indexOf(b)).filter((i) => i >= 0)));
  const marked = points.flatMap((at, i) => (at
    ? [{ number: i + 1, at: [p.x + ((at[0] - 2) / PX), p.y + ((at[1] - 2) / PX)] }] : []));
  const rounds = marked.length ? balloonPlaces(marked.map((m) => m.at), p, 3.5, 7) : [];
  marked.forEach(({ number, at }, i) => {
    const [x, y] = rounds[i];
    const far = Math.hypot(x - at[0], y - at[1]) || 1;
    out.push(line(...at, x + ((at[0] - x) * 3.5) / far, y + ((at[1] - y) * 3.5) / far),
      `<circle class="solid" cx="${n(at[0])}" cy="${n(at[1])}" r="0.6"/><g data-balloon="${number}"><circle class="round" cx="${n(x)}" cy="${n(y)}" r="3.5"/>${
        text(x, y + 1.1, number, `${MIDDLE} class="size"`)}</g>`);
  });
  const hidden = lines.map((l, i) => (points[i] ? null : i + 1)).filter(Boolean);
  const under = [exploded ? "Exploded" : "Isometric", fit.iso === fit.s ? "" : `scale ${scaleName(fit.iso)}`,
    hidden.length ? `not seen here: ${hidden.join(", ")}` : ""].filter(Boolean).join(", ");
  out.push(text(centres.iso[0], p.y + p.h + ISO_ROOM - 2.5, under, MIDDLE));

  // The parts list, on the title block.
  const x0 = W - MARGIN - COLUMN;
  const y0 = H - MARGIN - TITLE;
  const columns = [x0, x0 + 9, x0 + 62, x0 + 74, W - MARGIN];
  const listTop = y0 - listHeight;
  const rows = [["No.", "Part", "Qty", "Material"], ...listed.map((l, i) =>
    [i + 1, l.name.slice(0, 32), l.count, (l.material ? nice(l.material) : "-").slice(0, 22)])];
  if (listed.length < lines.length) rows.push(["", `and ${lines.length - listed.length} more: see the parts list`, "", ""]);
  rows.forEach((cells, i) => {
    const y = listTop + i * row;
    out.push(line(x0, y, W - MARGIN, y, i < 2 ? "frame" : "thin"));
    cells.forEach((cell, k) => out.push(text(columns[k] + 1.5, y + row / 2 + 1, cell, i ? "" : ' class="head"')));
  });
  out.push(...columns.slice(0, -1).map((x, k) => line(x, listTop, x, k ? y0 : H - MARGIN, k ? "thin" : "frame")).filter((_, k) => !k || listed.length));

  // The title block.
  out.push(line(x0, y0, W - MARGIN, y0, "frame"), line(x0, y0 + 11, W - MARGIN, y0 + 11),
    line(x0, y0 + 22, W - MARGIN, y0 + 22), line(x0 + 62, y0 + 11, x0 + 62, H - MARGIN),
    text(x0 + 2, y0 + 7.5, title.slice(0, 48), ' class="title"'),
    text(x0 + 2, y0 + 18, `Scale ${scaleName(fit.s)}`, ' class="size"'),
    text(x0 + 64, y0 + 18, `${paper}, sizes in mm`),
    text(x0 + 2, y0 + 28.5, `BeachMark3D${date ? `, ${date}` : ""}`),
    symbol(x0 + 65, y0 + 23, first), text(x0 + 89, y0 + 28.5, first ? "First angle" : "Third angle"));
  noted.forEach((words, i) => out.push(upright
    ? text(MARGIN + 2, H - MARGIN - (noted.length - i - 1) * 3.2 - 2, words)
    : text(x0 + 2, MARGIN + 5 + i * 3.2, words)));

  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}mm" height="${H}mm" viewBox="0 0 ${W} ${H}">
<style>text{font:2.6px "Segoe UI",Arial,sans-serif;fill:#000}.size{font-size:3px}.head{font-weight:600}.title{font-size:5px;font-weight:600}
.seen,.thin,.frame,.axis,.round{fill:none;stroke:#000;stroke-linecap:round}.seen{stroke-width:0.3}.thin{stroke-width:0.13}.frame{stroke-width:0.45}
.axis{stroke-width:0.13;stroke-dasharray:3 1 0.5 1}.round{stroke-width:0.25;fill:#fff}.solid{fill:#000}.halo{paint-order:stroke;stroke:#fff;stroke-width:0.8px}</style>
<rect width="${W}" height="${H}" fill="#fff"/><rect class="frame" x="${MARGIN}" y="${MARGIN}" width="${W - 2 * MARGIN}" height="${H - 2 * MARGIN}"/>
${out.join("\n")}</svg>`;
  return { svg, scale: fit.s, isoScale: fit.iso, sizes, diameters };
}

/** What the sheet is made of, from the model as it stands. */
function gather(app) {
  const { viewer, state } = app;
  const parts = [];
  const missing = [];
  const moved = (points, m) => {
    const out = new Float64Array(points.length);
    const v = new T.Vector3();
    for (let i = 0; i < points.length; i += 3) v.fromArray(points, i).applyMatrix4(m).toArray(out, i);
    return out;
  };
  for (const { name } of state.design.bodies) {
    const solid = viewer.bodies.get(name)?.solid;
    if (!solid) {
      missing.push(name);
      continue;
    }
    const at = viewer.placeOf(name, true);
    parts.push({ name, positions: moved(solid.positions, at), index: solid.index, edges: moved(solid.edges, at), away: viewer.awayOf(name) });
  }
  const joints = state.design.joints.filter((j) => j.kind !== "fixed" && viewer.bodies.get(j.child)?.solid).map((j) => {
    const { rest } = viewer.bodies.get(j.child);
    const back = new T.Matrix4().compose(new T.Vector3(...rest.pos), new T.Quaternion(...rest.quat), new T.Vector3(1, 1, 1)).invert();
    const to = viewer.placeOf(j.child, true).clone().multiply(back);
    const axis = new T.Vector3(0, 0, 1).applyQuaternion(new T.Quaternion(...j.quat)).transformDirection(to);
    return { name: j.name, parent: j.parent, child: j.child, pos: new T.Vector3(...j.pos).applyMatrix4(to).toArray(), axis: axis.toArray(), d: j.measured?.d ?? null };
  });
  return { parts, lines: partLines(app), joints, missing, name: state.design.name };
}

const CHOICES = [
  ["paper", "Paper", { A4: "A4", A3: "A3" }],
  ["upright", "Way up", { "": "Landscape", upright: "Upright" }],
  ["angle", "Projection", { third: "Third angle", first: "First angle" }],
  ["exploded", "Fourth view", { "": "Assembled", exploded: "Exploded" }],
];
const chosen = { paper: "A4", upright: "", angle: "third", exploded: "" }; // as last used

function print(svg, paper, upright) {
  const holder = Object.assign(document.createElement("div"), { className: "sheet-print", innerHTML: svg });
  const page = Object.assign(document.createElement("style"), { textContent: `@page{size:${paper} ${upright ? "portrait" : "landscape"};margin:0}` });
  document.head.append(page);
  document.body.append(holder);
  document.body.classList.add("printing-sheet");
  addEventListener("afterprint", () => {
    holder.remove();
    page.remove();
    document.body.classList.remove("printing-sheet");
  }, { once: true });
  window.print();
}

function show(app) {
  const data = gather(app);
  const box = document.createElement("dialog");
  box.className = "save-dialog drawing-sheet";
  box.setAttribute("aria-label", "Drawing sheet");
  box.innerHTML = `<form method="dialog"><h2>Drawing sheet</h2><div class="sheet-set">${CHOICES.map(([key, label, options]) =>
    `<fieldset><legend>${label}</legend><div class="seg" role="radiogroup" aria-label="${label}">${Object.entries(options).map(([value, words]) =>
      `<label><input type="radio" name="${key}" value="${value}"${chosen[key] === value ? " checked" : ""}><span>${words}</span></label>`).join("")}</div></fieldset>`).join("")}
    <label class="sheet-title">Title<input class="input" name="title" autocomplete="off" value="${esc(data.name)}"></label></div>
    <div class="sheet-page" role="img" aria-label="The sheet as it will print"></div><p class="quiet" role="status"></p>
    <div class="actions"><button type="button" class="btn plain" data-svg>Save as SVG</button>
      <button type="button" class="btn plain" data-print>Print or save as PDF</button><button class="btn primary">Close</button></div></form>`;
  const page = box.querySelector(".sheet-page");
  const said = box.querySelector("[role=status]");
  const buttons = box.querySelectorAll("[data-svg], [data-print]");
  let made = null;
  const draw = () => {
    said.textContent = "";
    try {
      made = compose(data, {
        ...chosen, upright: Boolean(chosen.upright), exploded: Boolean(chosen.exploded),
        title: box.querySelector("[name=title]").value.trim() || data.name, date: new Date().toLocaleDateString("en-GB"),
      });
      page.innerHTML = made.svg;
    } catch (error) {
      made = null;
      page.innerHTML = "";
      said.textContent = error.message;
    }
    for (const b of buttons) b.disabled = !made;
  };
  box.addEventListener("change", ({ target }) => {
    if (target.name in chosen) chosen[target.name] = target.value;
    draw();
  });
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !e.target.matches("input")) return;
    e.preventDefault();
    draw();
  });
  box.querySelector("[data-svg]").addEventListener("click", () => {
    const link = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(new Blob([made.svg], { type: "image/svg+xml" })),
      download: `${fileName(data.name)} drawing.svg`,
    });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    app.say(`Saved ${link.download}`);
  });
  box.querySelector("[data-print]").addEventListener("click", () => print(made.svg, chosen.paper, Boolean(chosen.upright)));
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
  said.textContent = "Drawing the views";
  setTimeout(draw, 30); // after the dialog is on the screen
}

export function mountSheet(app) {
  app.provide("drawing", { run: () => show(app), can: () => Boolean(app.viewer?.bodies.size) || "Open a design first" });
}
