// Copying, and saying whether it worked: Windows and the browser may refuse, which is no crash.

import { say } from "./inch.js";

export async function copyText(app, words, done = "Copied") {
  try {
    await navigator.clipboard.writeText(say(words));
  } catch {
    app.say("Not copied: the clipboard could not be used. Try again");
    return false;
  }
  app.say(done);
  return true;
}
