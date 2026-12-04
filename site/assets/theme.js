try {
  const theme = localStorage.getItem("casares-theme");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
} catch {
  // System preference still works when storage is unavailable.
}
