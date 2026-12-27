// Runs before the first paint, so that the page never flashes in the wrong theme.
(() => {
  let theme;
  try {
    theme = localStorage.getItem("beachmark-theme");
  } catch {
    theme = null;
  }
  theme ??= matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
})();
