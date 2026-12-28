// What the study says of the design as it is: it follows the design after a value has been
// taken over, and stands beside the figure of the test where the two differ.

import { valueText } from "./study-chart.js";

/** Give `done` the present values of the design. True if what it holds as "now" changed. */
export function follow(done, variables, material) {
  let changed = false;
  for (const side of ["variable", "up"]) {
    const found = done[side] && variables.find((v) => v.key === done[side].key);
    if (found && found.now !== done[side].now) {
      done[side] = { ...done[side], now: found.now };
      changed = true;
    }
  }
  if (done.part && material) {
    for (const point of done.points) {
      const now = point.material === material;
      changed ||= Boolean(point.now) !== now;
      point.now = now;
    }
  }
  return changed;
}

/** The point of the study that is the design as it is, if it was tried. */
function present(done) {
  if (done.part) return done.points.find((p) => p.now);
  const sides = [done.variable, done.up].filter(Boolean);
  return done.points.find((p) => sides.every((v) => p.at[v.key] === v.now));
}

const figure = (x) => `${x >= 10 ? ">10" : x.toPrecision(2)}×`;

/** One sentence on why the lowest reserve here is not the one a test gives, or "".
 *  `report` is that of a test of the design as it is now, or null. */
export function besideTest(done, report) {
  const point = done && present(done);
  if (!point || point.gap) return "";
  const [lowest] = Object.entries(point.results ?? {}).sort((a, b) => a[1].reserve - b[1].reserve);
  if (!lowest) return "";
  const [mode, { reserve, title }] = lowest;
  const at = [done.variable, done.up].filter(Boolean).map((v) => valueText(v.now, v.unit)).join(" and ");
  const where = at ? `At ${at}, as now,` : "As the design is now,";
  const row = report?.ranking.find((r) => r.mode === mode);
  const tested = row?.reserve.median;
  if (typeof tested !== "number") {
    return `${where} the reserves here are of typical values. A test takes the median of many samples, so its figures will differ.`;
  }
  if (figure(tested) === figure(reserve)) return "";
  const name = `${title.charAt(0).toLowerCase()}${title.slice(1)}`;
  return `${where} ${name}: ${figure(reserve)} here, ${figure(tested)} in the test. The study takes every input at its typical value; the test takes the median of ${report.samples.toLocaleString("en-GB")} samples.`;
}
