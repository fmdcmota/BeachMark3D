// Icons on a 16 px grid, drawn for this app.
// Each is a list of parts: a plain path is a 1.4 line. A first letter changes that:
// ~ the light second layer (the body or the thing held still), * solid, : a faint or
// dashed line.

const GEAR = "M7 1.5h2l.25 2 1.2.45 1.35-1.2 1.45 1.45-1.2 1.55.45 1.2 2 .05v2l-2 .25-.45 1.2 1.2 1.35" +
  "-1.45 1.45-1.55-1.2-1.2.45-.05 2H7l-.25-2-1.2-.45-1.35 1.2-1.45-1.45 1.2-1.55-.45-1.2L1.5 9V7l2-.25" +
  ".45-1.2-1.2-1.35L4.2 2.75l1.55 1.2 1.2-.45z";
const circle = (x, y, r) => `M${x - r} ${y}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
const CUBE = "M8 1.5l5.5 3v7L8 14.5l-5.5-3v-7z";
const MOTOR = "M1.5 4.5h8v7h-8z";

const ICONS = {
  // files and actions
  open: ["M1.5 12.5v-10h4l1.5 2h5.5v2", "~M1.5 13l2.5-6.5h11L12.5 13z", "M1.5 13l2.5-6.5h11L12.5 13z"],
  save: ["M2.5 2.5h8.5l2.5 2.5v8.5h-11z", "M5.5 2.5v3h4v-3", "~M4.5 13.5v-5h7v5z", "M4.5 13.5v-5h7v5"],
  undo: ["M5.5 3l-3 3.5 3 3.5", "M2.5 6.5h7.5a3.5 3.5 0 0 1 0 7H7"],
  redo: ["M10.5 3l3 3.5-3 3.5", "M13.5 6.5H6a3.5 3.5 0 0 0 0 7h3"],
  run: ["~M4.5 2.5l9 5.5-9 5.5z", "M4.5 2.5l9 5.5-9 5.5z"],
  stop: ["~M3.5 3.5h9v9h-9z", "M3.5 3.5h9v9h-9z"],
  report: ["M3.5 1.5h6l3 3v10h-9z", "~M9.5 1.5v3h3z", "M9.5 1.5v3h3", "M5.5 7.5h5M5.5 9.5h5M5.5 11.5h3"],
  picture: ["M1.5 2.5h13v11h-13z", "~M2 13l4-5 2.5 3L10 9.5l4 3.5z", "M2 12.5l4-4.5 4.5 5", `*${circle(10.75, 5.75, 1.25)}`],
  settings: ["M1.5 4.5h7M12.5 4.5h2M1.5 11.5h2M7.5 11.5h7", `~${circle(10.5, 4.5, 2)}`, circle(10.5, 4.5, 2),
    `~${circle(5.5, 11.5, 2)}`, circle(5.5, 11.5, 2)],
  theme: [circle(8, 8, 5.5), "*M8 2.5a5.5 5.5 0 0 1 0 11z"],
  sidebar: ["M2.5 2.5h11v11h-11z", "~M2.5 2.5h4v11h-4z", "M6.5 2.5v11"],
  results: ["M2.5 1.5v13", "M5 4.5h8.5M5 8h5.5M5 11.5h2.5"],
  search: [`~${circle(7, 7, 4.5)}`, circle(7, 7, 4.5), "M10.5 10.5l3.5 3.5"],
  close: ["M4 4l8 8M12 4l-8 8"],
  plus: ["M7.5 2.5v10M2.5 7.5h10"],
  minus: ["M2.5 7.5h10"],
  more: [`*${circle(3, 8, 1.25)}${circle(8, 8, 1.25)}${circle(13, 8, 1.25)}`],
  chevron: ["M4 6l4 4 4-4"],
  check: ["M2.5 8.5l3.5 3.5 7.5-8"],
  warning: ["~M7.5 2l6.5 11.5H1z", "M7.5 2l6.5 11.5H1z", "M7.5 6v3.5", "*M6.75 11.5a.75.75 0 1 0 1.5 0a.75.75 0 1 0-1.5 0z"],
  question: [circle(7.5, 7.5, 6), "M5.75 6a1.75 1.75 0 1 1 2.6 1.5c-.6.4-.85.7-.85 1.5", "*M6.6 11a.9.9 0 1 0 1.8 0a.9.9 0 1 0-1.8 0z"],
  info: [circle(7.5, 7.5, 6), "M7.5 7v4", "*M6.6 4.5a.9.9 0 1 0 1.8 0a.9.9 0 1 0-1.8 0z"],
  pick: ["~M3.5 1.5l9.5 8H8.5l-3 4z", "M3.5 1.5l9.5 8H8.5l-3 4z"],
  target: [circle(7.5, 7.5, 4.5), "M7.5 .5v4M7.5 10.5v4M.5 7.5h4M10.5 7.5h4"],
  eye: ["M1.5 8C3 5 5.3 3.5 8 3.5S13 5 14.5 8C13 11 10.7 12.5 8 12.5S3 11 1.5 8z", `~${circle(8, 8, 2.25)}`, circle(8, 8, 2.25)],
  "eye-off": ["M4.3 4.9C3.1 5.6 2.2 6.7 1.5 8 3 11 5.3 12.5 8 12.5c1 0 1.9-.2 2.7-.6M6.5 3.700C7 3.56 7.5 3.5 8 3.500c2.7 0 5 1.5 6.5 4.5-.5 1-1.1 1.8-1.8 2.5", "M2.5 2.5l11 11"],
  lock: ["~M3.5 7.5h9v6h-9z", "M3.5 7.5h9v6h-9z", "M5.5 7.5V5a2.5 2.5 0 0 1 5 0v2.5"],
  play: ["*M4.5 2.5l9 5.5-9 5.5z", "M4.5 2.5l9 5.5-9 5.5z"],
  pause: ["*M4 3h2.5v10H4zM9.5 3H12v10H9.5z"],
  step: ["*M3.5 3.5l6.5 4.5-6.5 4.5z", "M3.5 3.5l6.5 4.5-6.5 4.5zM12.5 3v10"],
  loop: ["M2.5 8V7.5a3 3 0 0 1 3-3h8", "M11 2l2.5 2.5L11 7", "M13.5 8v.5a3 3 0 0 1-3 3h-8", "M5 9l-2.5 2.5L5 14"],

  // the mechanism
  part: ["~M2.2 9.8l7.6-7.6a2.8 2.8 0 0 1 4 4l-7.6 7.6a2.8 2.8 0 0 1-4-4z", "M2.2 9.8l7.6-7.6a2.8 2.8 0 0 1 4 4l-7.6 7.6a2.8 2.8 0 0 1-4-4z", circle(4.25, 11.75, 1), circle(11.75, 4.25, 1)],
  joint: ["M5.5 8.800V2.500M7.2 10.500h7.3", `~${circle(5.5, 10.5, 3.5)}`, circle(5.5, 10.5, 3.5), `*${circle(5.5, 10.5, 1)}`],
  turn: [`~${circle(8, 8, 2.5)}`, circle(8, 8, 2.5), "M13.5 8A5.5 5.5 0 1 1 8 2.5", "*M8 .5l3.5 2L8 4.5z"],
  slide: ["~M4.5 7.5h7v5h-7z", "M4.5 7.5h7v5h-7z", "M1 13.5h14", "M3.5 3.5h9", "*M1 3.5l3.5-2v4zM15 3.5l-3.5-2v4z"],
  "turn-slide": ["M3.5 13h9", "*M1 13l3.5-2v4zM15 13l-3.5-2v4z", "M11.25 5.75A3.25 3.25 0 1 1 8 2.5", "*M8 .5l3 2-3 2z", `*${circle(8, 5.75, 1.25)}`],
  fixed: ["~M4.5 2.5h7v6h-7z", "M4.5 2.5h7v6h-7z", "M1.5 8.5h13", "M5 9l-3 4.500M9 9l-3 4.500M13 9l-3 4.5"],
  gear: [`~${GEAR}${circle(8, 8, 2)}`, GEAR, circle(8, 8, 2)],
  motor: [`~${MOTOR}`, MOTOR, "M4.5 4.5v7", "M9.5 8h5", "M3 11.5v2h5v-2", "M3.5 4.5v-2h3v2"],
  load: ["M7.5 .5v6", "*M4.5 6h6l-3 4.500z", "M1.5 11.500h12", "~M1.5 11.500h12v3h-12z"],
  moment: [`*${circle(3.5, 11.5, 2)}`, "M3.5 11.500h11", "M12.5 11.500a9 9 0 0 0-7-8.8", "*M2.5 2l4-1.5-.7 4.300z"],
  clock: [`~${circle(7.5, 7.5, 6)}`, circle(7.5, 7.5, 6), "M7.5 4v3.500l2.5 2"],
  temperature: ["M4.5 9V3.500a2 2 0 0 1 4 0V9a3.3 3.3 0 1 1-4 0z", "M6.5 6v5", `*${circle(6.5, 11.5, 1.5)}`, "M11 3.500h2.500M11 6.500h2.5"],
  material: ["M4.5 3.500h8c1.1 0 2 2 2 4.500s-.9 4.5-2 4.500h-8", "~M2.5 8a2 4.5 0 1 0 4 0a2 4.5 0 1 0-4 0z", "M2.5 8a2 4.5 0 1 0 4 0a2 4.5 0 1 0-4 0z"],
  ruler: ["~M1.5 4.500h13v7h-13z", "M1.5 4.500h13v7h-13z", "M4.5 4.500v3M7.5 4.500v2M10.5 4.500v3"],

  // views of the model
  solid: ["~M2.5 4.500L8 7.500v7l-5.5-3z", CUBE, "M2.5 4.500L8 7.500l5.5-3M8 7.500v7"],
  heat: ["M2.5 2.5h11v11h-11z", "~M5 2.5h8.5V11A8.5 8.5 0 0 1 5 2.5z", "M5 2.5A8.5 8.5 0 0 0 13.5 11", "*M9 2.5h4.5V7A4.5 4.5 0 0 1 9 2.5z"],
  wire: [CUBE, "M2.5 4.500L8 7.500l5.5-3M8 7.500v7", "M8 1.500v7l-5.5 3M8 8.500l5.5 3", "*M7 7h2v2H7z"],
  glass: [CUBE, "M2.5 4.500L8 7.500l5.5-3M8 7.500v7", ":M8 1.500v7l-5.5 3M8 8.500l5.5 3"],
  forces: ["M4 12V4.5M4 12h7.5M4 12l5.5-5.5", "*M4 1l2.5 4h-5zM15 12l-4 2.5v-5zM12.5 3.5l-1.3 4.6-3.3-3.3z", `*${circle(4, 12, 1.75)}`],
  joints: ["M3.5 12.500L7 3.500l5.5 7.500z", `*${circle(3.5, 12.5, 2)}${circle(7, 3.5, 2)}${circle(12.5, 11, 2)}`],
  paths: [":M2 12C2 6 6 3 12 4", `*${circle(2.5, 12.5, 1.75)}`, `${circle(12, 4.5, 2.25)}`, ":M5 13.500c4 0 8-1.5 9-5"],
  explode: ["~M4.5 1.500h7v2.500h-7z", "M4.5 1.500h7v2.500h-7z", "M3.5 7.500h9", "~M2.5 11.500h11v3h-11z", "M2.5 11.500h11v3h-11z", ":M8 4v3.500M8 8v3.5"],
  drawing: ["~M1.5 2.500h13v11h-13z", "M1.5 2.500h13v11h-13z", "M3.5 4.500h4v3h-4zM3.5 9.500h4v2h-4z", "M8.5 13.500v-4h6"],
  balloon: [`~${circle(10.5, 5.5, 4)}`, circle(10.5, 5.5, 4), "M7.7 8.3L2.5 13.500", `*${circle(2.5, 13.5, 1.5)}`],
  section: ["M2.5 3.500h11v9h-11z", "~M7.5 3.500h6v9h-6z", "M9 12.500l4.5-5M7.5 9.500l5-6", "M7.5 .500v15"],
  grid: ["M4.5 3.500h7l3 9h-13z", "M3 8h10M8 3.500v9"],
  fit: ["M1.5 5v-3.500H5M11 1.500h3.500V5M14.5 11v3.500H11M5 14.500H1.500V11", "~M5.5 5.500h5v5h-5z", "M5.5 5.500h5v5h-5z"],
  home: ["M1.5 8L8 2l6.5 6", "~M3.5 7v6.500h9V7L8 3z", "M3.5 7v6.500h9V7", "M6.5 13.500v-4h3v4"],

  // what breaks
  wear: ["~M1.5 8.5H4a4 4 0 0 0 8 0h2.5v6h-13z", "M1.5 8.5H4a4 4 0 0 0 8 0h2.5", ":M5 8.5h6", circle(8, 5.5, 3.5), `*${circle(8, 5.5, 1)}`],
  overheat: ["~M1.5 11.500h13v3h-13z", "M1.5 11.500h13", "M4 9c-1.5-1.5 1.5-2.5 0-4s1-2.5 0-3.500M8 9c-1.5-1.5 1.5-2.5 0-4s1-2.5 0-3.500M12 9c-1.5-1.5 1.5-2.5 0-4s1-2.5 0-3.5"],
  crack: ["~M2.5 6l3 2-3 2zM5.5 8l2-3a3.6 3.6 0 0 1 0 6z", "M14.5 1.5h-12V6l3 2-3 2v4.5h12", "M7.5 5a3.6 3.6 0 0 1 0 6M11 4a7 7 0 0 1 0 8"],
  break: ["~M1.5 4.500h6l-2 3 2.5 1.5-2 2.500H1.500z", "M1.5 4.500h6l-2 3 2.5 1.5-2 2.500H1.5", "~M14.5 4.500h-4l-2 3 2.5 1.5-2 2.500h5.500z", "M14.5 4.500h-4l-2 3 2.5 1.5-2 2.500h5.5"],
  bend: ["~M1.5 6.500C5 6.5 5 10 8 10s3-3.5 6.5-3.500v4C11 10.5 11 14 8 14s-3-3.5-6.5-3.500z",
    "M1.5 6.500C5 6.5 5 10 8 10s3-3.5 6.5-3.500v4C11 10.5 11 14 8 14s-3-3.5-6.5-3.500z", "M8 .500v4", "*M5.5 4h5L8 8z"],
  buckle: ["~M3.5 .5h9v2h-9zM3.5 13.5h9v2h-9z", "M3.5 2.5h9M3.5 13.5h9", "~M5.5 2.5c4 3.5 4 7.5 0 11h3c4-3.5 4-7.5 0-11z", "M5.5 2.5c4 3.5 4 7.5 0 11h3c4-3.5 4-7.5 0-11z"],
  crush: ["M7.5 .500v2.500M7.5 15.500V13", "*M5 2.500h5L7.5 5zM5 13.500h5L7.5 11z",
    "~M3.5 6h8c2.5 1 2.5 3 0 4h-8c-2.5-1-2.5-3 0-4z", "M3.5 6h8c2.5 1 2.5 3 0 4h-8c-2.5-1-2.5-3 0-4z"],
  stall: [`~${circle(6.5, 8, 5)}`, circle(6.5, 8, 5), "M4.5 10V6l2 2.5 2-2.5v4", "M11.5 8h2.5M14 3.5v9"],
  pitting: ["~M1.5 7.500H3a1.75 1.75 0 0 0 3.5 0H8a2.25 2.25 0 0 0 4.5 0h2v7h-13z",
    "M1.5 7.500H3a1.75 1.75 0 0 0 3.5 0H8a2.25 2.25 0 0 0 4.5 0h2", `*${circle(4, 3.5, 1)}${circle(8.5, 2, 1)}${circle(11.5, 4.5, 1.25)}`],
  loosen: ["~M2.5 2.5h7v3h-7z", "M2.5 2.5h7v3h-7z", "M4.5 5.5v6M7.5 5.5v6M4.5 7.5l3 1M4.5 10l3 1", "M1.5 13.5h9", "M13 13V4", "M11 5.5l2-3 2 3"],
  slip: ["~M2.5 1.5h6v4h-6zM2.5 10.5h6v4h-6z", "M2.5 1.5h6v4h-6zM2.5 10.5h6v4h-6z", "M1.5 5.5h9v5h-9", "M9.5 8h5", "M12 5.5L14.5 8 12 10.5"],
  strip: ["~M1.5 1.500h4v13h-4z", "M5.5 1.500V3l3 1.5-3 1.500v1l3 1.5-3 1.500v5.5", "M1.5 1.500h4", "M1.5 14.500h4",
    "*M10 8l4.5 2-4.5 2z"],
  "phone-none": ["M4.5 1.500h7v13h-7z", "M7 12.500h2", "M2 3l12 10"],

  // the command bar and the menus
  import: ["M2.5 9.5v4h11v-4", "M8 1.5V7", "*M5 6.5h6l-3 4z"],
  export: ["M2.5 9.5v4h11v-4", "M8 11V5", "*M5 6h6L8 2z"],
  film: ["~M1.5 3.5h13v9h-13z", "M1.5 3.5h13v9h-13zM4.5 3.5v9M11.5 3.5v9", "*M6.5 6l3.5 2-3.5 2z"],
  print: ["M4.5 5.5v-4h7v4", "~M1.5 5.5h13v6h-13z", "M4.5 11.5h-3v-6h13v6h-3", "M4.5 9.5h7v5h-7z"],
  data: ["M5.5 2.5C2.5 2.5 5 7 2 8c3 1 .5 5.5 3.5 5.5", "M10.5 2.5c3 0 .5 4.5 3.5 5.5-3 1-.5 5.5-3.5 5.5"],
  text: ["M2.5 3.5h11M2.5 6.5h11M2.5 9.5h7", "M2.5 12.5h4", "~M11 13.5l3-3-1.5-1.5-3 3V13.5z", "M11 13.5l3-3-1.5-1.5-3 3V13.5z"],
  copy: ["~M5.5 5.5h8v9h-8z", "M5.5 5.5h8v9h-8z", "M3 11H1.5V1.5h9V3"],
  history: [circle(8, 8, 5.5), "M8 5v3l2 1.5", "*M1 5l3.5-.5L3 8z"],
  list: ["M6 3.5h8.5M6 8h8.5M6 12.5h8.5", `*${circle(2.5, 3.5, 1)}${circle(2.5, 8, 1)}${circle(2.5, 12.5, 1)}`],
  table: ["~M1.5 2.5h13v3h-13z", "M1.5 2.5h13v11h-13zM1.5 5.5h13M1.5 9.5h13M6.5 2.5v11"],
  keyboard: ["~M1.5 4.5h13v8h-13z", "M1.5 4.5h13v8h-13z", "M4 7h.01M6.5 7h.01M9 7h.01M11.5 7h.01M5 10h6"],
  "dock-bottom": ["M2.5 2.5h11v11h-11z", "~M2.5 9.5h11v4h-11z", "M2.5 9.5h11"],
  "dock-right": ["M2.5 2.5h11v11h-11z", "~M9.5 2.5h4v11h-4z", "M9.5 2.5v11"],
  "dock-top": ["M2.5 2.5h11v11h-11z", "~M2.5 2.5h11v3h-11z", "M2.5 5.5h11"],
  library: ["~M2.5 2.5h3v11h-3z", "M2.5 2.5h3v11h-3zM5.5 4.5h3v9h-3z", "M9.5 4.5l2.5-.7 2.5 9-2.5.7z"],
  mass: ["~M3.5 6.5h9l1.5 7H2z", "M3.5 6.5h9l1.5 7H2z", circle(8, 4, 2)],
  caliper: ["M1.5 3.5h13v3h-13z", "M1.5 6.5v7l3-3v-4M9.5 6.5v7l3-3v-4"],
  measure: ["M2.5 3v10M13.5 3v10", "M5 8h6", "*M3 8l3-2v4zM13 8l-3-2v4z"],
  clash: ["~M6.5 6.5h3v3h-3z", "M1.5 3.5h8v6h-8z", "M6.5 6.5h8v6h-8z"],
  compare: ["~M9.5 2.5h5v11h-5z", "M1.5 2.5h5v11h-5zM9.5 2.5h5v11h-5z", "M3 5.5h2M3 8h1M11 5.5h2M11 8h2"],
  output: [`~${circle(5.5, 10.5, 3)}`, circle(5.5, 10.5, 3), "M4.5 3.5a7 7 0 0 1 8 6.5", "*M10 9.5h5l-2.5 4z"],
  gravity: ["~M5.5 1.5h5v5h-5z", "M5.5 1.5h5v5h-5z", "M8 9v1.5", "*M5.5 10h5L8 13z", "M1.5 14.5h13"],
  noload: ["M1.5 13.5h13", "M8 2v5", "*M5.5 6.5h5L8 10z", "M3 2.5l10 8.5"],
  callout: ["~M1.5 2.5h9v5h-9z", "M1.5 2.5h9v5h-9z", "M6 7.5l5 5", `*${circle(12, 13, 1.5)}`],
  axis: [":M1.5 13.5l13-11", `~${circle(8, 8, 3)}`, circle(8, 8, 3)],
  changes: ["~M9.5 2.5h4v11h-4z", "M2.5 7.5h4v6h-4zM9.5 2.5h4v11h-4z", "M3 4.5h2.5", "*M5 2.5l3 2-3 2z"],
  life: ["M3.5 1.5h9M3.5 14.5h9", "M4.5 1.5v2.5c0 2 2.5 2.5 2.5 4s-2.5 2-2.5 4v2.5M11.5 1.5v2.5c0 2-2.5 2.5-2.5 4s2.5 2 2.5 4v2.5", "~M4.5 14.5v-1.5c1-1.5 6-1.5 7 0v1.5z"],
  plot: ["M2.5 1.5v12h12", "M4.5 10.5c2 0 2-5 4-5s2 3 5 3"],
  sweep: ["M2.5 1.5v12h12", `*${circle(5, 10.5, 1.2)}${circle(8.5, 6.5, 1.2)}${circle(12.5, 4.5, 1.2)}`, ":M5 10.5l3.5-4 4-2"],
  map: ["M2.5 2.5h11v11h-11z", "~M6.5 6.5h7v7h-7z", "M6.5 2.5v11M10 2.5v11M2.5 6.5h11M2.5 10h11"],
  optimise: ["M2.5 1.5v12h12", "M4.5 3.5c1 5 2.5 6 4 6s3-1.5 4.5-5", `*${circle(8.5, 9.5, 1.5)}`],
};

const LIGHT = `fill="currentColor" stroke="none" opacity=".35" fill-rule="evenodd"`;
const PAINT = { "~": LIGHT, "*": `fill="currentColor" stroke="none"`, ":": `stroke-dasharray="1.5 2.5" opacity=".6"` };
const testing = !!globalThis.process?.env?.NODE_TEST_CONTEXT;

const draw = (part) => {
  const paint = PAINT[part[0]];
  return paint ? `<path d="${part.slice(1)}" ${paint}/>` : `<path d="${part}"/>`;
};

export const names = Object.keys(ICONS);

// The line settings sit on a group, where a style sheet rule for the svg cannot replace them.
export const icon = (name, size = 16) => {
  if (!Object.hasOwn(ICONS, name)) {
    if (testing) throw new Error(`no icon called ${name}`);
    return "";
  }
  const sized = size === 16 ? "" : ` style="width:${size}px;height:${size}px"`;
  return `<svg class="icon" viewBox="0 0 16 16" width="${size}" height="${size}"${sized} aria-hidden="true">`
    + `<g fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">`
    + `${ICONS[name].map(draw).join("")}</g></svg>`;
};

// By the last part of a failure's id, without the gear's side.
const FAILURES = {
  bush_wear: "wear", pin_wear: "wear", slider_wear: "wear", thread_wear: "wear", tooth_wear: "wear",
  overheating: "overheat", tooth_overheating: "overheat", pv: "overheat",
  fatigue: "crack", eye_fatigue: "crack", pin_fatigue: "crack", screw_fatigue: "crack", tooth_fatigue: "crack",
  pin_shear: "break", eye: "break", hub_split: "break", shaft_yield: "bend", tooth_bending: "break",
  yield: "bend", pin_bending: "bend", screw_overload: "bend", screw_core: "bend",
  buckling: "buckle", screw_buckling: "buckle",
  bush_pressure: "crush", slider_pressure: "crush", thread_pressure: "crush", pressure: "crush",
  surface_yield: "crush", tooth_surface: "crush", bearing_static: "crush",
  bearing_life: "pitting",
  stall: "stall", jam: "stall", speed: "stall", travel: "stall", start: "stall", heat: "overheat",
  gearbox: "break", drives_back: "loosen", press_slip: "slip", thread_strip: "strip",
  mesh: "slip", fit: "stall", range: "stall", output: "stall", clash: "crush",
  slip: "slip", freewheels: "slip", overload: "crush",
  wheel_tooth_bending: "break", wheel_tooth_wear: "wear", mesh_overheating: "overheat", holds: "loosen",
};

export function failureIcon(mode) {
  const last = String(mode).split(".").pop().replace(/^[ab]_(?=tooth_)/, "");
  return Object.hasOwn(FAILURES, last) ? FAILURES[last] : "warning";
}

export const MARK = `<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="14.5" fill="none"
  stroke="currentColor" stroke-width="1.6"/><g fill="none" stroke="currentColor" stroke-width="1.5"><path
  d="M9 28.6a8.4 8.4 0 0 1 14 0"/><path d="M5.3 25.6a13 13 0 0 1 21.4 0"/><path
  d="M2.7 21.7a17.5 17.5 0 0 1 26.6 0"/><path d="M1.5 16a22.5 22.5 0 0 1 29 0"/></g><circle
  cx="16" cy="29.7" r="2.5" fill="#e0382e"/></svg>`;
