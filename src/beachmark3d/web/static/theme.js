// Colours with a meaning. Everything else on screen stays neutral.

// Safe to failed: steel blue, pale, straw, orange, red. It also reads in greyscale.
const RAMP = [
  [0.0, [70, 120, 168]],
  [0.35, [138, 178, 190]],
  [0.6, [236, 201, 110]],
  [0.8, [240, 132, 58]],
  [1.0, [222, 45, 38]],
];

export const FORCE = { load: "#ff9a3c", joint: "#45c4f0", drive: "#b58cff", mesh: "#8fd16a" };

export function ramp(x) {
  const t = Math.min(1, Math.max(0, x));
  for (let i = 1; i < RAMP.length; i++) {
    const [a, from] = RAMP[i - 1];
    const [b, to] = RAMP[i];
    if (t <= b) return from.map((c, k) => c + ((to[k] - c) * (t - a)) / (b - a));
  }
  return RAMP.at(-1)[1];
}

/** 0 for a reserve of 10 or more, 0.8 at 1.5, and 1 at 1 or below. */
export function risk(reserve) {
  if (reserve == null) return 0;
  if (reserve <= 1) return 1;
  if (reserve < 1.5) return 1 - (0.2 * (reserve - 1)) / 0.5;
  return Math.max(0, 0.8 * (1 - Math.log(reserve / 1.5) / Math.log(10 / 1.5)));
}

export function riskLevel(reserve) {
  if (reserve == null) return "ok";
  return reserve < 1 ? "bad" : reserve < 1.5 ? "warn" : "ok";
}

/** A CSS colour that follows the theme, for text and marks in the panels. */
export function riskColor(reserve) {
  return `var(--${riskLevel(reserve)})`;
}

export function rampCss(x) {
  return `rgb(${ramp(x).map(Math.round).join(", ")})`;
}

export function getTheme() {
  return document.documentElement.dataset.theme;
}

export function setTheme(name) {
  document.documentElement.dataset.theme = name;
  try {
    localStorage.setItem("beachmark-theme", name);
  } catch {
    // Private windows may refuse storage. The choice then lasts for this page.
  }
}
