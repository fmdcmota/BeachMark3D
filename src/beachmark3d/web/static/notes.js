// Saved views, and notes pinned to a place on a part: listed in a pane, saved with the design and
// drawn into the report if chosen.

import { esc, nice } from "./text.js";
import { screenNow, showScreen } from "./project.js";
import * as recent from "./recent.js";

const MOST = 30; // of each, and every view is a picture in the report

const nextId = (list) => 1 + Math.max(0, ...list.map((x) => Number(x.id) || 0));

export function mountNotes(app, root) {
  let pinning = false;
  app.state.views = [];
  app.state.pins = [];

  const nameOf = (body) => app.named({ kind: "body", name: body });
  const bodyOf = (pin) => app.viewer?.bodies.get(pin.part);

  /** Keep the change: in the list of recent designs, and in the project that is open. */
  function set(key, list) {
    app.state[key] = list;
    draw();
    app.viewer?.invalidate();
    app.emit("changes");
    keep();
  }
  async function keep() {
    const { design, main, files, views, pins, sample } = app.state;
    if (!design) return;
    const entry = await recent.find(design.name, main);
    recent.remember(design.name, main, entry?.files ?? files, { views, pins, sample });
  }

  // ------------------------------------------------------------ on the model

  /** A numbered flag at the place of every pin whose part is shown. */
  function paint({ ctx }, onScreen) {
    const { viewer } = app;
    app.state.pins.forEach((pin, i) => {
      const body = bodyOf(pin);
      if (!body || !body.group.visible || !viewer) return;
      body.group.updateWorldMatrix(true, false);
      const at = onScreen(viewer.camera.position.clone().fromArray(pin.at).applyMatrix4(body.group.matrixWorld));
      if (!at) return;
      const [x, y] = at;
      const style = getComputedStyle(document.documentElement);
      ctx.save();
      ctx.strokeStyle = ctx.fillStyle = style.getPropertyValue("--text").trim() || "#222";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.arc(x, y, 2.5, 0, 7);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + 12, y - 16);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x + 17, y - 23, 9, 0, 7);
      ctx.fill();
      ctx.fillStyle = style.getPropertyValue("--panel").trim() || "#fff";
      ctx.font = "600 11px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(i + 1), x + 17, y - 23);
      ctx.restore();
    });
  }

  function stopPinning() {
    if (!pinning) return;
    pinning = false;
    if (app.viewer.tool === tool) app.viewer.tool = null;
    app.viewer.canvas.style.cursor = "";
    draw();
  }

  const tool = {
    move(x, y) {
      app.viewer.canvas.style.cursor = app.viewer.hit(x, y) ? "crosshair" : "";
    },
    leave() {},
    press(x, y) {
      const found = app.viewer.hit(x, y);
      if (!found) return app.say("Click on a part, or press Escape");
      const body = app.viewer.bodies.get(found.name);
      const at = body.group.worldToLocal(found.point.clone()).toArray();
      const id = nextId(app.state.pins);
      stopPinning();
      set("pins", [...app.state.pins, { id, part: found.name, at, text: "", report: true }]);
      root.querySelector(`[data-pin="${id}"] input.input`)?.focus();
    },
  };

  function pin() {
    if (pinning) return stopPinning();
    if (app.state.pins.length >= MOST) return app.say(`${MOST} notes is the most`);
    app.layout.open("notes");
    pinning = true;
    app.viewer.tool = tool;
    app.say("Click the place on a part for the note");
    draw();
  }
  addEventListener("keydown", (e) => {
    if (pinning && e.key === "Escape") {
      stopPinning();
      e.stopImmediatePropagation();
    }
  }, true);

  function saveView() {
    const { views } = app.state;
    if (views.length >= MOST) return app.say(`${MOST} views is the most`);
    const id = nextId(views);
    const { workspace, ...screen } = screenNow(app);
    app.layout.open("notes");
    set("views", [...views, { id, name: `View ${id}`, report: true, screen }]);
    root.querySelector(`[data-view="${id}"] input.input`)?.select();
  }

  // ------------------------------------------------------------ the pane

  const row = (kind, id, words, value, label, report) =>
    `<li data-${kind}="${esc(id)}"><button type="button" class="btn plain nt-go" data-go aria-label="Show ${esc(label)}">${esc(words)}</button>
      <input class="input" data-text value="${esc(value)}" aria-label="${esc(label)}" placeholder="${kind === "pin" ? "Note" : "Name"}" autocomplete="off">
      <label class="nt-report"><input type="checkbox" data-report${report ? " checked" : ""}>In the report</label>
      <button type="button" class="btn plain square" data-remove aria-label="Remove ${esc(label)}">×</button></li>`;

  function draw() {
    const { design, views, pins } = app.state;
    if (!design) return (root.innerHTML = "");
    root.innerHTML = `<div class="pane-head"><h2 class="grow">Views and notes</h2>
        <button type="button" class="btn" data-save>Save this view</button>
        <button type="button" class="btn" data-pinning aria-pressed="${pinning}">Pin a note</button></div>
      ${views.length || pins.length ? "" : `<p class="quiet nt-none">A view keeps the camera, the cut and the hidden parts.
        A note is pinned to a place on a part. Both are saved with the project, and go into the report.</p>`}
      <ul class="nt-list">${views.map((v) => row("view", v.id, "Show", v.name, v.name, v.report)).join("")}
        ${pins.map((p, i) => row("pin", p.id, `${i + 1} ${nameOf(p.part)}`, p.text, `note ${i + 1} on ${nameOf(p.part)}`, p.report)).join("")}</ul>`;
  }

  const found = (target) => {
    const li = target.closest("li");
    if (!li) return null;
    const key = "view" in li.dataset ? "views" : "pins";
    const id = Number(li.dataset.view ?? li.dataset.pin);
    return { key, id, item: app.state[key].find((x) => Number(x.id) === id) };
  };
  root.addEventListener("click", ({ target }) => {
    if (target.closest("[data-save]")) return saveView();
    if (target.closest("[data-pinning]")) return pin();
    const at = found(target);
    if (!at?.item) return;
    if (target.closest("[data-remove]")) return set(at.key, app.state[at.key].filter((x) => x !== at.item));
    if (!target.closest("[data-go]")) return;
    if (at.key === "views") showScreen(app, at.item.screen);
    else {
      app.show([at.item.part], true);
      app.select({ kind: "body", name: at.item.part });
    }
  });
  root.addEventListener("change", ({ target }) => {
    const at = found(target);
    if (!at?.item) return;
    const change = "report" in target.dataset ? { report: target.checked }
      : { [at.key === "views" ? "name" : "text"]: target.value.trim() };
    const focus = document.activeElement;
    const list = app.state[at.key].map((x) => (x === at.item ? { ...x, ...change } : x));
    // What is focused stays so: the list is drawn again after the focus has moved on.
    setTimeout(() => {
      set(at.key, list);
      if (focus && !document.contains(focus)) {
        root.querySelector(`[data-${at.key === "views" ? "view" : "pin"}="${at.id}"] input`)?.focus();
      }
    });
  });

  app.on("design", (what) => {
    draw();
    if (!what?.fresh) return;
    stopPinning();
    const { design, main, views, pins } = app.state;
    recent.find(design.name, main).then((entry) => {
      // A project that has been opened meanwhile brings its own.
      if (app.state.views === views && app.state.pins === pins && !views.length && !pins.length) {
        app.state.views = entry?.views ?? [];
        app.state.pins = entry?.pins ?? [];
        app.viewer?.invalidate();
      }
      draw();
    });
  });
  app.on("pins", () => {
    draw();
    app.viewer?.invalidate();
  });
  app.on("names", draw);

  // ------------------------------------------------------------ the report

  /** The chosen views as pictures, and the chosen notes, as HTML for the report; "" if none. */
  app.reportExtra = async () => {
    const { viewer } = app;
    const views = app.state.views.filter((v) => v.report);
    const pins = app.state.pins;
    const noted = pins.map((p, i) => ({ ...p, number: i + 1 })).filter((p) => p.report);
    if (!viewer || (!views.length && !noted.length)) return "";
    const before = screenNow(app);
    const all = pins;
    const shots = [];
    try {
      app.state.pins = noted; // only the chosen ones are drawn, and numbered as listed
      viewer.prints.add(paint);
      for (const view of views.length ? views : [{ name: "Notes", screen: null }]) {
        showScreen(app, view.screen);
        viewer.settle();
        const image = new Image();
        image.src = viewer.picture({ width: 1600, height: 900 });
        await image.decode();
        const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height });
        canvas.getContext("2d").drawImage(image, 0, 0);
        shots.push({ name: view.name, src: canvas.toDataURL("image/jpeg", 0.85) });
      }
    } finally {
      viewer.prints.delete(paint);
      app.state.pins = all;
      showScreen(app, before);
    }
    const list = noted.length
      ? `<h3>Notes</h3><ol>${noted.map((p) => `<li>${esc(nice(nameOf(p.part)))}: ${esc(p.text || "(no words)")}</li>`).join("")}</ol>` : "";
    return `<h2>Views and notes</h2>${shots.map((s) => `<p><img src="${s.src}" alt="${esc(s.name)}" style="width:100%"><br>${esc(s.name)}</p>`).join("")}${list}`;
  };

  if (app.viewer) app.viewer.painters.add(paint);
  app.provide("saveview", saveView);
  app.provide("pinnote", { run: pin, on: () => pinning, can: () => Boolean(app.viewer) || "Not without the 3D view" });
  app.provide("viewsnotes", () => app.layout.open("notes"));
  draw();
}
