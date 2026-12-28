// The large icons of the command bar, on a 32 px grid, drawn for this program. Each is a list of parts
// as in icons.js: a plain path is a 1.4 line. A first letter changes that: 1 a light face, 2 a
// darker one, * solid, : dashed.

import { icon } from "./icons.js";

const circle = (x, y, r) => `M${x - r} ${y}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
const wheel = (x, y, r, teeth, height) => {
  const corners = Array.from({ length: teeth }, (_, i) =>
    [[-0.3, r - height], [-0.17, r], [0.17, r], [0.3, r - height]].map(([at, from]) => {
      const turn = ((i + at) * 2 * Math.PI) / teeth - Math.PI / 2;
      return `${(x + from * Math.cos(turn)).toFixed(2)} ${(y + from * Math.sin(turn)).toFixed(2)}`;
    })).flat();
  return `M${corners.join("L")}z`;
};
const G1 = wheel(12, 19.5, 9.5, 11, 2.6);
const G2 = wheel(24.4, 9.2, 6.2, 7, 2.3);

const LARGE = {
  open: ["2M4.5 26.5v-20h8.5l3 3.5h11.5v4h-19z", "M4.5 26V6.5h8.5l3 3.5h11.5v3.5", "1M4.5 26.5l5-13h20l-5 13z", "M4.5 26.5l5-13h20l-5 13z"],
  import: ["1M16 3.5l7 3.7v7.6l-7 3.7-7-3.7V7.2z", "2M9 7.2l7 3.7v7.6l-7-3.7z", "M16 3.5l7 3.7v7.6l-7 3.7-7-3.7V7.2zM9 7.2l7 3.7 7-3.7M16 10.9v7.6", "M4.5 20.5v7h23v-7", "M16 21v1.5", "*M12.5 21.5h7L16 25.5z"],
  ruler: ["1M5.5 14.5h21v13h-21z", "M5.5 14.5h21v13h-21z", circle(12, 21, 3.5), "2" + circle(12, 21, 3.5), "M5.5 3.5v8M26.5 3.5v8M8 7.5h16", "*M5.5 7.5l4.5-2.2v4.4zM26.5 7.5l-4.5-2.2v4.4z", "M20.5 18v6"],
  material: ["1" + circle(16, 16, 11.5), "2M19 4.9a11.5 11.5 0 0 1-9.5 20.6 11.5 11.5 0 1 0 9.5-20.6z", circle(16, 16, 11.5), "M9.5 13.5a7.5 7.5 0 0 1 4.5-4.7"],
  measure: ["1M2.5 7.5h27v5h-27z", "M2.5 7.5h27v5h-27z", "M6.5 7.5v2.5M10.5 7.5v2.5M14.5 7.5v2.5", "1M2.5 12.5h6v9l-3 6h-3z", "M2.5 12.5v15h3l3-6v-9", "2M17.5 5.5h9v9h-3v7l-3 6h-3z", "M17.5 5.5h9v9h-3v7l-3 6h-3z", "M10.5 23.5h5", "*M8.5 23.5l3-1.7v3.4zM17.5 23.5l-3-1.7v3.4z"],
  check: ["1M8.5 10.5c3 0 3.5 2 6 2h3c2.5 0 3-2 6-2a5.5 5.5 0 0 1 0 11c-3 0-3.5-2-6-2h-3c-2.5 0-3 2-6 2a5.5 5.5 0 0 1 0-11z", "M8.5 10.5c3 0 3.5 2 6 2h3c2.5 0 3-2 6-2a5.5 5.5 0 0 1 0 11c-3 0-3.5-2-6-2h-3c-2.5 0-3 2-6 2a5.5 5.5 0 0 1 0-11z", circle(8.5, 16, 2), circle(23.5, 16, 2), "M8.5 27v-2.5M23.5 27v-2.5M16 3.5v3.5", "*M13 6h6l-3 4.5z"],
  motor: ["1M4.5 9.5h15v14h-15z", "2M4.5 9.5h4v14h-4z", "M4.5 9.5h15v14h-15zM8.5 9.5v14", "M12 13.5h4.5M12 16.5h4.5M12 19.5h4.5", "1M19.5 14.5h9v4h-9z", "M19.5 14.5h9v4h-9z", "M6.5 23.5v4h11v-4", "M10.5 9.5v-4h6v4"],
  load: ["1M5.5 21.5h21v6h-21z", "M5.5 21.5h21v6h-21z", "M9 27.5l3-6M15 27.5l3-6M21 27.5l3-6", "2M14 3.5h4v9h-4z", "M14 12.5v-9h4v9", "*M10.5 12.5h11L16 20z"],
  joint: ["1M10.5 4.5h12v8h-12zM10.5 19.5h12v8h-12z", "M10.5 4.5h12v8h-12zM10.5 19.5h12v8h-12z", "M10.5 9l4.5-4.5M13.5 12.5l8-8M19.5 12.5l3-3M10.5 24l4.5-4.5M13.5 27.5l8-8M19.5 27.5l3-3", "2M4.5 12.5h24v7h-24z", "M4.5 12.5h24v7h-24z", "1M2.5 10.5h3v11h-3z", "M2.5 10.5h3v11h-3z", ":M1 16h30"],
  gear: ["1" + G1, G1, "2" + G2, G2, circle(12, 19.5, 2.5), circle(24.4, 9.2, 1.5)],
  clock: ["1" + circle(16, 16, 11.5), "2M16 16V4.5a11.5 11.5 0 0 1 10 17.2z", circle(16, 16, 11.5), "M16 8.5V16l5.5 3.3"],
  run: ["*M9.5 5.5l17 10.5-17 10.5z", "M9.5 5.5l17 10.5-17 10.5z"],
  stop: ["*M8.5 8.5h15v15h-15z", "M8.5 8.5h15v15h-15z"],
  callout: ["1M3.5 4.5h17v9h-17z", "M3.5 4.5h17v9h-17z", "M9.5 4.5v9M12.5 9h5", "M6 7.5l1-.5v4.5", "M12 13.5l8.5 10"],
  loop: ["M25.5 9.8A11.5 11.5 0 1 0 27.5 16", "*M27.8 5v7.3l-6.5-2.8z", "1M12.5 10l9.5 6-9.5 6z", "M12.5 10l9.5 6-9.5 6z"],
  life: ["M8.5 4.5h15M8.5 27.5h15", "1M10.5 4.5v4c0 4.5 4.5 5 4.5 7.5s-4.5 3-4.5 7.5v4h11v-4c0-4.5-4.5-5-4.5-7.5s4.5-3 4.5-7.5v-4z", "M10.5 4.5v4c0 4.5 4.5 5 4.5 7.5s-4.5 3-4.5 7.5v4M21.5 4.5v4c0 4.5-4.5 5-4.5 7.5s4.5 3 4.5 7.5v4", "2M12 9.5h8c-.8 2.5-3 3.5-4 5-1-1.5-3.2-2.5-4-5zM10.5 27.5v-2.5c1.5-2.2 4-3 5.5-3s4 .8 5.5 3v2.5z"],
  changes: ["1M3.5 12.5h7v11h-7z", "M3.5 12.5h7v11h-7z", "2M20.5 5.5h8v18h-8z", "M20.5 5.5h8v18h-8z", "M12.5 18h2.5", "*M14.5 15.3l4 2.7-4 2.7z", "M2 27.5h28"],
  compare: ["1M3.5 5.5h11v21h-11z", "M3.5 5.5h11v21h-11z", "2M17.5 5.5h11v21h-11z", "M17.5 5.5h11v21h-11z", "M6.5 10h5M6.5 14h3M6.5 18h4M20.5 10h5M20.5 14h5M20.5 18h2"],
  sweep: ["1M5 25.5C10 24 13 12 27.5 9v17.5H5z", "M4.5 4.5v22h23.5", "M5 24.5C11 23 13 12 27 8.5", ":M5 15.5h23", "*" + circle(9.2, 21.9, 1.9) + circle(15, 14.8, 1.9) + circle(22.5, 10, 1.9)],
  optimise: ["1M7 6.5c2 11 5.5 14 9.5 14s7-4 10-11.5V26.5H7z", "M4.5 4.5v22h23.5", "M7 6.5c2 11 5.5 14 9.5 14s7-4 10-11.5", "M16.5 6v5", "*M13.5 11h6l-3 4.5z", "*" + circle(16.5, 20.5, 2)],
  report: ["1M7.5 3.5h12l5 5v20h-17z", "2M19.5 3.5v5h5z", "M7.5 3.5h12l5 5v20h-17zM19.5 3.5v5h5", "M11 12.5h10M11 15.5h6", "M11 23.5h10M14 21v2.5M17.5 18.5v5"],
  picture: ["1M3.5 6.5h25v19h-25z", "2M4 25l7.5-9.5 5 6 3.5-4L28 25z", "M3.5 6.5h25v19h-25z", "M4 24.5l7.5-9 7.5 9.5M16.7 21.5l3.3-4 8 7", "*" + circle(21.5, 11.5, 2)],
  film: ["1M3.5 7.5h25v17h-25z", "M3.5 7.5h25v17h-25zM8.5 7.5v17M23.5 7.5v17M3.5 13h5M3.5 19h5M23.5 13h5M23.5 19h5", "*M13.5 12l6.5 4-6.5 4z"],
  library: ["1M4.5 5.5h6v21h-6zM16.5 5.5h6v21h-6z", "2M10.5 8.5h6v18h-6z", "M4.5 5.5h6v21h-6zM10.5 8.5h6v18h-6zM16.5 5.5h6v21h-6z", "M22.5 8l3.5-1 4 19-3.5.7z", "M6.5 10h2M18.5 10h2M12.5 13h2"],
  map: ["1M4.5 4.5h23v23h-23z", "2M20 4.5h7.5V20H20z", "2M12 4.5h8v8h-8z", "M4.5 4.5h23v23h-23zM12 4.5v23M20 4.5v23M4.5 12.5h23M4.5 20h23"],
  print: ["M9.5 11.5v-8h13v8", "1M4.5 11.5h23v11h-23z", "M9.5 22.5h-5v-11h23v11h-5", "2M9.5 18.5h13v9h-13z", "M9.5 18.5h13v9h-13z", "M12.5 21.5h7M12.5 24.5h4", "*M22.5 14h2v1.5h-2z"],
  export: ["1M16 13.5l8 4v7l-8 4-8-4v-7z", "2M8 17.5l8 4v7l-8-4z", "M16 13.5l8 4v7l-8 4-8-4v-7zM8 17.5l8 4 8-4M16 21.5v7", "M16 10V6", "*M12.5 6.5h7L16 2z"],
  plus: ["1M13 8.5l8 4v8l-8 4-8-4v-8z", "2M5 12.5l8 4v8l-8-4z", "M13 8.5l8 4v8l-8 4-8-4v-8zM5 12.5l8 4 8-4M13 16.5v8", "M25 4.5v8M21 8.5h8"],
  "eye-off": ["1M3.5 16c3.5-6 8-8.5 12.5-8.5S25 10 28.5 16c-3.5 6-8 8.5-12.5 8.5S7 22 3.5 16z", "M3.5 16c3.5-6 8-8.5 12.5-8.5S25 10 28.5 16c-3.5 6-8 8.5-12.5 8.5S7 22 3.5 16z", "2" + circle(16, 16, 4), circle(16, 16, 4), "M6.5 27l19-22"],
  temperature: ["1M11.5 19V6.5a2.5 2.5 0 0 1 5 0V19a5 5 0 1 1-5 0z", "M11.5 19V6.5a2.5 2.5 0 0 1 5 0V19a5 5 0 1 1-5 0z", "*" + circle(14, 23.2, 2.6), "M14 21V12", "M20.5 7.5h5M20.5 11.5h3M20.5 15.5h5"],
  gravity: ["1M10.5 4.5h11v9h-11z", "M10.5 4.5h11v9h-11z", "M16 13.5v5", "*M12 17.5h8L16 23z", "2M4.5 25.5h23v3h-23z", "M4.5 25.5h23"],
  fixed: ["1M4.5 12.5h23v6h-23z", "2M4.5 18.5h23v8h-23z", "M4.5 12.5h23v14h-23zM4.5 18.5h9.5M18 18.5h9.5", "1M11.5 6.5h9v6h-9z", "M11.5 6.5h9v6h-9zM14.5 6.5v3M17.5 6.5v3", "M14 12.5V22l2 2 2-2v-9.5M14 15.5l4 1.5M14 18.5l4 1.5"],
  forces: ["1M10.5 13.5h12v12h-12z", "M10.5 13.5h12v12h-12z", "*" + circle(16.5, 19.5, 2), "M16.5 19.5l8.5-8.5M16.5 19.5H7", "*M28.5 7.5l-1.4 5.8-4.4-4.4zM2.5 19.5l5.4-3.1v6.2z"],
  joints: ["M11.4 9.7l9.2 1.7M22.3 15.1l-7.2 6.5M9 12.4l3 8.7", "1" + circle(8, 9, 3.5) + circle(24, 12, 3.5) + circle(13, 24.5, 3.5), circle(8, 9, 3.5) + circle(24, 12, 3.5) + circle(13, 24.5, 3.5), "*" + circle(8, 9, 1.2) + circle(24, 12, 1.2) + circle(13, 24.5, 1.2)],
  plot: ["1M4.5 22c4 0 5-12 9-12s5 8 8.5 8 3-6 6-6v15.5h-23.5z", "M4.5 4.5v23h23.5", "M4.5 22c4 0 5-12 9-12s5 8 8.5 8 3-6 6-6", "*" + circle(13.5, 10, 2)],
  history: ["1" + circle(16, 16, 11.5), "M7.6 8.2A11.5 11.5 0 1 1 4.5 16", "*M4.3 4.3l7.6 1.4-5.2 5.6z", "M16 9.5V16l4.5 3"],
  warning: ["1M16 4.5l12.5 22h-25z", "M16 4.5l12.5 22h-25z", "M16 12v7", "*" + circle(16, 22.75, 1.25)],
};

const PAINT = {
  1: 'fill="currentColor" stroke="none" style="opacity:var(--face-1)"',
  2: 'fill="currentColor" stroke="none" style="opacity:var(--face-2)"',
  "*": 'fill="currentColor" stroke="none"',
  ":": 'stroke-dasharray="2.5 2.5" opacity=".7"',
};
const draw = (part) => (PAINT[part[0]] ? `<path d="${part.slice(1)}" ${PAINT[part[0]]}/>` : `<path d="${part}"/>`);

// The one with colour, because it shows the scale itself: far from failing to failed.
const HEAT = `<path d="M4.5 4.5h23v23h-23z" fill="rgb(127,168,186)"/>
  <path d="M27.5 27.5v-23H8a19.5 19.5 0 0 0 19.5 19.5z" fill="rgb(215,196,127)"/>
  <path d="M27.5 18.5v-14h-14a14 14 0 0 0 14 14z" fill="rgb(239,150,72)"/>
  <path d="M27.5 12.5v-8h-8a8 8 0 0 0 8 8z" fill="rgb(222,45,38)"/><path d="M4.5 4.5h23v23h-23z"/>`;

export const largeNames = [...Object.keys(LARGE), "heat"];

/** A large icon, or the small one of that name drawn larger where there is no large drawing. */
export const large = (name) => {
  if (!largeNames.includes(name)) return icon(name, 26);
  return `<svg class="icon" viewBox="0 0 32 32" width="32" height="32" aria-hidden="true">`
    + `<g fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">`
    + `${name === "heat" ? HEAT : LARGE[name].map(draw).join("")}</g></svg>`;
};
