// Line icons on a 20 px grid.

const PATHS = {
  open: "M3 6.5V15a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 17 15V8a1.5 1.5 0 0 0-1.5-1.5H10L8.3 4.3A1 1 0 0 0 7.5 4h-3A1.5 1.5 0 0 0 3 5.5z",
  upload: "M10 13V3.5M6.5 7 10 3.5 13.5 7M3.5 12.5V15A1.5 1.5 0 0 0 5 16.5h10a1.5 1.5 0 0 0 1.5-1.5v-2.5",
  play: "M6.5 4.2v11.6L15.5 10z",
  sun: "M10 13.2a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4ZM10 2.5v1.5M10 16v1.5M2.5 10H4M16 10h1.5M4.7 4.7l1 1M14.3 14.3l1 1M15.3 4.7l-1 1M5.7 14.3l-1 1",
  moon: "M16 11.8A6.5 6.5 0 1 1 8.2 4a5.2 5.2 0 0 0 7.8 7.8Z",
  solid: "M10 2.8 16.5 6.3v7.4L10 17.2l-6.5-3.5V6.3zM3.5 6.3 10 9.8l6.5-3.5M10 9.8v7.4",
  risk: "M10 17c3 0 5-2 5-4.7 0-3.3-3.2-4.6-3.2-8.3C8.5 5 7.5 7.5 7.7 9.2 6.7 8.9 6.3 8 6.2 7.2 5.4 8.5 5 10 5 12.3 5 15 7 17 10 17Z",
  xray: "M2.5 10S5.2 5 10 5s7.5 5 7.5 5-2.7 5-7.5 5-7.5-5-7.5-5ZM10 12.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4Z",
  force: "M4 16 15 5M9 4.5h6.5V11",
  joint: "M10 14.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9ZM10 2.5v3M10 14.5v3",
  path: "M3.5 14C5 6 8 4.5 10 7s2 7 4 6.5S16.5 9 16.5 6",
  explode: "M8 8 3.5 3.5M3.5 6.5v-3h3M12 8l4.5-4.5M13.5 3.5h3v3M8 12l-4.5 4.5M3.5 13.5v3h3M12 12l4.5 4.5M13.5 16.5h3v-3",
  section: "M3.5 5.5h7v9h-7zM13.5 3v14M13.5 5.5h3v9h-3",
  fit: "M3.5 7V3.5H7M13 3.5h3.5V7M16.5 13v3.5H13M7 16.5H3.5V13M7.5 7.5h5v5h-5z",
  top: "M4 7.5 10 4.5l6 3-6 3zM4 7.5v5l6 3 6-3v-5",
  front: "M4.5 4.5h11v11h-11z",
  right: "M10 4.5v11M4.5 4.5h11v11h-11z",
  left_panel: "M3.5 4.5h13v11h-13zM8 4.5v11",
  right_panel: "M3.5 4.5h13v11h-13zM12 4.5v11",
  camera: "M3.5 7A1.5 1.5 0 0 1 5 5.5h1.7L8 4h4l1.3 1.5H15A1.5 1.5 0 0 1 16.5 7v7a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 14zM10 13a2.7 2.7 0 1 0 0-5.4 2.7 2.7 0 0 0 0 5.4Z",
  file: "M5.5 3h6L15 6.5V17H5.5zM11.5 3v3.5H15",
  close: "M5.5 5.5l9 9M14.5 5.5l-9 9",
};

export function icon(name) {
  return `<svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="${PATHS[name]}"/></svg>`;
}

export const MARK = `<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="14.5" fill="none"
  stroke="currentColor" stroke-width="1.6"/><g fill="none" stroke="currentColor" stroke-width="1.5"><path
  d="M9 28.6a8.4 8.4 0 0 1 14 0"/><path d="M5.3 25.6a13 13 0 0 1 21.4 0"/><path
  d="M2.7 21.7a17.5 17.5 0 0 1 26.6 0"/><path d="M1.5 16a22.5 22.5 0 0 1 29 0"/></g><circle
  cx="16" cy="29.7" r="2.5" fill="#e0382e"/></svg>`;
