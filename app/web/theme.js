"use strict";
// Loaded before the page is drawn, so a dark screen never flashes white first and text never changes size.
const root = document.documentElement, darkSystem = matchMedia("(prefers-color-scheme: dark)");
const SIZES = { small: 0.875, default: 1, large: 1.125, xlarge: 1.25 };
// How much the page is enlarged. Positions measured on the screen are divided by this to get CSS pixels.
const scale = () => SIZES[root.dataset.size] || 1;
function applyLook(changes = {}) {
  Object.assign(root.dataset, changes);
  root.dataset.theme = ["light", "dark"].includes(root.dataset.choice) ? root.dataset.choice : darkSystem.matches ? "dark" : "light";
  root.style.setProperty("--scale", scale());
  root.classList.toggle("narrow", innerWidth / scale() <= 760);
}
darkSystem.addEventListener("change", () => applyLook());
addEventListener("resize", () => applyLook());
applyLook();
