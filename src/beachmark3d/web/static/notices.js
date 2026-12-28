// What the results say above everything else: how far a test is, and which files are missing.

import { splitPath } from "./setup.js";
import { cap, esc, nice } from "./text.js";

/** How long a test still takes, or nothing while that is not known. */
export function timeLeft({ left } = {}) {
  if (left == null) return "";
  return `About ${left < 90 ? `${Math.max(1, Math.round(left))} s` : `${Math.round(left / 60)} min`} left`;
}

/** The line that stands for a test under way. */
export function testWords(progress, samples) {
  const { share, words } = progress ?? {};
  if (!words || share === 0) return `Testing, ${samples} samples`;
  if (share == null) return words;
  const time = timeLeft(progress ?? {}).toLowerCase();
  return `${words}, ${Math.round(100 * share)}%${time && `, ${time}`}`;
}

export function andList(names) {
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : (names[0] ?? "");
}

const unique = (missing, key) => [...new Set(missing.flatMap((m) => m[key]))];

/** The alert for a design that was opened without some of its files. */
export function missingAlert(design) {
  const missing = design?.missing ?? [];
  if (!missing.length) return "";
  const many = missing.length > 1;
  const parts = unique(missing, "parts").map(nice);
  const joints = unique(missing, "joints").map(nice);
  return (
    `<div class="banner" data-key="missing" role="alert"><p class="fails"><strong>` +
    `${missing.length} file${many ? "s are" : " is"} missing: ${esc(missing.map((m) => m.file).join(", "))}.</strong> ` +
    `${esc(cap(andList(parts)))} ${parts.length > 1 ? "are" : "is"} not drawn and cannot be tested` +
    `${joints.length ? `, nor can ${esc(andList(joints))}` : ""}.</p>` +
    `<button type="button" class="btn" data-add>Add the file${many ? "s" : ""}</button></div>`
  );
}

/** The paths of `open` values that no missing file would answer. */
export function withoutMissing(open, design) {
  const missing = design?.missing ?? [];
  const under = { part: unique(missing, "parts"), joint: unique(missing, "joints") };
  return open.filter((path) => {
    const [table, name] = splitPath(path);
    return !under[table]?.includes(name);
  });
}
