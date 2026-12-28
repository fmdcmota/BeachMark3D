// What a saved file is called, so that the next one of the same design does not take its place.

/** A design's name as part of a file name. */
export const fileName = (name) => String(name).replace(/[<>:"/\\|?*\x00-\x1f]/g, " ").trim() || "design";

/** "press linkage, test 3": the name, and the number of the test on screen if there is one that
 *  belongs to the setup as it is now. */
export function nameWithTest({ design, tests = [], result, stale }, title = "") {
  const n = result && !stale ? tests.find((t) => t.result === result)?.n : null;
  return fileName(title || design?.name || "") + (n ? `, test ${n}` : "");
}
