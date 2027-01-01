/* Light or dark. Follows the system until the user picks one. Loaded before first paint. */
(function () {
  "use strict";
  const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement;
  const storageKey = "clipcascade-theme";
  let savedTheme = null;

  try {
    const stored = window.localStorage.getItem(storageKey);
    if (stored === "dark" || stored === "light") savedTheme = stored;
  } catch (error) {
    // Theme switching should still work when browser storage is unavailable.
  }

  const isDark = () => (savedTheme ? savedTheme === "dark" : systemTheme.matches);

  function applyTheme() {
    const dark = isDark();
    root.dataset.theme = dark ? "dark" : "light";
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#0a1426" : "#dfeefc");
    for (const toggle of document.querySelectorAll("[data-theme-toggle]")) {
      toggle.setAttribute("aria-checked", String(dark));
      toggle.querySelector("use").setAttribute("href", `/assets/images/icons.svg#${dark ? "sun" : "moon"}`);
    }
  }

  // Little memory means a weak graphics chip too. Then nothing is see-through, as app.css says under "plain".
  if (navigator.deviceMemory <= 2) root.dataset.glass = "plain";
  applyTheme();
  systemTheme.addEventListener("change", applyTheme);
  document.addEventListener("DOMContentLoaded", () => {
    for (const toggle of document.querySelectorAll("[data-theme-toggle]")) {
      toggle.addEventListener("click", () => {
        savedTheme = isDark() ? "light" : "dark";
        applyTheme();
        try {
          window.localStorage.setItem(storageKey, savedTheme);
        } catch (error) {
          // Keep the manual choice for this page even if it cannot be saved.
        }
      });
    }
    applyTheme();
  });
})();
