// The designs opened lately, kept in this browser's own storage. Nothing leaves the computer.
// Where storage is refused, as in some private windows, there is simply no list.

export const MOST = 10;
export const MOST_BYTES = 20 * 1024 * 1024;

const listeners = new Set();
let queue = Promise.resolve(); // one change at a time

/** The newest first, as many as fit. The oldest go first; one too large for all is not kept. */
export function trim(list) {
  const kept = [];
  let bytes = 0;
  for (const entry of [...list].sort((a, b) => b.at - a.at)) {
    if (entry.bytes > MOST_BYTES) continue;
    bytes += entry.bytes;
    if (kept.length === MOST || bytes > MOST_BYTES) break;
    kept.push(entry);
  }
  return kept;
}

const UNITS = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]];

/** How long ago, in words. */
export function ago(at, now = Date.now()) {
  const seconds = (now - at) / 1000;
  const found = UNITS.find(([, size]) => seconds >= size);
  if (!found) return "just now";
  const [unit, size] = found;
  return new Intl.RelativeTimeFormat("en-GB", { numeric: "auto" }).format(-Math.floor(seconds / size), unit);
}

/** Run `use` on the one object store, and give what it asked for. */
function stored(mode, use) {
  return new Promise((yes, no) => {
    const opening = indexedDB.open("beachmark", 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore("recent");
    opening.onerror = () => no(opening.error);
    opening.onsuccess = () => {
      const db = opening.result;
      try {
        const work = db.transaction("recent", mode);
        const asked = use(work.objectStore("recent"));
        work.oncomplete = () => (db.close(), yes(asked.result));
        work.onabort = work.onerror = () => (db.close(), no(work.error));
      } catch (error) {
        db.close();
        no(error);
      }
    };
  });
}

/** [{name, main, files, at, bytes}], newest first. */
export async function list() {
  try {
    await queue;
    return (await stored("readonly", (store) => store.get("list"))) ?? [];
  } catch {
    return [];
  }
}

function change(to) {
  queue = queue.then(async () => {
    try {
      const now = (await stored("readonly", (store) => store.get("list"))) ?? [];
      await stored("readwrite", (store) => store.put(to(now), "list"));
    } catch {
      return; // no storage, no list
    }
    for (const fn of listeners) fn();
  });
  return queue;
}

export function remember(name, main, files) {
  const bytes = new Blob(Object.values(files)).size;
  const entry = { name, main, files, at: Date.now(), bytes };
  if (bytes > MOST_BYTES) return queue;
  return change((now) => trim([entry, ...now.filter((e) => e.name !== name || e.main !== main)]));
}

export const clear = () => change(() => []);

export const onChange = (fn) => listeners.add(fn);
