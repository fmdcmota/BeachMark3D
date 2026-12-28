// What the page keeps in its own storage and the program keeps too, so that it outlasts a
// change of address. The program puts it back before the page starts (early.js).

import { post } from "./api.js";

const waiting = new Map();

/** Have the program keep what the page's storage holds under `key`, a moment from now. */
export function lasting(name, key, wait = 400) {
  clearTimeout(waiting.get(name));
  waiting.set(name, setTimeout(() => {
    let value = null;
    try {
      value = localStorage.getItem(key);
    } catch {
      // No storage: there is nothing to keep.
    }
    if (value != null) post("kept", { name, value }).catch(() => {});
  }, wait));
}
