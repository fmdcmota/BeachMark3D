// Copying, and saying whether it worked: Windows and the browser may refuse, which is no crash.

export async function copyText(app, words, done = "Copied") {
  try {
    await navigator.clipboard.writeText(words);
  } catch {
    app.say("Not copied: the clipboard could not be used. Try again");
    return false;
  }
  app.say(done);
  return true;
}
