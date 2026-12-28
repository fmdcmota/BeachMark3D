// What people type into a number field that the reading of fields does not take as it stands.
// units.py reads the same spellings from a file. Where the field cannot take something without
// guessing, `offer` says what it would amount to, and the user decides.

import { parseQuantity, unitDims } from "./setup-fields.js";
import { quantity } from "./text.js";

const PRINTED = [["²", "2"], ["³", "3"], ["°C", "degC"], ["°F", "degF"], ["°", "deg"], ["W/m2K", "W/m2/K"]];
const UNDER = String.raw`[A-Za-zµ]+[23]?`;
const BRACKET = new RegExp(String.raw`\/\s*\(\s*(${UNDER}(?:(?:\s*[·*]\s*|\s+)${UNDER})*)\s*\)`, "g");

// "1/2" or "1 1/2" before a unit, at the start of a value: one number, not a division by "2 in".
const FRACTION = /(^|±|\+\/-|\(|\bto )(\s*)([+-]?)(?:(\d+)[ -])?(\d+)\s*\/\s*(\d+)(?=\s*[A-Za-zµ])/g;

const fraction = (all, before, gap, sign, whole, over, under) =>
  Number(under) ? `${before}${gap}${sign}${Number((Number(whole ?? 0) + over / under).toPrecision(10))}` : all;

/** The text with what the program itself prints, such as mm³/(N·m), spelled as mm3/N/m, and a
 *  fraction before a unit written as one number. */
export function plain(text) {
  let out = String(text);
  for (const [printed, typed] of PRINTED) out = out.replaceAll(printed, typed);
  out = out.replace(BRACKET, (_, inside) => inside.split(/[·*\s]+/).map((u) => `/${u}`).join(""));
  return out.replace(FRACTION, fraction);
}

const G = 9.80665;
const NUMBER = String.raw`(\d+(?:\.\d+)?|\.\d+)`;
const MASS = new RegExp(String.raw`^${NUMBER}\s*([A-Za-z]+)$`);
const same = (a, b) => String(unitDims(a)) === String(unitDims(b));
const three = (x) => Number(x.toPrecision(3));

/** `value` of `from`, as what to type into a field of `unit`. */
const inField = (value, from, unit) => `${three(parseQuantity(`${value} ${from}`, unit).number)} ${unit}`;

/** A mass typed where a force belongs. Not taken as it is: 2 kg on a bench scale and 2 kg to be
 *  sped up are not the same. */
function weight(text, unit) {
  const [, , given] = MASS.exec(text) ?? [];
  if (!given || !same(unit, "N") || !unitDims(given) || !same(given, "kg")) return null;
  const newtons = parseQuantity(text, "kg").number * G;
  return { says: `${text} weighs ${quantity(three(newtons), "N")}`, use: inField(newtons, "N", unit) };
}

/** What to offer for `text`, typed into a field of `unit` that cannot read it: {says, use}, or
 *  null. `use` is what to put into the field if the user takes it. */
export function offer(text, unit = "") {
  const typed = plain(String(text).trim().replace(/\s+/g, " "));
  if (!unit || !typed || parseQuantity(typed, unit).kind !== "bad") return null;
  return weight(typed, unit);
}
