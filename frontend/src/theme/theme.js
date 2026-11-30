const KEY = "maxsus_ai_theme";

export function readTheme() {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch (err) { /* maxfiy rejimda standart tungi rejim */ }
  return "dark";
}

export function applyTheme(theme) {
  const next = theme === "light" ? "light" : "dark";
  const root = document.documentElement;
  root.dataset.theme = next;
  try { localStorage.setItem(KEY, next); } catch (err) { /* saqlanmasa ham joriy seansda turadi */ }
  window.dispatchEvent(new CustomEvent("lingvo-theme", { detail: { theme: next } }));
  return next;
}

export function bootTheme() {
  const theme = readTheme();
  document.documentElement.dataset.theme = theme;
  return theme;
}
