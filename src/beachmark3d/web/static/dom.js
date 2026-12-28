// Drawing helpers for the panels.

export const svg = (body, cls = "icon") =>
  `<svg class="${cls}" viewBox="0 0 20 20" aria-hidden="true" focusable="false">${body}</svg>`;

const keyOf = (n) => (n.nodeType === 1 ? `${n.nodeName} ${n.dataset.key ?? ""}` : n.nodeName);

// Patch the page towards `next` so that focus, typing and scrolling survive a redraw.
function patch(old, next) {
  if (old.nodeType !== 1) {
    if (old.data !== next.data) old.data = next.data;
    return;
  }
  for (const { name } of [...old.attributes]) {
    if (!next.hasAttribute(name)) old.removeAttribute(name);
  }
  for (const { name, value } of [...next.attributes]) {
    if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  }
  // Read before the children move over: a new option leaves `next` for the page.
  const picked = old.nodeName === "SELECT" && (next.querySelector("option[selected]") ?? next.querySelector("option"));
  patchChildren(old, next);
  if (old.nodeName === "INPUT" && old !== old.ownerDocument.activeElement) {
    old.value = next.getAttribute("value") ?? "";
    old.checked = next.hasAttribute("checked");
  }
  if (old.nodeName === "SELECT") {
    old.value = picked?.getAttribute("value") ?? "";
  }
}

function patchChildren(old, next) {
  const pool = new Map();
  for (const child of old.childNodes) {
    const key = keyOf(child);
    if (!pool.has(key)) pool.set(key, []);
    pool.get(key).push(child);
  }
  let cursor = old.firstChild;
  for (const want of [...next.childNodes]) {
    const have = pool.get(keyOf(want))?.shift();
    if (have) patch(have, want);
    const node = have ?? want;
    if (node === cursor) cursor = cursor.nextSibling;
    else old.insertBefore(node, cursor);
  }
  for (const rest of pool.values()) rest.forEach((n) => n.remove());
}

let drawing = false;
const waiting = new Map(); // element -> what it is to show, asked for while another was drawn

/**
 * Draw `element` as `html`. A field that is moved loses the focus on the way, and the browser tells
 * of that, and of what was typed in it, there and then. What is asked to be drawn meanwhile waits
 * until this drawing is done, or the two would move the same nodes.
 */
export function morph(element, html) {
  waiting.delete(element); // the newest is the one that counts
  waiting.set(element, html);
  if (drawing) return;
  drawing = true;
  try {
    for (const [next, words] of waiting) {
      waiting.delete(next);
      draw(next, words);
    }
  } finally {
    drawing = false;
    waiting.clear();
  }
}

function draw(element, html) {
  const template = element.ownerDocument.createElement("template");
  template.innerHTML = html;
  const doc = element.ownerDocument;
  const focused = element.contains(doc.activeElement) ? doc.activeElement : null;
  patchChildren(element, template.content);
  if (focused?.isConnected && doc.activeElement !== focused) focused.focus({ preventScroll: true });
}

/** Bring `element` into sight by scrolling its own list, so that the app's frame stays put. */
export function reveal(element, centre = false) {
  const list = element.closest(".scroll");
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const behavior = calm ? "auto" : "smooth";
  // On a narrow screen the list does not scroll; the page does.
  if (!list || list.scrollHeight <= list.clientHeight) {
    element.scrollIntoView({ block: "nearest", behavior });
    return;
  }
  const box = element.getBoundingClientRect();
  const frame = list.getBoundingClientRect();
  let by = 0;
  if (centre) by = box.top + box.height / 2 - (frame.top + frame.height / 2);
  else if (box.top < frame.top) by = box.top - frame.top;
  else if (box.bottom > frame.bottom) by = box.bottom - frame.bottom;
  list.scrollBy({ top: by, behavior });
}
