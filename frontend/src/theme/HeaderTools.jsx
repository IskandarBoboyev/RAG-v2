import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { applyAppearance, readAppearance } from "../appearance.js";
import { useTheme } from "./ThemeContext.jsx";

function SunIcon() {
  return (
    <svg className="theme-sun" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5 5l1.6 1.6M17.4 17.4 19 19M19 5l-1.6 1.6M6.6 17.4 5 19" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg className="theme-moon" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M16.5 3.2a8.2 8.2 0 1 0 4.3 14.2A8.6 8.6 0 0 1 16.5 3.2z" />
    </svg>
  );
}

export function HeaderTools({ onNew }) {
  const navigate = useNavigate();
  const { theme, toggle } = useTheme();
  const [script, setScript] = useState(() => (document.documentElement.dataset.script === "cyr" ? "cyr" : "lat"));

  useEffect(() => {
    const sync = () => setScript(document.documentElement.dataset.script === "cyr" ? "cyr" : "lat");
    window.addEventListener("lingvo-appearance", sync);
    return () => window.removeEventListener("lingvo-appearance", sync);
  }, []);

  function flipScript() {
    const next = script === "cyr" ? "lat" : "cyr";
    const current = readAppearance();
    applyAppearance({ ...current, script: next, lang: next === "cyr" ? 1 : 0 });
  }

  function fresh() {
    if (onNew) {
      onNew();
      return;
    }
    navigate("/");
    window.setTimeout(() => window.dispatchEvent(new CustomEvent("lingvo-ui", { detail: { action: "reset" } })), 80);
  }

  return (
    <div className="exec-tools">
      <button
        type="button"
        className="theme-toggle"
        onClick={toggle}
        title={theme === "dark" ? "Kunduzgi rejim" : "Tungi rejim"}
        aria-label={theme === "dark" ? "Kunduzgi rejim" : "Tungi rejim"}
      >
        <SunIcon />
        <MoonIcon />
      </button>
      <button type="button" className="script-toggle" data-no-script onClick={flipScript} aria-label="Alifbo">
        <span data-no-script className={script === "lat" ? "is-on" : ""}>O‘z</span>
        <i />
        <span data-no-script className={script === "cyr" ? "is-on" : ""}>Ўз</span>
      </button>
      <button type="button" className="exec-pill exec-gold" onClick={fresh}>+ Yangi tahlil</button>
    </div>
  );
}
