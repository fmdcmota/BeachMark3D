// Words and numbers as they are shown, the same in every panel.

import { say } from "./inch.js";

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);

export const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** A name from a design as a person would write it. */
export const nice = (name) =>
  String(name).replace(/\[(\d+)\]/g, (_, n) => ` ${Number(n) + 1}`).replace(/_/g, " ");

const RAISED = { "-": "⁻", 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹" };

/** Three significant figures, with thousands separated. */
export function fmt(x) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "-";
  if (x === 0) return "0";
  if (Math.abs(x) >= 1e7 || Math.abs(x) < 1e-3) {
    const [digits, power] = x.toExponential(2).split("e");
    return `${Number(digits)}×10${[...String(Number(power))].map((c) => RAISED[c]).join("")}`;
  }
  return Number(x.toPrecision(3)).toLocaleString("en-GB", { maximumFractionDigits: 6 });
}

export function percent(share) {
  if (share === null || share === undefined) return "-";
  if (share > 0 && share < 0.005) return "<1%";
  if (share < 1 && share >= 0.995) return ">99%"; // never 100% when something survived
  return `${Math.round(share * 100)}%`;
}

const two = (x) => Number(x.toPrecision(2)).toLocaleString("en-GB");

/** Running time in the unit a person would use. */
export function duration(hours) {
  if (hours === null || hours === undefined || !Number.isFinite(hours)) return "never";
  if (hours <= 0) return "first cycle";
  const seconds = hours * 3600;
  if (seconds < 1) return "under 1 s";
  if (seconds < 59.5) return `${two(seconds)} s`;
  if (seconds < 3570) return `${two(seconds / 60)} min`;
  if (hours < 99.5) return `${two(hours)} h`;
  if (hours > 1e5) return "over 100,000 h";
  return `${fmt(hours)} h`;
}

export const UNITS = {
  "": "", "N*m": "N·m", "N*mm": "N·mm", um: "µm", degC: "°C", deg: "°", "mm3/N/m": "mm³/(N·m)",
  "mm2": "mm²", "mm3": "mm³", "kg/m3": "kg/m³", "g/cm3": "g/cm³", "W/m/K": "W/(m·K)", "W/m2K": "W/(m²·K)", "W/m2/K": "W/(m²·K)", "W/m^2/K": "W/(m²·K)", "MPa m/s": "MPa·m/s",
};

/** A unit as it is printed. The typed form, such as N*m, stays what is stored. */
export function unit(text) {
  if (Object.hasOwn(UNITS, text)) return UNITS[text];
  return String(text).replace(/\*/g, "·").replace(/\^?2\b/g, "²").replace(/\^?3\b/g, "³").replace(/\bum\b/g, "µm");
}

/** A sentence from the checks, with the units in it as they are printed. */
export const prose = (text) =>
  String(text).replace(/(\d) ?([A-Za-z][\w*/^]*)/g, (all, digit, u) => {
    if (!Object.hasOwn(UNITS, u)) return all;
    return `${digit}${UNITS[u] === "°" ? "" : " "}${UNITS[u]}`;
  });

/** A number with its unit: 30 N, 0.3 N·m, 20°. */
export function quantity(x, u = "") {
  const shown = unit(u);
  return say(`${fmt(x)}${shown && shown !== "°" ? " " : ""}${shown}`);
}

/** A reserve to the two figures that an estimate earns. */
export function times(reserve) {
  if (reserve === null || reserve === undefined) return "-";
  if (reserve >= 10) return ">10×";
  if (reserve === 0) return "0×";
  return `${reserve.toPrecision(reserve < 0.1 ? 1 : 2)}×`;
}
