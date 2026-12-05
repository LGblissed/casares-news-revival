(function () {
  "use strict";

  const root = document.documentElement;
  const desktopMedia = "(width > 960px), (width > 760px) and (height > 480px), (width > 760px) and (orientation: portrait)";
  if (typeof window.matchMedia === "function" && window.matchMedia(desktopMedia).matches) {
    const desktopStyle = document.createElement("link");
    desktopStyle.id = "desktop-style";
    desktopStyle.rel = "stylesheet";
    desktopStyle.media = desktopMedia;
    desktopStyle.href = new URL("./desktop.css", document.currentScript.src).href;
    desktopStyle.setAttribute("blocking", "render");
    desktopStyle.addEventListener("error", () => {
      root.classList.remove("desktop-layout");
      desktopStyle.remove();
    }, { once: true });
    root.classList.add("desktop-layout");
    document.head.append(desktopStyle);
  }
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

  document.addEventListener("click", function (event) {
    const button = document.getElementById("theme");
    if (!button || !button.contains(event.target)) return;
    manual = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    apply();
    persist(manual);
  });

  apply();
  if (system && typeof system.addEventListener === "function") system.addEventListener("change", apply);
  else if (system && typeof system.addListener === "function") system.addListener(apply);
  if (document.readyState === "loading") {
    document.addEventListener("readystatechange", function parsed() {
      if (document.readyState === "loading") return;
      document.removeEventListener("readystatechange", parsed);
      apply();
    });
  }
}());
