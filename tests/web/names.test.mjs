// node --test tests/web/names.test.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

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
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
/** Until the browser's storage holds what `holds` looks for; it gives up after 5 s. */
async function stored(holds) {
  for (let i = 0; i < 500 && !holds(kept?.list[0]); i++) await wait(10);
  assert.ok(holds(kept?.list[0]), "it was never stored");
}

beforeEach(() => (kept = undefined));

async function start() {
  const app = createApp();
  await app.openGiven();
  return app;
}
const rod = { kind: "body", name: "rod_2" };

test("a name of its own is shown until it is taken back, and undo knows it", async () => {
  const app = await start();
  assert.equal(app.named(rod), "Rod 2");
  app.rename(rod, "  Main   rod ");
  assert.equal(app.named(rod), "Main rod");
  assert.equal(app.named({ kind: "joint", name: "rod_2" }), "Rod 2"); // a joint may be called the same
  assert.equal(app.undoName(), "Rod 2 renamed");
  app.undo();
  assert.equal(app.named(rod), "Rod 2");
  app.redo();
  app.rename(rod, "");
  assert.equal(app.named(rod), "Rod 2");
  app.rename(rod, "Rod 2"); // the name it has
  assert.deepEqual(app.state.names, {});
});

test("copies that are named together keep their numbers, and one can have its own", async () => {
  const app = await start();
  app.rename({ kind: "body", name: "pin" }, "Peg");
  assert.equal(app.named({ kind: "body", name: "pin[1]" }), "Peg 2");
  app.rename({ kind: "body", name: "pin[1]" }, "Long peg");
  assert.deepEqual([0, 1].map((i) => app.named({ kind: "body", name: `pin[${i}]` })), ["Peg 1", "Long peg"]);
});

test("a name changes nothing of the setup, and is there when the design is opened again", async () => {
  const app = await start();
  app.rename(rod, "Main rod");
  await stored((entry) => entry?.names?.["body rod_2"] === "Main rod");
  assert.deepEqual([app.fileDiffers(), app.state.stale], [false, false]);
  const again = await start();
  assert.equal(again.named(rod), "Main rod");
});

test("a name does not take away the earlier work that is offered", async () => {
  const first = await start();
  first.setLoadcase("duty.life", "9 h");
  await first.keepWork();
  const app = await start();
  assert.equal(app.state.kept.restored, false);
  app.rename(rod, "Main rod");
  app.undo();
  app.redo();
  await wait(1200); // the work is kept a second after a change
  assert.equal(app.state.kept?.restored, false);
  assert.equal(kept.list[0].work.loadcase.duty.life, "9 h");
  app.useKept();
  assert.equal(app.state.loadcase.duty.life, "9 h");
  assert.equal(app.named(rod), "Main rod");
});
