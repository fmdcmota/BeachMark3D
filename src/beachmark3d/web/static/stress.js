// The stresses of one part: asked for in a box over the view, shown as colours on the part, with
// the worst place, the loads used and, on request, the bent shape. The program works them out
// (fe_part.py); nothing is judged here.

import { risk, rampCss, STAGE, getTheme, stateClass } from "./theme.js";
import { RESERVE_MAX, RESERVE_MIN, logValue, reserveAt } from "./charts.js";
import { icon } from "./icons.js";
import { cap, esc, nice } from "./text.js";
import * as T from "./vendor/three.js";

// ---------------------------------------------------------------- numbers, no page needed

/** A typed array as base64, in pieces that fit a call. */
export function pack(array) {
  const bytes = new Uint8Array(array.buffer, array.byteOffset, array.byteLength);
  let text = "";
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(text);
}

export function unpacked(text, Kind) {
  const raw = atob(text);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return new Kind(bytes.buffer);
}

/** A stress in MPa to two or three figures. */
export function mpa(x) {
  if (x >= 100) return x.toFixed(0);
  if (x >= 10) return x.toFixed(1);
  if (x >= 0.995) return x.toFixed(2);
  return x > 0 ? x.toPrecision(2) : "0";
}

/** The scale of the colours: what a stress is painted, and the ramp and its figures, lowest
 *  stress on the left. `how` is "reserve", by strength over stress as everywhere else, or
 *  "part", from nought to the highest stress of this part. */
export function scale(how, strength, peak) {
  if (how === "reserve" && strength) {
    const colour = (stress) => rampCss(risk(stress > 0 ? strength / stress : Infinity));
    return {
      colour,
      ramp: (u) => rampCss(risk(logValue(1 - u, RESERVE_MIN, RESERVE_MAX))),
      ticks: [[0, `≤${mpa(strength / RESERVE_MAX)}`], [1 - reserveAt(3), mpa(strength / 3)],
        [1 - reserveAt(1), mpa(strength)], [1, "over"]],
    };
  }
  const top = peak || 1;
  const at = (u) => rampCss(0.95 * Math.min(1, Math.max(0, u)));
  return { colour: (stress) => at(stress / top), ramp: at, ticks: [0, 0.5, 1].map((u) => [u, mpa(u * top)]) };
}

/** What the figures say, as lines of the panel: [class, words]. */
export function verdict(found) {
  const lines = [];
  const where = found.where.join(" and ");
  if (where) {
    const away = found.elsewhere != null ? ` Away from it the highest is ${mpa(found.elsewhere)} MPa.` : "";
    lines.push(["near", `The peak is ${where}, where the figure is not to be relied on.${away}`]);
  }
  const moved = `${(100 * found.change).toFixed(found.change < 0.095 ? 1 : 0)}%`;
  const low = found.rounded != null;
  if (low) {
    lines.push(["near", `A rounded inner corner of about ${found.rounded.toPrecision(2)} mm radius is too small `
      + `for boxes of ${found.boxes.toFixed(2)} mm: the peak there is higher than shown, and the reserve lower.`]);
  }
  const less = low ? "less than " : "";
  const level = (reserve) => stateClass(reserve) || (low ? "near" : "");
  lines.push(low
    ? ["near", `Not settled: a finer grid moved the figure by ${moved}, which says nothing about that corner.`]
    : found.unsure
    ? ["near", `Unsure: the peak moved by ${moved} on a finer grid.`]
    : ["", `A finer grid moved the peak by ${moved}.`]);
  const layers = found.layers;
  if (layers?.known) {
    lines.push(layers.reserve
      ? [level(layers.reserve), `Across the printed layers: ${mpa(layers.stress)} MPa, reserve ${less}${layers.reserve.toFixed(1)}×.`]
      : ["", "Nothing pulls the printed layers apart."]);
  } else if (layers && found.reserve) {
    const weak = found.reserve * layers.ratio;
    lines.push([level(weak), "Print direction not known. If the peak pulls straight across the layers, "
      + `the reserve is ${less}${weak.toFixed(1)}×.`]);
  }
  return lines;
}

// ---------------------------------------------------------------- the box and the model

export function mountStress(app, layer) {
  const box = document.createElement("section");
  box.className = "stress";
  box.setAttribute("aria-label", "Stresses in a part");
  box.hidden = true;
  box.innerHTML = `
    <div class="pane-head"><h2 class="grow">Stress</h2>
      <button type="button" class="cmd bare" data-close aria-label="Close stresses" data-tip="Close">${icon("close")}</button></div>
    <div class="st-in">
      <label class="st-row"><span>Part</span><select class="select" data-part></select></label>
      <label class="st-row"><span>Moment</span><select class="select" data-moment>
        <option value="worst">Hardest on this part</option>
        <option value="here">Where the timeline is</option></select></label>
      <button type="button" class="btn primary" data-go>Work out</button>
      <div class="st-busy" hidden><progress max="1"></progress>
        <p role="status"></p><button type="button" class="btn plain" data-stop>Stop</button></div>
      <p class="st-error fails" role="alert" hidden></p>
      <div class="st-result" hidden></div>
    </div>`;
  layer.append(box);
  const $ = (s) => box.querySelector(s);
  const part = $("[data-part]");
  let on = false;
  let turn = 0; // so that an answer that is no longer wanted is dropped
  let job = null;
  let shown = null; // what stands on the model: {name, mesh, found, data, group, arrows}
  let before = null; // how the view was
  const look = { how: "reserve", bent: false, loads: true };

  const viewer = () => app.viewer;

  function fill() {
    const bodies = [...viewer().bodies.keys()].filter((name) => app.solids.get(name));
    const chosen = app.state.selected?.kind === "body" ? app.state.selected.name : part.value;
    part.innerHTML = bodies.map((name) => `<option value="${esc(name)}">${esc(cap(nice(name)))}</option>`).join("");
    if (bodies.includes(chosen)) part.value = chosen;
  }

  function clear() {
    if (!shown) return;
    const { entry, mesh } = shown;
    entry.group.remove(mesh);
    mesh.geometry.dispose();
    mesh.material.dispose();
    entry.mesh.visible = true;
    if (entry.lines) entry.lines.visible = true;
    viewer().painters.delete(paint);
    shown = null;
    if (before) viewer().setOptions(before);
    before = null;
    app.emit("shown");
  }

  /** The place of a point of the part in the world, as it stands now. */
  const world = (at) => shown.entry.group.localToWorld(new T.Vector3(...at));

  function paint(pen, onScreen) {
    if (!shown) return;
    const { found, data, entry } = shown;
    if (!entry.group.visible) return;
    const { ctx } = pen;
    const { ink, rim } = STAGE[getTheme()];
    const stroke = (path) => {
      for (const [colour, width] of [[rim, 4], [ink, 1.5]]) {
        ctx.strokeStyle = colour;
        ctx.lineWidth = width;
        path();
        ctx.stroke();
      }
    };
    ctx.save();
    ctx.lineJoin = ctx.lineCap = "round";
    for (const { from, to } of look.loads ? shown.arrows : []) {
      const [a, b] = [onScreen(world(from)), onScreen(world(to))];
      if (!a || !b) continue;
      const turned = Math.atan2(b[1] - a[1], b[0] - a[0]);
      stroke(() => {
        ctx.beginPath();
        ctx.moveTo(...a);
        ctx.lineTo(...b);
        for (const side of [-0.45, 0.45]) {
          ctx.moveTo(...b);
          ctx.lineTo(b[0] - 9 * Math.cos(turned + side), b[1] - 9 * Math.sin(turned + side));
        }
      });
    }
    const top = shown.top;
    const move = look.bent ? shown.times : 0;
    const at = onScreen(world([0, 1, 2].map((k) => data.v[3 * top + k] + move * data.bent[3 * top + k])));
    if (at) {
      stroke(() => {
        ctx.beginPath();
        ctx.arc(at[0], at[1], 7, 0, 2 * Math.PI);
        ctx.moveTo(at[0] + 6, at[1] - 6);
        ctx.lineTo(at[0] + 20, at[1] - 20);
      });
      ctx.font = "600 12px system-ui, sans-serif";
      ctx.lineWidth = 3;
      ctx.strokeStyle = rim;
      ctx.fillStyle = ink;
      const words = `Peak ${mpa(found.peak)} MPa`;
      ctx.strokeText(words, at[0] + 23, at[1] - 21);
      ctx.fillText(words, at[0] + 23, at[1] - 21);
    }
    ctx.restore();
  }

  /** Put the colours, the shape and the arrows on the model as `look` says. */
  function draw() {
    if (!shown) return;
    const { data, found, mesh } = shown;
    const { colour } = scale(look.how, found.strength, found.peak);
    const position = mesh.geometry.getAttribute("position");
    const tint = mesh.geometry.getAttribute("color");
    const move = look.bent ? shown.times : 0;
    for (let i = 0; i < position.count * 3; i++) position.array[i] = data.v[i] + move * data.bent[i];
    position.needsUpdate = true;
    mesh.geometry.computeVertexNormals();
    // A little shade by the way each place faces, so that the shape still reads.
    const normal = mesh.geometry.getAttribute("normal").array;
    const paintOf = new T.Color();
    for (let i = 0; i < position.count; i++) {
      paintOf.set(colour(data.stress[i]));
      const lit = 0.72 + 0.28 * Math.abs(0.36 * normal[3 * i] - 0.48 * normal[3 * i + 1] + 0.8 * normal[3 * i + 2]);
      tint.array.set([paintOf.r * lit, paintOf.g * lit, paintOf.b * lit], 3 * i);
    }
    tint.needsUpdate = true;
    mesh.geometry.computeBoundingSphere();
    if (shown.entry.lines) shown.entry.lines.visible = !look.bent; // the edges do not bend
    viewer().invalidate();
  }

  function show(name, answer) {
    clear();
    const found = answer.stress;
    const data = {
      v: unpacked(answer.mesh.v, Float32Array),
      stress: unpacked(answer.mesh.stress, Float32Array),
      bent: unpacked(answer.mesh.bent, Float32Array),
    };
    const entry = viewer().bodies.get(name);
    const geometry = new T.BufferGeometry();
    geometry.setAttribute("position", new T.BufferAttribute(data.v.slice(), 3));
    geometry.setAttribute("color", new T.BufferAttribute(new Float32Array(data.v.length), 3));
    geometry.setIndex(new T.BufferAttribute(unpacked(answer.mesh.t, Uint32Array), 1));
    // Indexed points share a normal, which is right for colouring by place.
    const mesh = new T.Mesh(geometry, new T.MeshBasicMaterial({ vertexColors: true, toneMapped: false, side: T.DoubleSide }));
    mesh.userData.ref = { kind: "body", name };
    let top = 0;
    for (let i = 1; i < data.stress.length; i++) if (data.stress[i] > data.stress[top]) top = i;
    const low = [Infinity, Infinity, Infinity];
    const high = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < data.v.length; i++) {
      low[i % 3] = Math.min(low[i % 3], data.v[i]);
      high[i % 3] = Math.max(high[i % 3], data.v[i]);
    }
    const size = Math.max(...high.map((h, k) => h - low[k]));
    // Bent so far that it shows: a twentieth of the part's length, at a round number of times.
    const times = found.bent > 0 ? Math.max(1, Number((0.05 * size / found.bent).toPrecision(1))) : 1;
    const most = Math.max(...found.loads.map((load) => Math.hypot(...load.force)), 0);
    const arrows = [];
    for (const load of found.loads) {
      const force = new T.Vector3(...load.force);
      const amount = force.length();
      if (!(amount > 0.02 * most)) continue;
      const long = size * (0.08 + 0.17 * (amount / most));
      const from = new T.Vector3(...load.at).addScaledVector(force.normalize(), -long);
      arrows.push({ from: from.toArray(), to: load.at });
    }
    before = { mode: viewer().options.mode, forces: viewer().options.forces, joints: viewer().options.joints };
    viewer().setOptions({ mode: "xray", forces: false, joints: false });
    entry.group.add(mesh);
    entry.mesh.visible = false;
    shown = { name, entry, mesh, arrows, found, data, top, times };
    viewer().painters.add(paint);
    app.clock?.set({ t: Math.min(found.phase, 0.9999), playing: false });
    draw();
    app.emit("shown");
    write();
  }

  function legend(found) {
    const { ramp, ticks } = scale(look.how, found.strength, found.peak);
    const stops = Array.from({ length: 33 }, (_, i) => `${ramp(i / 32)} ${(i / 32) * 100}%`);
    return `<div class="st-ramp" style="background:linear-gradient(90deg, ${stops})"></div>
      <div class="st-ticks num">${ticks.map(([u, text]) =>
        `<span style="left:${(u * 100).toFixed(1)}%">${esc(text)}</span>`).join("")}<b>MPa</b></div>`;
  }

  function write() {
    const at = $(".st-result");
    at.hidden = !shown;
    if (!shown) return;
    const { found, name, times } = shown;
    const reserve = found.reserve != null
      ? `<p class="st-reserve ${stateClass(found.reserve) || (found.rounded != null ? "near" : "")}">Reserve ${
          found.rounded != null ? "less than " : ""}<b>${found.reserve.toFixed(found.reserve < 10 ? 2 : 0)}×</b>
         against the yield of ${esc(found.material)}, ${mpa(found.strength)} MPa</p>`
      : `<p class="st-reserve">No yield strength for ${esc(found.material)}, so no reserve.</p>`;
    at.innerHTML = `
      <p class="st-peak">${esc(cap(nice(name)))}, at ${found.time.toFixed(2)} s<b class="num">${found.rounded != null ? "over " : ""}${mpa(found.peak)} <i>MPa</i></b></p>
      ${reserve}
      ${verdict(found).map(([level, words]) => `<p class="${level}">${esc(words)}</p>`).join("")}
      ${legend(found)}
      <div class="seg" role="group" aria-label="Colours">${[["reserve", "By reserve"], ["part", "Spread over part"]].map(
        ([key, word]) => `<button type="button" data-how="${key}" aria-pressed="${look.how === key}">${word}</button>`).join("")}</div>
      <label class="st-check"><input type="checkbox" data-bent${look.bent ? " checked" : ""}> Bent shape, ${times}× as far as it moves</label>
      <label class="st-check"><input type="checkbox" data-loads${look.loads ? " checked" : ""}> Arrows for the loads</label>
      <details><summary>Loads used (${found.loads.length})</summary><ul>${found.loads.map((load) => {
        const force = Math.hypot(...load.force);
        const moment = Math.hypot(...load.moment);
        return `<li><b>${esc(nice(load.name))}</b> <span class="num">${force.toPrecision(3)} N${
          moment > 0.0005 ? `, ${moment.toPrecision(2)} N·m` : ""}</span><br>on ${esc(load.on)}</li>`;
      }).join("")}</ul></details>
      ${found.notes.map((note) => `<p class="quiet">${esc(cap(note))}.</p>`).join("")}
      <p class="quiet">For comparing shapes. One part, straight elastic material, boxes of ${found.boxes.toFixed(2)} mm.</p>`;
  }

  function busy(words, share = null) {
    const at = $(".st-busy");
    at.hidden = words == null;
    $("[data-go]").disabled = words != null;
    if (words == null) return;
    at.querySelector("p").textContent = words;
    const bar = at.querySelector("progress");
    if (share == null) bar.removeAttribute("value");
    else bar.value = share;
  }

  function stop() {
    turn++;
    if (job) app.stopJob(job).catch(() => {});
    job = null;
    busy(null);
  }

  async function go() {
    const name = part.value;
    const solid = app.solids.get(name);
    if (!solid) return;
    stop();
    clear();
    write();
    $(".st-error").hidden = true;
    const mine = ++turn;
    const id = (job = crypto.randomUUID());
    busy("Working out the loads");
    const follow = setInterval(async () => {
      const answer = await app.progressOf(id).catch(() => null);
      if (mine === turn && answer?.words) busy(answer.words, answer.share);
    }, 500);
    try {
      const answer = await app.stressOf({
        part: name,
        job: id,
        phase: $("[data-moment]").value === "here" ? Math.min(1, Math.max(0, viewer().phase ?? 0)) : null,
        mesh: { v: pack(Float32Array.from(solid.positions)), t: pack(Uint32Array.from(solid.index)) },
      });
      if (mine === turn) show(name, answer);
    } catch (error) {
      if (mine === turn) {
        $(".st-error").textContent = [error.message, ...(error.problems ?? [])].join(" ");
        $(".st-error").hidden = false;
      }
    } finally {
      clearInterval(follow);
      if (mine === turn) {
        job = null;
        busy(null);
      }
    }
  }

  function open() {
    on = true;
    fill();
    box.hidden = false;
    part.focus({ preventScroll: true });
    app.emit("shown");
  }

  function close() {
    if (!on) return;
    on = false;
    stop();
    clear();
    write();
    $(".st-error").hidden = true;
    box.hidden = true;
    app.emit("shown");
  }

  /** What is on the model no longer belongs to the design or the setup. */
  function stale(why) {
    if (!on) return;
    const had = shown || job;
    stop();
    clear();
    write();
    fill();
    if (had) {
      $(".st-error").textContent = why;
      $(".st-error").hidden = false;
    }
  }

  box.addEventListener("click", (e) => {
    const button = e.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("data-close")) close();
    else if (button.hasAttribute("data-go")) go();
    else if (button.hasAttribute("data-stop")) stop();
    else if (button.dataset.how) {
      look.how = button.dataset.how;
      draw();
      write();
      box.querySelector(`[data-how="${look.how}"]`).focus();
    }
  });
  box.addEventListener("change", (e) => {
    if (e.target.hasAttribute("data-bent")) look.bent = e.target.checked;
    else if (e.target.hasAttribute("data-loads")) look.loads = e.target.checked;
    else return;
    draw();
  });
  box.addEventListener("keydown", (e) => {
    e.stopPropagation(); // a letter typed here is not a command
    if (e.key === "Escape") close();
  });
  app.on("design", ({ fresh }) => (fresh ? close() : stale("The design has changed. Work the stresses out again.")));
  app.on("solids", () => stale("The shape has changed. Work the stresses out again."));
  app.on("loadcase", () => stale("The setup has changed. Work the stresses out again."));
  app.on("select", () => {
    if (on && !shown && !job) fill();
  });

  app.provide("stress", { run: () => (on ? close() : open()), on: () => on });
}
