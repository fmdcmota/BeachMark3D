// Line icons on a 20 px grid.

const PATHS = {
  play: "M6.5 4.2v11.6L15.5 10z",
  pause: "M7.5 5v10M12.5 5v10",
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
