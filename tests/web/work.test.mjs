// node --test tests/web/work.test.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import * as recent from "../../src/beachmark3d/web/static/recent.js";
import { createApp } from "../../src/beachmark3d/web/static/store.js";

globalThis.FileList = class {};
globalThis.matchMedia = () => ({ matches: true });
globalThis.requestAnimationFrame = (fn) => setTimeout(fn);

// As much of the browser's storage as recent.js uses.
let kept;
globalThis.indexedDB = {
  open() {
    const opening = {};
    const work = { objectStore: () => ({
      get: () => ({ result: structuredClone(kept) }),
      put: (value) => ({ result: (kept = structuredClone(value)) }),
    }) };
    opening.result = { close() {}, transaction: () => (setTimeout(() => work.oncomplete()), work) };
    setTimeout(() => opening.onsuccess());
    return opening;
  },
};

const design = { name: "Thing", main: "main.asm.txt", joints: [], meshes: [], motion: null, bodies: [] };
const server = {
  open: () => ({ design, draft: { duty: { life: "5 h" } }, draft_notes: [], asks: [], schema: {}, problems: [] }),
  start: () => ({ files: { "main.asm.txt": "x" }, main: "main.asm.txt" }),
  move: () => ({ motion: null }),
};
globalThis.fetch = async (url) => ({ json: async () => ({ ok: true, ...server[url.slice("api/".length)]() }) });

beforeEach(() => (kept = undefined));

const life = (app) => app.state.loadcase.duty.life;

async function changed() {
  const app = createApp();
  await app.openGiven();
  app.setLoadcase("duty.life", "9 h");
  await app.keepWork();
  return app;
}

test("a change is kept, and then nothing would be lost", async () => {
  const app = await changed();
  assert.deepEqual([app.fileDiffers(), app.unsaved()], [true, false]);
  assert.equal(kept.list[0].work.loadcase.duty.life, "9 h");
});

test("from Recent the work is put back, and one step of undo leaves it again", async () => {
  await changed();
  const app = createApp();
  await app.openRecent(kept.list[0]);
  assert.deepEqual([life(app), app.state.kept.restored, app.canUndo()], ["9 h", true, false]);
  app.useKept();
  assert.deepEqual([life(app), app.state.kept], ["5 h", null]);
  app.undo();
  assert.equal(life(app), "9 h");
});

test("from the files the work is offered, and kept until something is changed", async () => {
  await changed();
  const app = createApp();
  await app.openGiven();
  assert.deepEqual([life(app), app.state.kept.restored], ["5 h", false]);
  assert.equal(kept.list[0].work.loadcase.duty.life, "9 h");
  app.useKept();
  assert.equal(life(app), "9 h");
});

test("a design that was only looked at has nothing to offer", async () => {
  const app = createApp();
  await app.openGiven();
  await app.openGiven();
  assert.equal(app.state.kept, null);
  assert.equal(kept.list[0].work, undefined);
});

test("when the work was done is said with the day", () => {
  const now = new Date(2026, 11, 28, 18, 0).getTime();
  assert.equal(recent.when(new Date(2026, 11, 28, 16, 20).getTime(), now), "today at 16:20");
  assert.equal(recent.when(new Date(2026, 11, 27, 23, 5).getTime(), now), "yesterday at 23:05");
  assert.equal(recent.when(new Date(2026, 11, 12, 9, 0).getTime(), now), "on 12 December at 09:00");
});
