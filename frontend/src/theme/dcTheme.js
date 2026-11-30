const LIGHT_BG = /#(?:fff|ffffff|f8fafc|f1f5f9|eef2f6|f4f6fa|e2e8f0|fbfaf6)\b|rgba?\(\s*255\s*,\s*255\s*,\s*255(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*248\s*,\s*250\s*,\s*252(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*241\s*,\s*245\s*,\s*249(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*238\s*,\s*242\s*,\s*246(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*244\s*,\s*246\s*,\s*250(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*226\s*,\s*232\s*,\s*240(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*251\s*,\s*250\s*,\s*246(?:\s*,\s*[\d.]+)?\s*\)/i;
const PAPER_SHEET = /#(?:fbfaf6)\b|rgba?\(\s*251\s*,\s*250\s*,\s*246(?:\s*,\s*[\d.]+)?\s*\)/i;
const DARK_INK = /#(?:000|000000|0f172a|111827|1e293b|334155|1e3a5f|1e3a8a)\b|rgba?\(\s*0\s*,\s*0\s*,\s*0(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*15\s*,\s*23\s*,\s*42(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*17\s*,\s*24\s*,\s*39(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*30\s*,\s*41\s*,\s*59(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*51\s*,\s*65\s*,\s*85(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*30\s*,\s*58\s*,\s*95(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*30\s*,\s*58\s*,\s*138(?:\s*,\s*[\d.]+)?\s*\)/i;
const MUTED_INK = /#(?:475467|475569|64748b)\b|rgba?\(\s*71\s*,\s*84\s*,\s*103(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*71\s*,\s*85\s*,\s*105(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*100\s*,\s*116\s*,\s*139(?:\s*,\s*[\d.]+)?\s*\)/i;

function paintStyle(style, theme) {
  if (theme !== "dark") return style;
  // OCR / scanned paper sheets stay light so dark body text remains readable.
  if (PAPER_SHEET.test(style)) return style;
  return style
    .replace(/background(?:-color)?\s*:\s*(#(?:fff|ffffff|f8fafc|f1f5f9|eef2f6|f4f6fa|e2e8f0)|rgba?\(\s*255\s*,\s*255\s*,\s*255(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*248\s*,\s*250\s*,\s*252(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*241\s*,\s*245\s*,\s*249(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*238\s*,\s*242\s*,\s*246(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*244\s*,\s*246\s*,\s*250(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*226\s*,\s*232\s*,\s*240(?:\s*,\s*[\d.]+)?\s*\))/gi, "background-color: var(--bg-surface)")
    .replace(/(^|[;{]\s*)color\s*:\s*(#(?:000|000000|0f172a|111827|1e293b|334155|1e3a5f|1e3a8a)|rgba?\(\s*0\s*,\s*0\s*,\s*0(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*15\s*,\s*23\s*,\s*42(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*17\s*,\s*24\s*,\s*39(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*30\s*,\s*41\s*,\s*59(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*51\s*,\s*65\s*,\s*85(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*30\s*,\s*58\s*,\s*95(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*30\s*,\s*58\s*,\s*138(?:\s*,\s*[\d.]+)?\s*\))/gi, "$1color: var(--text-primary)")
    .replace(/(^|[;{]\s*)color\s*:\s*(#(?:475467|475569|64748b)|rgba?\(\s*71\s*,\s*84\s*,\s*103(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*71\s*,\s*85\s*,\s*105(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*100\s*,\s*116\s*,\s*139(?:\s*,\s*[\d.]+)?\s*\))/gi, "$1color: var(--text-secondary)")
    .replace(/border(?:-top|-bottom|-left|-right)?\s*:\s*([^;]*?)(#(?:e2e8f0|cbd5e1)|rgba?\(\s*226\s*,\s*232\s*,\s*240(?:\s*,\s*[\d.]+)?\s*\)|rgba?\(\s*203\s*,\s*213\s*,\s*225(?:\s*,\s*[\d.]+)?\s*\))/gi, (all, lead, color) => all.replace(color, "var(--border-subtle)"))
    .replace(/box-shadow\s*:\s*0 8px 24px rgba\(15,\s*23,\s*42,\s*0\.0?[14]\)/gi, "box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35)");
}

function hideBrand(root) {
  root.querySelectorAll("span").forEach((el) => {
    const label = (el.textContent || "").trim();
    if (!/^maxsus ai$/i.test(label) && !/^махсус ai$/i.test(label)) return;
    const sub = el.nextElementSibling;
    if (!sub || sub.tagName !== "SPAN" || sub.dataset.brandHidden === "1") return;
    sub.dataset.brandHidden = "1";
    sub.style.setProperty("display", "none", "important");
  });
}

function paintTree(root, theme) {
  if (!root) return;
  hideBrand(root);
  root.querySelectorAll("[style]").forEach((el) => {
    if (el.closest("main.exec, .app-chrome, .exec-agent-dock, .exec-tools")) return;
    const current = el.getAttribute("style") || "";
    if (!el.dataset.themeSrc) el.dataset.themeSrc = current;
    if (el.dataset.themePainted && current !== el.dataset.themePainted && current !== el.dataset.themeSrc) {
      el.dataset.themeSrc = current;
    } else if (!el.dataset.themePainted && current !== el.dataset.themeSrc) {
      el.dataset.themeSrc = current;
    }
    const base = el.dataset.themeSrc;
    // Keep OCR/scanned paper sheets (and their children) porcelain + dark ink.
    if (theme === "dark" && (PAPER_SHEET.test(base) || el.closest('[style*="FBFAF6"], [style*="fbfaf6"], [style*="251, 250, 246"]'))) {
      if (current !== base) el.setAttribute("style", base);
      el.dataset.themePainted = base;
      el.dataset.themeDone = theme;
      return;
    }
    if (theme === "dark" && !LIGHT_BG.test(base) && !DARK_INK.test(base) && !MUTED_INK.test(base)) {
      el.dataset.themeDone = theme;
      el.dataset.themePainted = current;
      return;
    }
    const next = theme === "dark" ? paintStyle(base, "dark") : base;
    if (next !== current) el.setAttribute("style", next);
    el.dataset.themePainted = next;
    el.dataset.themeDone = theme;
  });
}

export function startDcTheme() {
  let frame = 0;
  const run = () => {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      // Clear stale paint marks when theme flips so rgb-normalized sources re-evaluate.
      paintTree(document.body, document.documentElement.dataset.theme === "light" ? "light" : "dark");
    });
  };
  run();
  const observer = new MutationObserver(() => run());
  observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["style"] });
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  const onTheme = () => {
    document.body.querySelectorAll("[data-theme-done]").forEach((el) => {
      delete el.dataset.themeDone;
      delete el.dataset.themePainted;
    });
    run();
  };
  window.addEventListener("lingvo-theme", onTheme);
  return () => {
    observer.disconnect();
    window.removeEventListener("lingvo-theme", onTheme);
  };
}
