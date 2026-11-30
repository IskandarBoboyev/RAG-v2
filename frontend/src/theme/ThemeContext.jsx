import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { applyTheme, bootTheme } from "./theme.js";
import { startDcTheme } from "./dcTheme.js";

const ThemeContext = createContext(null);

export function ThemeProvider({ children }) {
  const [theme, setThemeState] = useState(() => bootTheme());

  useEffect(() => {
    const stop = startDcTheme();
    const sync = (next) => setThemeState(next === "light" ? "light" : "dark");
    const onTheme = (event) => sync(event.detail?.theme);
    const mo = new MutationObserver(() => sync(document.documentElement.dataset.theme));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    window.addEventListener("lingvo-theme", onTheme);
    return () => {
      window.removeEventListener("lingvo-theme", onTheme);
      mo.disconnect();
      stop();
    };
  }, []);

  const api = useMemo(() => ({
    theme,
    setTheme: (next) => setThemeState(applyTheme(next)),
    toggle: () => setThemeState(applyTheme(theme === "dark" ? "light" : "dark")),
  }), [theme]);

  return <ThemeContext.Provider value={api}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const value = useContext(ThemeContext);
  if (!value) throw new Error("ThemeProvider kerak");
  return value;
}
