// What goes into a picture or a film of the model besides the model: its labels and the key,
// written on a canvas as they look on the page, and the recording of a film from its frames.

import * as T from "./vendor/three.js";

const FONT = '"Hanken Grotesk", "Segoe UI", system-ui, sans-serif';
export const font = (size, weight = 500) => `${weight} ${size}px ${FONT}`;

/** How much two boxes, {left, top, w, h}, have in common, in px². */
export const overlap = (a, b) =>
  Math.max(0, Math.min(a.left + a.w, b.left + b.w) - Math.max(a.left, b.left)) *
  Math.max(0, Math.min(a.top + a.h, b.top + b.h) - Math.max(a.top, b.top));

/** How much of a box lies inside a convex outline, from 0 to 1, by a grid of points. */
export function within(box, outline) {
  if (outline.length < 3) return 0;
  let inside = 0;
  for (let i = 0; i < 5; i++) for (let j = 0; j < 3; j++) {
    const [x, y] = [box.left + (box.w * (i + 0.5)) / 5, box.top + (box.h * (j + 0.5)) / 3];
    const side = outline.map(([ax, ay], k) => {
      const [bx, by] = outline[(k + 1) % outline.length];
      return Math.sign((bx - ax) * (y - ay) - (by - ay) * (x - ax));
    });
    if (side.every((s) => s >= 0) || side.every((s) => s <= 0)) inside++;
  }
  return inside / 15;
}

/** Offsets from the point to the corner of a label, best first. */
function offsets({ w, h, callout, above, outline }) {
  const out = [];
  if (callout) {
    if (above != null) out.push([-w / 2, above], [-w * 0.15, above], [-w * 0.85, above]);
    for (const up of [44, 72, 108, 150]) out.push([-w / 2, -up - h], [-24, -up - h], [24 - w, -up - h]);
    for (const down of [40, 80]) out.push([-w / 2, down], [-24, down], [24 - w, down]);
    out.push([48, -h / 2], [-48 - w, -h / 2]);
    if (outline) {
      for (const r of [90, 140, 190, 250, 320]) for (let i = 0; i < 16; i++) {
        const a = (i * Math.PI) / 8;
        out.push([Math.cos(a) * (r + w / 2) - w / 2, Math.sin(a) * r - h / 2]);
      }
    }
    return out;
  }
  for (const r of [16, 28, 44, 64, 90]) {
    for (const [x, y] of [[1, -1], [-1, -1], [1, 1], [-1, 1], [0, -1.3], [1.3, 0], [-1.3, 0], [0, 1.3]]) {
      out.push([x * r + (x > 0 ? 0 : x < 0 ? -w : -w / 2), y * r + (y > 0 ? 0 : y < 0 ? -h : -h / 2)]);
    }
  }
  return out;
}

/** A place for each label, {x, y, w, h, callout, above, last}, that covers no other label, no
 *  labelled point and nothing in `blocked`. The offset kept in `last` is tried first, so that a
 *  label does not jump while the mechanism moves. One with the `outline` of the model, going round,
 *  stands beside the model where there is room, and hides as little of it as can be elsewhere. */
export function placeLabels(labels, { width, height, blocked }) {
  const taken = [...blocked, ...labels.map(({ x, y }) => ({ left: x - 5, top: y - 5, w: 10, h: 10 }))];
  return labels.map((label) => {
    const { x, y, w, h, last, outline } = label;
    let best = null;
    for (const offset of last ? [last, ...offsets(label)] : offsets(label)) {
      const box = {
        left: Math.min(Math.max(x + offset[0], 8), width - w - 8),
        top: Math.min(Math.max(y + offset[1], 8), height - h - 8),
        w, h, offset,
      };
      let cost = taken.reduce((sum, other) => sum + overlap(box, other), 0);
      if (outline) {
        const far = Math.hypot(Math.max(box.left - x, 0, x - box.left - w), Math.max(box.top - y, 0, y - box.top - h));
        cost = (cost && 1e4 + cost) + within(box, outline) * 260 + far - (offset === last ? 90 : 0);
      }
      if (!best || cost < best.cost) best = { ...box, cost };
      if (cost === 0) break;
    }
    taken.push({ ...best, left: best.left - 4, top: best.top - 4, w: w + 8, h: h + 8 });
    return best;
  });
}

const kept = new WeakMap(); // label -> where it stood in the last frame, so that it stays there

/** Write the labels of the model and the key over a picture, in the px of its layout. */
export function paintNotes(ctx, viewer) {
  const { width, height } = viewer.view;
  const styles = getComputedStyle(viewer.root);
  const colour = (name) => styles.getPropertyValue(name).trim();
  const point = new T.Vector3();
  const seen = viewer.labels.items.flatMap((item) => {
    if (!item.shown) return [];
    item.where(point).project(viewer.camera);
    if (point.z >= 1 || Math.abs(point.x) > 1 || Math.abs(point.y) > 1) return [];
    return [{ item, x: ((point.x + 1) / 2) * width, y: ((1 - point.y) / 2) * height }];
  });
  const blocked = (viewer.legend?.room({ width, height }) ?? [])
    .map(({ width: w, height: h }) => ({ left: 0, top: height - h, w, h }));
  ctx.textBaseline = "middle";

  // Force figures stand by the tails of their arrows, with a soft edge of the view's colour.
  ctx.font = font(12);
  for (const { item, x, y } of seen.filter((s) => s.item.kind === "force")) {
    const text = item.el.textContent;
    const [w, h] = [ctx.measureText(text).width + 8, 18];
    const sides = [[8, -h - 4], [-w - 8, -h - 4], [8, 4], [-w - 8, 4], [-w / 2, -h - 16], [-w / 2, 16]];
    const free = (side) => {
      const box = { left: x + sides[side][0], top: y + sides[side][1], w, h };
      return box.left >= 4 && box.left + w <= width - 4 && box.top >= 4 && box.top + h <= height - 4 &&
        blocked.every((other) => !overlap(box, other)) && box;
    };
    const side = [kept.get(item.el), ...sides.keys()].find((i) => i !== undefined && free(i));
    if (side === undefined) continue;
    kept.set(item.el, side);
    const found = free(side);
    blocked.push(found);
    ctx.save();
    ctx.fillStyle = colour("--text");
    ctx.shadowColor = colour("--view");
    ctx.shadowBlur = 4;
    for (let i = 0; i < 3; i++) ctx.fillText(text, found.left + 4, found.top + h / 2);
    ctx.restore();
  }

  const tags = seen.filter((s) => s.item.kind === "rank").map((s) => ({ ...s, ...measureTag(ctx, s.item.el) }))
    .sort((a, b) => b.callout - a.callout);
  const boxes = placeLabels(tags.map((t) => ({ ...t, above: null, last: kept.get(t.el) })), { width, height, blocked });
  tags.forEach((tag, i) => {
    kept.set(tag.el, boxes[i].offset);
    paintTag(ctx, tag, boxes[i], colour);
  });
  viewer.legend?.paint(ctx, { width, height });
}

function measureTag(ctx, el) {
  const callout = el.classList.contains("first") || el.classList.contains("selected");
  const big = el.classList.contains("first");
  const size = 12;
  const rank = el.querySelector(".rank").textContent;
  const what = el.querySelector(".what > span:not(.reserve)").textContent;
  const figure = el.querySelector(".reserve");
  const paths = [...el.querySelectorAll(".what svg path")];
  ctx.font = font(size, 600);
  const number = Math.max(big ? 22 : 20, ctx.measureText(rank).width + 10);
  const reserve = figure ? ctx.measureText(figure.textContent).width + 10 : 0;
  ctx.font = font(size);
  const text = ctx.measureText(what).width;
  const w = callout ? number + (big ? 6 : 2) + (paths.length ? 22 : 0) + text + reserve + 8 : number;
  return { el, callout, big, size, rank, what, figure, paths, number, text, w, h: big ? 22 : 20 };
}

function paintTag(ctx, tag, box, colour) {
  const { el, x, y, w, h, callout, big, size } = tag;
  const { left, top } = box;
  const chosen = el.classList.contains("selected");
  const ink = colour(chosen ? "--ink-text" : "--text");
  // The leader, from the point on the part to the nearest point of the label.
  const end = [Math.min(Math.max(x, left + 8), left + w - 8), Math.min(Math.max(y, top), top + h)];
  ctx.strokeStyle = ctx.fillStyle = colour("--text");
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(...end);
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(x, y, 2.5, 0, 2 * Math.PI);
  ctx.fill();

  ctx.beginPath();
  ctx.roundRect(left - 1, top - 1, w + 2, h + 2, 3);
  ctx.fillStyle = colour(chosen ? "--ink" : "--edge-2");
  ctx.fill();
  ctx.beginPath();
  ctx.roundRect(left, top, w, h, 2);
  ctx.fillStyle = colour(chosen ? "--ink" : "--panel");
  ctx.fill();

  const middle = top + h / 2 + 0.5;
  const tone = (node) => (chosen ? ink : getComputedStyle(node).color);
  ctx.font = font(size, 600);
  ctx.textAlign = "center";
  ctx.fillStyle = tone(el.querySelector(".rank"));
  ctx.fillText(tag.rank, left + tag.number / 2, middle);
  ctx.textAlign = "left";
  if (!callout) return;
  let at = left + tag.number;
  if (big) {
    ctx.fillStyle = colour("--hair-2");
    ctx.fillRect(at - 1, top, 1, h);
    at += 6;
  } else at += 2;
  if (tag.paths.length) {
    paintIcon(ctx, tag.paths, at, top + h / 2 - 8, ink);
    at += 22;
  }
  ctx.font = font(size);
  ctx.fillStyle = ink;
  ctx.fillText(tag.what, at, middle);
  if (!tag.figure) return;
  ctx.font = font(size, 600);
  ctx.fillStyle = tone(tag.figure);
  ctx.fillText(tag.figure.textContent, at + tag.text + 10, middle);
}

/** An icon of icons.js, 16 px square with its corner at `left`, `top`. */
function paintIcon(ctx, paths, left, top, ink) {
  ctx.save();
  ctx.translate(left, top);
  ctx.lineWidth = 1.4;
  ctx.lineCap = ctx.lineJoin = "round";
  ctx.strokeStyle = ctx.fillStyle = ink;
  for (const path of paths) {
    const shape = new Path2D(path.getAttribute("d"));
    ctx.globalAlpha = Number(path.getAttribute("opacity") ?? 1);
    ctx.setLineDash((path.getAttribute("stroke-dasharray") ?? "").split(" ").filter(Boolean).map(Number));
    if (path.getAttribute("fill") === "currentColor") ctx.fill(shape, path.getAttribute("fill-rule") ?? "nonzero");
    else ctx.stroke(shape);
  }
  ctx.restore();
}

const FORMATS = ["video/mp4;codecs=avc1.640033", "video/mp4;codecs=avc1", "video/webm;codecs=vp9", "video/webm"];

/** Wait for the moment `at`, and then for the screen, so that two frames never share a refresh
 *  and lose one. A hidden page has no refresh, and goes by the clock alone. */
async function due(at) {
  do {
    await new Promise((done) => {
      const late = setTimeout(done, Math.max(50, at - performance.now()));
      requestAnimationFrame(() => {
        clearTimeout(late);
        done();
      });
    });
  } while (performance.now() < at - 8);
}

/** Record frames, given as image Blobs, at an even `fps`. They are ready before the recording
 *  starts, so that each is shown at its time. */
export async function playInto(frames, { width, height, fps, progress, signal }) {
  // The first recording stutters while the video encoder is made ready, so one is thrown away.
  await recordOnce(Array(12).fill(frames[0]), { width, height, fps, signal });
  return recordOnce(frames, { width, height, fps, progress, signal });
}

async function recordOnce(frames, { width, height, fps, progress, signal }) {
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [width, height];
  const ctx = canvas.getContext("2d", { alpha: false });
  const stream = canvas.captureStream(0);
  const [track] = stream.getVideoTracks();
  const type = FORMATS.find((t) => MediaRecorder.isTypeSupported(t));
  const recorder = new MediaRecorder(stream, {
    mimeType: type, videoBitsPerSecond: Math.min(40e6, Math.round(width * height * fps * 0.22)),
  });
  const parts = [];
  recorder.ondataavailable = (e) => e.data.size && parts.push(e.data);
  const stopped = new Promise((done, failed) => {
    recorder.onstop = done;
    recorder.onerror = (e) => failed(e.error);
  });
  const ahead = frames.slice(0, 4).map((f) => createImageBitmap(f)); // decoded before they are due
  let began = 0;
  for (let i = 0; i < frames.length; i++) {
    if (signal?.aborted) {
      if (i) recorder.stop();
      track.stop();
      signal.throwIfAborted();
    }
    const bitmap = await ahead.shift();
    if (i + 4 < frames.length) ahead.push(createImageBitmap(frames[i + 4]));
    if (i === 0) {
      recorder.start();
      began = performance.now();
    }
    await due(began + (i * 1000) / fps);
    ctx.drawImage(bitmap, 0, 0);
    track.requestFrame();
    bitmap.close();
    progress?.(0.5 + (0.5 * (i + 1)) / frames.length);
  }
  await new Promise((done) => setTimeout(done, 1000 / fps)); // the last frame has its time too
  recorder.stop();
  await stopped;
  track.stop();
  return new Blob(parts, { type: type.split(";")[0] });
}
