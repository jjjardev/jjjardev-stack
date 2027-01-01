/* jjjardev-stack local viewer theme cycling; bundled, no external assets. */
(function () {
  "use strict";

  var STORAGE_KEY = "jds-theme";
  var THEMES = ["system", "light", "dark"];
  var LABELS = { system: "System", light: "Light", dark: "Dark" };

  function readTheme() {
    try {
      var stored = window.localStorage.getItem(STORAGE_KEY);
      if (THEMES.indexOf(stored) !== -1) {
        return stored;
      }
    } catch (err) {
      /* Storage can be unavailable in hardened browser modes; use system. */
    }
    return "system";
  }

  function writeTheme(theme) {
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch (err) {
      /* Persistence is best-effort when storage is blocked. */
    }
  }

  function applyTheme(theme) {
    var root = document.documentElement;
    root.dataset.theme = theme;
    if (theme === "system") {
      root.style.removeProperty("color-scheme");
    } else {
      root.style.colorScheme = theme;
    }
  }

  function syncToggle(button, theme) {
    if (!button) {
      return;
    }
    var label = LABELS[theme] || LABELS.system;
    var index = THEMES.indexOf(theme);
    if (index === -1) {
      index = 0;
    }
    var nextLabel = LABELS[THEMES[(index + 1) % THEMES.length]] || LABELS.system;
    button.dataset.theme = theme;
    button.setAttribute("aria-label", "Theme: " + label + " — switch to " + nextLabel);
    button.title = "Theme: " + label + " — switch to " + nextLabel;
    var slot = button.querySelector("[data-theme-label]");
    if (slot) {
      slot.textContent = label;
    } else if (button.children.length === 0) {
      button.textContent = label;
    }
  }

  var currentTheme = readTheme();
  applyTheme(currentTheme);

  function init() {
    var button = document.getElementById("theme-toggle");
    if (!button) {
      return;
    }
    syncToggle(button, currentTheme);
    button.addEventListener("click", function () {
      var index = THEMES.indexOf(currentTheme);
      currentTheme = THEMES[(index + 1) % THEMES.length];
      applyTheme(currentTheme);
      writeTheme(currentTheme);
      syncToggle(button, currentTheme);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
