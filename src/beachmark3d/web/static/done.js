// Says to the program's own window that a test is done, so that it can flash its button in the
// taskbar if it is not in front. No sound and no notice.

export function mountDone(app) {
  app.on("result", (what) => {
    if (what?.ran) globalThis.chrome?.webview?.postMessage(JSON.stringify({ done: true }));
  });
}
