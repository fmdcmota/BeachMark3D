// Runs before the first paint, so that the page never flashes in the wrong theme.
(() => {
  let theme;
  try {
    theme = localStorage.getItem("beachmark-theme");
  } catch {
    theme = null;
  }
  if (theme !== "light" && theme !== "dark") {
    theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  document.documentElement.dataset.theme = theme;
})();
