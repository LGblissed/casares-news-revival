(function () {
  "use strict";

  const root = document.documentElement;
  const key = "casares-theme";
  const system = typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  let manual = readTheme("sessionStorage") || readTheme("localStorage");

  function readTheme(name) {
    try {
      const value = window[name].getItem(key);
      return value === "dark" || value === "light" ? value : null;
    } catch (error) {
      return null;
    }
  }

  function persist(theme) {
    try {
      window.localStorage.setItem(key, theme);
    } catch (error) {
      try { window.sessionStorage.setItem(key, theme); } catch (unavailable) { /* Keep manual in memory. */ }
      return;
    }
    try { window.sessionStorage.removeItem(key); } catch (error) { /* Local storage already holds the choice. */ }
  }

  function apply() {
    const theme = manual || (system && system.matches ? "dark" : "light");
    root.setAttribute("data-theme", theme);
    const button = document.getElementById("theme");
    const icon = document.getElementById("theme-icon");
    if (button) button.setAttribute("aria-pressed", String(theme === "dark"));
    if (icon) icon.textContent = theme === "dark" ? "☀" : "☾";
  }

  function bind() {
    const button = document.getElementById("theme");
    if (!button) return;
    button.addEventListener("click", function () {
      manual = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      apply();
      persist(manual);
    });
    apply();
  }

  apply();
  if (system && typeof system.addEventListener === "function") system.addEventListener("change", apply);
  else if (system && typeof system.addListener === "function") system.addListener(apply);
  if (document.readyState === "loading") {
    document.addEventListener("readystatechange", function parsed() {
      if (document.readyState === "loading") return;
      document.removeEventListener("readystatechange", parsed);
      bind();
    });
  } else bind();
}());
