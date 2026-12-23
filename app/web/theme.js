"use strict";
// Loaded before the page is drawn, so a dark screen never flashes white first.
const darkSystem = matchMedia("(prefers-color-scheme: dark)");
function applyTheme(choice) {
  const root = document.documentElement;
  if (choice) root.dataset.choice = choice;
  root.dataset.theme = ["light", "dark"].includes(root.dataset.choice) ? root.dataset.choice : darkSystem.matches ? "dark" : "light";
}
darkSystem.addEventListener("change", () => applyTheme());
applyTheme();
