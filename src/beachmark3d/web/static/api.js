// The calls to the program behind the page, and the key it asks for.

const KEPT = "beachmark-key";
let key = null;

/** The key, from the window, from the address, or as kept by this tab. */
async function find() {
  if (globalThis.beachmarkKey) return globalThis.beachmarkKey;
  const given = new URLSearchParams(globalThis.location?.hash.slice(1));
  const ticket = given.get("t");
  let found = given.get("k");
  // Out of the address bar and the history before anything else happens.
  if (ticket || found) history.replaceState(null, "", location.pathname + location.search);
  if (!found && ticket) found = (await send("enter", { ticket })).key;
  try {
    if (found) sessionStorage.setItem(KEPT, found);
    else found = sessionStorage.getItem(KEPT);
  } catch {
    // Without storage the key lasts until the page is left.
  }
  return found ?? "";
}

async function send(action, payload, headers = {}) {
  const reply = await fetch(`api/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(payload),
  });
  return reply.json();
}

let crashed = null; // told of every answer that says the program itself went wrong
export const onCrash = (fn) => (crashed = fn);

// What server.py answers to a page that does not hold the key of this start.
const NO_KEY = "open the app from the address that 'beachmark ui' prints";

/** An address without its key is a mistake to put right, not a fault: one line, and no more. */
function askForAddress() {
  const line = document.createElement("p");
  line.style.padding = "24px";
  line.textContent = "To use BeachMark3D, open the whole address that 'beachmark ui' prints, with the part after #.";
  document.body.replaceChildren(line);
  return new Promise(() => {}); // nothing that waits for an answer goes on
}

export async function post(action, payload) {
  key ??= find();
  const reply = await send(action, payload, { "X-BeachMark-Key": (await key) ?? "" });
  if (reply?.error === NO_KEY && globalThis.document?.body) return askForAddress();
  if (reply?.crash) crashed?.(reply.crash);
  return reply;
}
