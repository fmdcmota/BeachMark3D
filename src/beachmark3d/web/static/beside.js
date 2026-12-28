// Beside what is chosen in the model: a small bar with its name and its commands, and its sizes on
// leader lines, which can be typed there. Both follow the part, keep off it and off each other, and go
// away while the view moves fast.

import * as T from "./vendor/three.js";
import { button } from "./buttons.js";
import { icon } from "./icons.js";
import { numberFields } from "./number-field.js";
import { getPath, joinPath, parseQuantity, resolveRef, shownText, storedText } from "./setup-fields.js";
import { shown as converted } from "./inch.js";
import { cap, esc, fmt, nice, unit as shownUnit } from "./text.js";
import { overlap, within } from "./picture.js";
import { modeName } from "./results.js";

const TOOLS = {
  body: "look sizes material hide hideothers",
  joint: "look axis drivethis hideothers alike props",
  mesh: "look props",
  mode: "look itsfail copytext",
};
const MOST = 6; // sizes of one part that are shown on the model. The list at the left has them all
const FAST = 700; // px a second
const REST = 140; // ms of quiet after which they come back

export { within };

// ------------------------------------------------------------------ which size is where

const ROUND = /\b(d|dia|diameter|od|id|bore|hole|pin|shaft|journal|seat|pilot|outer|outside|inner|inside|round)\b/i;
const CENTRES = /\b(centres?|centers?|span|throw|pitch|between|offset|axis|axes|radius|arm|eccentric\w*|spacing)\b/i;
const close = (a, b) => Math.abs(a - b) < Math.max(2e-3, Math.abs(b) * 1e-4);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const add = (a, b, k = 1) => [a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2]];

/**
 * Where the sizes of a part can be seen on it: Map(name -> {kind: "round", faces}, {kind: "span", from,
 * to} between two flat faces, or {kind: "centres", from, to} between two axes). A size is found by its
 * value and by what it is called. One that fits several different things is left out rather than guessed.
 */
export function sizesOn(features, params) {
  const out = new Map();
  const round = features.stated;
  const lengths = params.filter((p) => p.unit === "mm" && p.value > 0);
  for (const p of lengths) {
    const words = `${p.name.replace(/_/g, " ")} ${p.label ?? ""}`;
    const kinds = [
      [ROUND.test(words), () => ofRound(round, p.value)],
      [CENTRES.test(words), () => ofCentres(round, p.value)],
      [!ROUND.test(words), () => ofSpan(features, p.value)],
    ];
    const spot = kinds.filter(([fits]) => fits).map(([, look]) => look()).find(Boolean);
    if (spot) out.set(p.name, spot);
  }
  // Two sizes of one value at one place cannot both be meant.
  const taken = new Map();
  for (const [name, spot] of out) {
    const twin = lengths.some((p) => p.name !== name && out.has(p.name) && out.get(p.name).kind === spot.kind &&
      close(p.value, lengths.find((q) => q.name === name).value));
    if (twin) taken.set(name, spot);
  }
  for (const name of taken.keys()) out.delete(name);
  return out;
}

function ofRound(round, value) {
  const whole = round.filter((f) => close(2 * f.r, value));
  const faces = whole.length ? whole : round.filter((f) => close(f.r, value) && f.turn > 1);
  return faces.length ? { kind: "round", faces, radius: !whole.length } : null;
}

function ofCentres(round, value) {
  for (const [i, a] of round.entries()) for (const b of round.slice(i + 1)) {
    if (Math.abs(dot(a.axis, b.axis)) < 1 - 1e-6) continue;
    const by = add(b.at, a.at, -1);
    const across = add(by, a.axis, -dot(by, a.axis));
    if (!close(Math.hypot(...across), value)) continue;
    // At the end of the shorter of the two, where both can be seen, with their axes from there to the
    // end of the longer one. There is such a place on either side of the part.
    const [ofA, ofB] = [a, b].map((f) => [f.from, f.to]
      .map((along) => dot(add(add(f.at, f.axis, along), a.at, -1), a.axis)).sort((x, y) => x - y));
    const at = (foot, level) => add(foot, a.axis, level);
    const foot = add(a.at, across);
    const sides = [[Math.max(ofA[0], ofB[0]), 0], [Math.min(ofA[1], ofB[1]), 1]].map(([level, k]) =>
      ({ from: at(a.at, level), to: at(foot, level), axes: [[at(a.at, level), at(a.at, ofA[k])], [at(foot, level), at(foot, ofB[k])]] }));
    return { kind: "centres", ...sides[1], sides };
  }
  return null;
}

/** Between two flat faces that look away from each other, or at each other across a gap. */
function ofSpan(features, value) {
  const found = [];
  const faces = features.flats.slice(0, 80);
  for (const [i, a] of faces.entries()) for (const b of faces.slice(i + 1)) {
    if (dot(a.normal, b.normal) > -1 + 1e-6 || !close(Math.abs(a.level + b.level), value)) continue;
    const known = found.find((f) => Math.abs(dot(f.normal, a.normal)) > 1 - 1e-6);
    if (known) continue;
    const middle = features.triangle(a.best).reduce((m, p) => add(m, p, 1 / 3), [0, 0, 0]);
    found.push({ kind: "span", normal: a.normal, from: middle, to: add(middle, a.normal, -(a.level + b.level)) });
  }
  return found.length === 1 ? found[0] : null; // along two directions it could be either
}

// ------------------------------------------------------------------ where to put them

/** Whether a line from `p` to `q` passes through a box. */
function meets([px, py], [qx, qy], { left, top, w, h }) {
  let [from, to] = [0, 1];
  for (const [at, by, low, high] of [[px, qx - px, left, left + w], [py, qy - py, top, top + h]]) {
    if (Math.abs(by) < 1e-9) {
      if (at < low || at > high) return false;
      continue;
    }
    const [a, b] = [(low - at) / by, (high - at) / by];
    [from, to] = [Math.max(from, Math.min(a, b)), Math.min(to, Math.max(a, b))];
  }
  return from < to;
}

const side = ([ax, ay], [bx, by], [x, y]) => Math.sign((bx - ax) * (y - ay) - (by - ay) * (x - ax));
const crosses = ([a, b], [c, d]) => side(a, b, c) !== side(a, b, d) && side(c, d, a) !== side(c, d, b);

/** Where the leader from a point meets a figure: the nearest place on its edge. */
const reaches = ([x, y], box) =>
  [Math.min(Math.max(x, box.left + 4), box.left + box.w - 4), Math.min(Math.max(y, box.top), box.top + box.h)];

/**
 * A place for each of `items`, {x, y, w, h, away: [dx, dy], last}, near its point and on the side that
 * `away` names, clear of `blocked`, of each other's points and of each other, with leaders that cross
 * neither those nor one another where that can be had. The offset in `last` is
 * kept while it is still nearly as good, so that nothing jumps. Returns {left, top, w, h, offset}.
 */
export function settle(items, blocked, { width, height }) {
  const points = items.flatMap((i) => i.points ?? [[i.x, i.y]]).map(([x, y]) => ({ left: x - 7, top: y - 7, w: 14, h: 14 }));
  const placed = [];
  const leaders = [];
  return items.map((item) => {
    const { x, y, w, h, away = [0, -1], last } = item;
    const long = Math.hypot(...away) || 1;
    const start = Math.atan2(away[1] / long, away[0] / long);
    const cost = ([dx, dy]) => {
      const box = { left: Math.min(Math.max(x + dx, 8), width - w - 8), top: Math.min(Math.max(y + dy, 8), height - h - 8), w, h };
      const room = { left: box.left - 5, top: box.top - 5, w: w + 10, h: h + 10 };
      const hits = [...blocked, ...points, ...placed].reduce((sum, other) => sum + overlap(room, other), 0);
      const middle = [box.left + w / 2 - x, box.top + h / 2 - y];
      const far = Math.hypot(...middle);
      const lean = 1 - (middle[0] * Math.cos(start) + middle[1] * Math.sin(start)) / (far || 1);
      const leader = [[x, y], reaches([x, y], box)];
      const through = [...blocked, ...placed].filter((other) => meets(...leader, other)).length
        + leaders.filter((other) => crosses(leader, other)).length;
      return { box, value: (hits ? 1e4 + hits * 10 : 0) + through * 160 + far + lean * 34 };
    };
    let best = null;
    for (const r of [34, 52, 76, 108, 150, 200, 260]) {
      for (let k = 0; k < 16; k++) {
        const a = start + (Math.ceil(k / 2) * (k % 2 ? 1 : -1) * Math.PI) / 8;
        const offset = [Math.cos(a) * (r + w / 2) - w / 2, Math.sin(a) * (r + h / 2) - h / 2];
        const tried = cost(offset);
        if (!best || tried.value < best.value) best = { ...tried, offset };
      }
    }
    if (last) {
      const kept = cost(last);
      if (kept.value < best.value + 46) best = { ...kept, offset: last };
    }
    placed.push(best.box);
    leaders.push([[x, y], reaches([x, y], best.box)]);
    return { ...best.box, offset: best.offset };
  });
}

// ------------------------------------------------------------------ on the page

/** `layer` is the layer over the model, `root` the view, `strip` the bar over it. `placesOf(ref)` names
 *  the parts and joints of the model that stand for a ref. */
export function mountBeside(app, viewer, root, strip, layer, placesOf) {
  const bar = document.createElement("div");
  bar.className = "context";
  bar.setAttribute("role", "toolbar");
  bar.hidden = true;
  const sizes = document.createElement("div");
  sizes.className = "sizes";
  layer.append(bar, sizes);
  const point = new T.Vector3();
  let dims = []; // {el, input, ends(): [[x, y, z], ...] in the world, sign, ...}
  let shownFor = null;
  let kept = null; // the offset that the bar had
  let quiet = 0;

  const { state } = app;
  const ref = () => state.selected;

  // ---------------------------------------------------------------- the bar

  /** "Crank, shaft", but "Crank throw" as it is. */
  const called = (part, size) => {
    const [of, what] = [cap(nice(part)), cap(size)];
    return what.toLowerCase().startsWith(`${of.toLowerCase()} `) ? what : `${of}, ${what[0].toLowerCase()}${what.slice(1)}`;
  };

  const title = ({ kind, name }) => {
    const row = kind === "mode" && state.result?.report.ranking.find((r) => r.mode === name);
    return row ? modeName(row) : cap(nice(name));
  };

  function fillBar() {
    const chosen = ref();
    const tools = TOOLS[chosen.kind] ?? "look";
    bar.setAttribute("aria-label", `Commands for ${title(chosen)}`);
    bar.innerHTML = `<b class="clip" title="${esc(title(chosen))}">${esc(title(chosen))}</b><span class="sep"></span>${
      tools.split(" ").map((id) => button(app, id, "bare")).join("")}<span class="sep"></span><button type="button"
      class="cmd bare" data-more aria-haspopup="menu" aria-label="More" data-tip="More">${icon("more")}</button>`;
    // One stop of the Tab key; arrows go from one to the next.
    bar.querySelectorAll("button").forEach((b, i) => (b.tabIndex = i ? -1 : 0));
    kept = null;
  }

  bar.addEventListener("click", (e) => {
    const more = e.target.closest("[data-more]");
    if (!more) return;
    const box = more.getBoundingClientRect();
    app.menu(ref(), box.left, box.bottom + 2);
  });
  bar.addEventListener("keydown", (e) => {
    const list = [...bar.querySelectorAll("button:not([hidden])")];
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step || !list.includes(e.target)) return;
    e.preventDefault();
    const next = list.at((list.indexOf(e.target) + step) % list.length);
    for (const b of list) b.tabIndex = b === next ? 0 : -1;
    next.focus();
  });

  // ---------------------------------------------------------------- the sizes

  const world = (p, name) => point.set(...p).applyMatrix4(viewer.placeOf(name)).toArray();

  /** The two ends of a diameter that is seen at its full width, on the end of a round face that is nearer. */
  function across(middle, axis, r) {
    const eye = viewer.camera.position.toArray();
    const way = add(eye, middle, -1);
    const side = [axis[1] * way[2] - axis[2] * way[1], axis[2] * way[0] - axis[0] * way[2], axis[0] * way[1] - axis[1] * way[0]];
    const long = Math.hypot(...side);
    const unit = long > 1e-9 ? side.map((x) => x / long) : [1, 0, 0];
    return [add(middle, unit, -r), add(middle, unit, r)];
  }

  const toEye = (p) => point.set(...p).distanceTo(viewer.camera.position);
  const nearer = (list) => list.reduce((a, b) => (toEye(a) <= toEye(b) ? a : b));

  /** Store a size of a part as the model list does: in its own unit, and nothing for an empty field. */
  const setSize = (part, param, unit, drawn) => (text) => {
    const read = parseQuantity(text, unit);
    const stored = read.kind === "number" ? `${read.number} ${unit}`.trim() : storedText(text, unit);
    const typed = state.params?.[part]?.[param];
    if (stored === typed || (typed === undefined && read.kind === "number" && read.number === drawn)) return;
    app.setParam(part, param, stored);
  };

  /** The sizes of a part, on the faces that show them. */
  function ofPart(name) {
    const body = state.design.bodies.find((b) => b.name === name);
    const features = viewer.features(name);
    if (!body?.params?.length || !features || viewer.broken) return [];
    const params = body.params.filter((p) => typeof p.value === "number");
    const found = sizesOn(features, params);
    return params.filter((p) => found.has(p.name)).slice(0, MOST).map((p) => {
      const spot = found.get(p.name);
      // The side that is seen: its ends of the two axes, taken together, are nearer.
      const far = (side) => side.axes.reduce((sum, [, end]) => sum + toEye(world(end, name)), 0);
      const near = () => spot.sides.reduce((a, b) => (far(a) <= far(b) ? a : b));
      const ends = () => {
        if (spot.sides) {
          const { from, to } = near();
          return [world(from, name), world(to, name)];
        }
        if (spot.kind !== "round") return [world(spot.from, name), world(spot.to, name)];
        const [face] = spot.faces;
        const tips = spot.faces.flatMap((f) => [f.from, f.to].map((along) => world(add(f.at, f.axis, along), name)));
        const middle = nearer(tips);
        const [a, b] = tips;
        const line = across(middle, add(b, a, -1), face.r);
        return spot.radius ? [middle, line[1]] : line;
      };
      return {
        key: `${name} ${p.name}`, words: called(name, p.label && p.label !== p.name ? p.label : nice(p.name).replace(/\./g, " ")),
        axes: () => (spot.sides ? near().axes.map((line) => line.map((q) => world(q, name))) : []),
        sign: spot.kind === "round" ? (spot.radius ? "R" : "⌀") : "↔", ends, unit: p.unit, value: p.value,
        refused: () => (state.refused?.part === name && state.refused.param === p.name ? state.refused.message : ""),
        typed: () => { const own = state.params?.[name]; return own && Object.hasOwn(own, p.name) ? own[p.name] : undefined; },
        store: body.editable === false ? null : setSize(name, p.name, p.unit, p.value),
      };
    });
  }

  /** The diameter and the length of a joint. One that is tied to a size of a part changes that size. */
  function ofJoint(name) {
    const entry = viewer.joints.get(name);
    const { measured } = entry?.joint ?? {};
    if (!measured) return [];
    const table = state.loadcase?.joint?.[name] ?? {};
    const spec = state.schema?.interfaces?.[table.type]?.dims ?? {};
    const axis = () => new T.Vector3(0, 0, 1).applyQuaternion(entry.mark.quaternion).toArray();
    const middle = () => entry.mark.position.toArray();
    const half = (measured.length ?? 0) / 2;
    const one = (field, sign, value, ends) => {
      if (value == null || !spec[field]) return null;
      const path = joinPath(["joint", name, field]);
      const { unit } = spec[field];
      const stored = getPath(state.loadcase, path);
      const read = parseQuantity(stored, unit);
      const tied = read.kind === "ref" ? read.ref : null;
      const [part, param] = tied ? [tied.slice(0, tied.lastIndexOf(".")), tied.slice(tied.lastIndexOf(".") + 1)] : [];
      const owner = tied && state.design.bodies.find((b) => b.name === part && b.editable !== false && b.params?.some((p) => p.name === param));
      const now = tied ? resolveRef(state.design, tied) : null;
      const label = spec[field].label.toLowerCase();
      return {
        key: `${name} ${field}`, sign, ends, unit,
        words: `${called(name, label)}${owner ? `. Changes ${nice(part)}` : ""}`,
        value: typeof now?.value === "number" ? now.value : read.kind === "number" ? read.number : value,
        typed: () => undefined,
        refused: () => (owner && state.refused?.part === part && state.refused.param === param ? state.refused.message : ""),
        store: owner ? setSize(part, param, unit, now.value) : (text) => app.setLoadcase(path, storedText(text, unit)),
      };
    };
    return [
      one("d", "⌀", measured.d, () => across(nearer([-half, half].map((k) => add(middle(), axis(), k))), axis(), measured.d / 2)),
      one("length", "↔", measured.length, () => {
        // Along the side of the joint, so that it does not lie on the axis.
        const [, off] = across([0, 0, 0], axis(), (measured.d ?? 0) / 2);
        const from = add(middle(), off);
        return [add(from, axis(), -half), add(from, axis(), half)];
      }),
    ].filter(Boolean);
  }

  const numbers = numberFields(sizes, (el) => {
    const dim = dims.find((d) => d.input === el);
    dim?.store(el.value);
    if (dim) el.dataset.full = el.value;
  }, () => viewer.invalidate());

  function fillSizes() {
    const chosen = ref();
    const focused = dims.find((d) => d.input === document.activeElement)?.key;
    const offsets = new Map(dims.map((d) => [d.key, d.offset]));
    const list = !chosen || !["body", "joint"].includes(chosen.kind) ? []
      : chosen.kind === "body" ? ofPart(chosen.name) : ofJoint(chosen.name);
    sizes.replaceChildren();
    dims = list.map((dim, i) => {
      const el = document.createElement("label");
      el.className = "tag dim";
      const text = dim.typed() ?? String(Number(dim.value.toPrecision(6)));
      const shown = shownText(text, dim.unit).text || fmt(converted(dim.value, dim.unit));
      const id = `beside-${i}`;
      el.dataset.tip = dim.words;
      el.innerHTML = `<span class="or" aria-hidden="true">${dim.sign}</span>` + (dim.store
        ? `<input id="${id}" type="text" autocomplete="off" spellcheck="false" ${numbers.attrs(id, dim.unit, Boolean(dim.refused()))}
            aria-label="${esc(dim.words)}" value="${esc(shown)}" data-full="${esc(shown)}">`
        : `<span class="fixed num" aria-label="${esc(dim.words)}">${esc(shown)}</span>`) +
        `<span class="unit">${esc(shownUnit(dim.unit))}</span><span class="nf-said" id="${id}-said" role="status">${esc(dim.refused())}</span>`;
      sizes.append(el);
      const input = el.querySelector("input");
      const fit = () => input && (input.style.width = `${Math.min(110, Math.max(16, 4 + input.value.length * 7.2))}px`);
      input?.addEventListener("input", fit);
      fit();
      return { ...dim, el, input, offset: offsets.get(dim.key) };
    });
    const again = focused && dims.find((d) => d.key === focused)?.input;
    if (again) again.focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- following the model

  const hides = () => {
    const chosen = ref();
    return !chosen || !state.design || viewer.canvas.hidden || viewer.filming || viewer.tool ||
      layer.offsetParent === null || !placesOf(chosen).length;
  };

  /** What lies over the view already, in px of it. */
  function taken() {
    const view = root.getBoundingClientRect();
    const out = [];
    for (const el of [strip, ...root.querySelectorAll(".substrip, .legend, .viewcube, .viewcube-home, .msg, .tag")]) {
      const box = el.getBoundingClientRect();
      if (box.width) out.push({ left: box.left - view.left, top: box.top - view.top, w: box.width, h: box.height });
    }
    return out;
  }

  const screen = (p) => {
    const { width, height } = viewer.view;
    point.set(...p).project(viewer.camera);
    return point.z < 1 ? [((point.x + 1) / 2) * width, ((1 - point.y) / 2) * height] : null;
  };

  function place() {
    if (hides()) {
      bar.hidden = sizes.hidden = true;
      return;
    }
    const chosen = ref();
    const typing = sizes.contains(document.activeElement);
    const moves = app.clock.playing && !viewer.broken && carried();
    const away = !typing && viewer.pace > FAST;
    layer.classList.toggle("away", away);
    if (away) {
      clearTimeout(quiet);
      quiet = setTimeout(() => {
        viewer.pace = 0;
        place();
        viewer.invalidate();
      }, REST);
      return;
    }
    bar.hidden = false;
    sizes.hidden = moves || !dims.length;
    const size = viewer.view;
    const blocked = taken();
    const shapes = placesOf(chosen).map((r) => viewer.outlineOf(r)).filter((o) => o.length);
    const all = shapes.flat();
    const middle = all.length ? [mean(all, 0), mean(all, 1)] : [size.width / 2, size.height / 2];
    if (!sizes.hidden) {
      const items = [];
      for (const dim of dims) {
        const ends = dim.ends().map(screen);
        dim.line = ends.every(Boolean) ? ends : null;
        dim.beyond = (dim.axes?.() ?? []).map((line) => line.map(screen)).filter((line) => line.every(Boolean));
        dim.el.hidden = !dim.line || ends.every(([x, y]) => x < 0 || y < 0 || x > size.width || y > size.height);
        if (dim.el.hidden) continue;
        const [p, q] = ends;
        const from = dim.sign === "⌀" ? (Math.hypot(q[0] - middle[0], q[1] - middle[1]) > Math.hypot(p[0] - middle[0], p[1] - middle[1]) ? q : p)
          : [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
        dim.from = from;
        const out = [from[0] - middle[0], from[1] - middle[1]];
        const flat = Math.hypot(...out) < 12;
        // What is said against a size stands under it, and needs room as well.
        const said = dim.refused() && dim.el.querySelector(".nf-said");
        items.push({ dim, x: from[0], y: from[1], w: Math.max(dim.el.offsetWidth, said?.offsetWidth ?? 0),
          h: 24 + (said ? said.offsetHeight + 4 : 0), last: dim.offset, away: flat ? [1, -1] : out,
          points: [0, 0.25, 0.5, 0.75, 1].map((t) => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]) });
      }
      settle(items, blocked, size).forEach((box, i) => {
        const { dim } = items[i];
        dim.offset = box.offset;
        dim.box = { ...box, w: dim.el.offsetWidth, h: 24 };
        dim.el.style.transform = `translate(${Math.round(box.left)}px, ${Math.round(box.top)}px)`;
        blocked.push({ left: box.left - 3, top: box.top - 3, w: box.w + 6, h: box.h + 6 });
      });
      // The bar keeps off the points and lines of the sizes as well.
      for (const { points } of items) for (const [x, y] of points) blocked.push({ left: x - 8, top: y - 8, w: 16, h: 16 });
    }
    const [w, h] = [bar.offsetWidth, bar.offsetHeight];
    const at = moves ? { left: Math.round((size.width - w) / 2), top: size.height - h - 12, offset: null }
      : besideOutline(all, { w, h, last: kept }, blocked, size);
    kept = at.offset;
    bar.style.transform = `translate(${Math.round(at.left)}px, ${Math.round(at.top)}px)`;
  }

  /** Whether the motion carries what is chosen, so that nothing can be aimed at beside it. */
  function carried() {
    const motion = viewer.motion;
    return placesOf(ref()).some((r) => {
      const track = r.kind === "body" ? motion?.bodies[r.name] : motion?.joints[r.name];
      if (!track) return false;
      const [a] = track.pos;
      const [q] = track.quat;
      return track.pos.some((p) => Math.hypot(...p.map((x, i) => x - a[i])) > viewer.size * 1e-3) ||
        (r.kind === "body" && track.quat.some((p) => Math.abs(p.reduce((s, x, i) => s + x * q[i], 0)) < 0.9999));
    });
  }

  /** The lines of the sizes, as on a drawing: from end to end, and a leader to the figure. Painted once
   *  the figures have their places, on the canvas that the joints were just painted on. */
  function lines() {
    if (sizes.hidden || layer.classList.contains("away") || hides()) return;
    const { pen } = viewer;
    const { ctx } = pen;
    pen.ink = viewer.colours.accent;
    for (const { el, line, from, box, sign, beyond } of dims) {
      if (el.hidden || !line || !box) continue;
      const [p, q] = line;
      const far = Math.hypot(q[0] - p[0], q[1] - p[1]);
      ctx.setLineDash([6, 3]);
      for (const axis of beyond) if (Math.hypot(axis[1][0] - axis[0][0], axis[1][1] - axis[0][1]) > 3) pen.line(axis, 1);
      ctx.setLineDash([]);
      pen.line([from, reaches(from, box)], 1);
      pen.line([p, q], 1.25);
      if (far > 12) {
        const size = Math.min(7, far * 0.38);
        pen.head(p, q, size);
        if (sign !== "R") pen.head(q, p, size);
      } else {
        ctx.beginPath();
        ctx.arc(...from, 2.5, 0, 2 * Math.PI);
        ctx.fillStyle = pen.ink;
        ctx.fill();
      }
    }
  }
  viewer.after.add(() => {
    place();
    lines();
  });

  const again = () => {
    const chosen = ref();
    const id = chosen && `${chosen.kind} ${chosen.name}`;
    if (chosen && !hides()) {
      if (id !== shownFor) fillBar();
      fillSizes();
    } else {
      dims = [];
      sizes.replaceChildren();
      bar.hidden = sizes.hidden = true;
    }
    shownFor = chosen && !hides() ? id : null;
    viewer.invalidate();
  };
  for (const event of ["select", "solids", "result", "visibility"]) app.on(event, again);
  app.on("design", ({ fresh }) => fresh && again());
  app.on("shown", () => shownFor === null && ref() && again()); // measuring has ended
  app.on("loadcase", again);
  app.on("error", () => dims.forEach(({ input, el, refused }) => {
    const words = refused();
    if (!input || !words) return;
    input.setAttribute("aria-invalid", "true");
    el.querySelector(".nf-said").textContent = words;
  }));
  return { again };
}

const mean = (points, k) => (Math.min(...points.map((p) => p[k])) + Math.max(...points.map((p) => p[k]))) / 2;

/** The place of the bar: under what it is for or, where that is taken, over it or at its side; and
 *  where the part fills the view, wherever it hides least. */
export function besideOutline(outline, { w, h, last }, blocked, { width, height }) {
  const xs = outline.map((p) => p[0]);
  const ys = outline.map((p) => p[1]);
  const [x0, x1, y0, y1] = outline.length ? [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
    : [width / 2, width / 2, height / 2, height / 2];
  const [x, y] = [(x0 + x1) / 2, (y0 + y1) / 2];
  const GAP = 14;
  const tries = [];
  for (const slide of [0, -0.35, 0.35, -0.7, 0.7]) {
    const dx = slide * Math.max(w, x1 - x0);
    tries.push([x + dx - w / 2, y1 + GAP, 0], [x + dx - w / 2, y0 - GAP - h, 24]);
  }
  tries.push([x1 + GAP, y - h / 2, 30], [x0 - GAP - w, y - h / 2, 34]);
  for (const share of [0.96, 0.8, 0.2, 0.1]) for (const side of [0.5, 0.25, 0.75]) {
    tries.push([width * side - w / 2, height * share - h, 90]);
  }
  const cost = ([left, top, more]) => {
    const box = { left: Math.min(Math.max(left, 8), width - w - 8), top: Math.min(Math.max(top, 8), height - h - 12), w, h };
    const hits = blocked.reduce((sum, other) => sum + overlap({ left: box.left - 4, top: box.top - 4, w: w + 8, h: h + 8 }, other), 0);
    const far = Math.max(0, Math.hypot(box.left + w / 2 - x, box.top + h / 2 - y) - Math.hypot(x1 - x0, y1 - y0) / 2);
    return { box, value: (hits ? 1e4 + hits * 10 : 0) + more + within(box, outline) * 420 + far * 0.3 };
  };
  let best = null;
  for (const spot of tries) {
    const tried = cost(spot);
    if (!best || tried.value < best.value) best = { ...tried, offset: [tried.box.left - x, tried.box.top - y] };
  }
  if (last) {
    const same = cost([x + last[0], y + last[1], 0]);
    if (same.value < best.value + 60) best = { ...same, offset: last };
  }
  return { ...best.box, offset: best.offset };
}
