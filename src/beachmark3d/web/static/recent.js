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

/** Whether it could be kept. */
function change(to) {
  const done = queue.then(async () => {
    try {
      const now = (await stored("readonly", (store) => store.get("list"))) ?? [];
      await stored("readwrite", (store) => store.put(to(now), "list"));
    } catch {
      return false; // no storage, no list
    }
    for (const fn of listeners) fn();
    return true;
  });
  queue = done;
  return done;
}

/** Whether files of this size can be kept at all. */
export const fits = (files) => typeof indexedDB !== "undefined" && new Blob(Object.values(files)).size <= MOST_BYTES;

/** Put a design at the top of the list. `more` is {work, sample, remark}: what is not given stays
 *  as it was, and null takes it out. */
export async function remember(name, main, files, more = {}) {
  if (!fits(files)) return false;
  const bytes = new Blob([...Object.values(files), JSON.stringify(more.work ?? "")]).size;
  const same = (e) => e.name === name && e.main === main;
  return change((now) => {
    const entry = { ...now.find(same), name, main, files, at: Date.now(), bytes, ...more };
    return trim([entry, ...now.filter((e) => !same(e))]);
  });
}

export const find = async (name, main) => (await list()).find((e) => e.name === name && e.main === main);

/** "today at 16:20", "yesterday at 16:20" or "on 12 December at 16:20". */
export function when(at, now = Date.now()) {
  const day = new Date(at);
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86400000);
  const time = day.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const date = days === 0 ? "today" : days === 1 ? "yesterday"
    : `on ${day.toLocaleDateString("en-GB", { day: "numeric", month: "long" })}`;
  return `${date} at ${time}`;
}

export const clear = () => change(() => []);

export const onChange = (fn) => listeners.add(fn);
