// What people type into a number field that the reading of fields does not take as it stands.
// units.py reads the same spellings from a file.

const PRINTED = [["²", "2"], ["³", "3"], ["°C", "degC"], ["°F", "degF"], ["°", "deg"], ["W/m2K", "W/m2/K"]];
const UNDER = String.raw`[A-Za-zµ]+[23]?`;
const BRACKET = new RegExp(String.raw`\/\s*\(\s*(${UNDER}(?:(?:\s*[·*]\s*|\s+)${UNDER})*)\s*\)`, "g");

/** The text with what the program itself prints, such as mm³/(N·m), spelled as mm3/N/m. */
export function plain(text) {
  let out = String(text);
  for (const [printed, typed] of PRINTED) out = out.replaceAll(printed, typed);
  return out.replace(BRACKET, (_, inside) => inside.split(/[·*\s]+/).map((u) => `/${u}`).join(""));
}
