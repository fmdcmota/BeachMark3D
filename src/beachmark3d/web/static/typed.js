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
const inField = (value, from, unit, figures = 3) =>
  `${Number(parseQuantity(`${value} ${from}`, unit).number.toPrecision(figures))} ${unit}`;

/** A mass typed where a force belongs. Not taken as it is: 2 kg on a bench scale and 2 kg to be
 *  sped up are not the same. */
function weight(text, unit) {
  const [, , given] = MASS.exec(text) ?? [];
  if (!given || !same(unit, "N") || !unitDims(given) || !same(given, "kg")) return null;
  const newtons = parseQuantity(text, "kg").number * G;
  return { says: `${text} weighs ${quantity(three(newtons), "N")}`, use: inField(newtons, "N", unit) };
}

const DAYS = { day: 1, week: 7 };
const COUNT = String.raw`(\d+(?:\.\d+)?|\.\d+|a|an|one)`;
// "2 weeks", "a day", "2 weeks day and night".
const SPAN = new RegExp(String.raw`^(?:${COUNT}\s*)?(day|week)s?(?: (?:of )?(?:day and night|non-?stop))?$`, "i");
// "2 h a day", "2 h/day for 3 weeks".
const EACH_DAY = new RegExp(String.raw`^${COUNT}\s*(?:h|hr|hrs|hours?)\s*(?:a|per|each|/)\s*day(?: for ${COUNT}\s*(day|week)s?)?$`, "i");

const number = (text) => (text === undefined || /^[a-z]/i.test(text) ? 1 : Number(text));

/** Running time given in weeks or by the day. The field takes hours of running, and how many of
 *  a day's hours the machine runs is not for us to guess. */
function span(text, unit) {
  if (!same(unit, "h")) return null;
  let says;
  let hours;
  const each = EACH_DAY.exec(text);
  if (each) {
    const [, a, count, word] = each;
    const days = word ? number(count) * DAYS[word.toLowerCase()] : 365;
    hours = number(a) * days;
    says = word ? `${text} is` : `${text}, for a year, is`;
  } else {
    const found = SPAN.exec(text);
    if (!found) return null;
    hours = number(found[1]) * DAYS[found[2].toLowerCase()] * 24;
    says = `${text.replace(/ (of )?(day and night|non-?stop)$/i, "")} day and night is`;
  }
  return { says: `${says} ${quantity(Number(hours.toPrecision(4)), "h")}`, use: inField(hours, "h", unit, 6) };
}

/** What to offer for `text`, typed into a field of `unit` that cannot read it: {says, use}, or
 *  null. `use` is what to put into the field if the user takes it. */
export function offer(text, unit = "") {
  const typed = plain(String(text).trim().replace(/\s+/g, " "));
  if (!unit || !typed || parseQuantity(typed, unit).kind !== "bad") return null;
  return weight(typed, unit) ?? span(typed, unit);
}
