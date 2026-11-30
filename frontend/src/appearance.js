const KEY_FAMILY = "lingvo.fontFamily";
const KEY_SIZE = "lingvo.fontSize";
const KEY_SCRIPT = "lingvo.script";
const KEY_LANG = "lingvo.lang";

export const FONT_FAMILIES = {
  inter: '"Inter", "Segoe UI", system-ui, sans-serif',
  grotesk: '"Space Grotesk", "Segoe UI", system-ui, sans-serif',
  serif: '"Source Serif 4", Georgia, "Liberation Serif", serif',
  mono: '"JetBrains Mono", "DejaVu Sans Mono", ui-monospace, monospace',
  system: 'system-ui, "Segoe UI", sans-serif',
};

const LETTERS = {
  a: "а", b: "б", d: "д", f: "ф", g: "г", h: "ҳ", i: "и", j: "ж",
  k: "к", l: "л", m: "м", n: "н", o: "о", p: "п", q: "қ", r: "р",
  s: "с", t: "т", u: "у", v: "в", x: "х", y: "й", z: "з",
};

const CYR_VOWEL = /[аеёиоуэюяўӣӯ]/i;
const APOSTROPHE = /['\u2018\u2019\u201B\u02BB\u02BC`\u00B4\u2032]/;
const PROTECT = /https?:\/\/[^\s]+|\/api\/[^\s]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|[\w.-]+\.(?:txt|pdf|docx?|png|jpe?g|wav|mp3|json|html?|zip|svg)\b|[A-Z][A-Z0-9]{1,7}\b|\b(?:Ctrl|Alt|Shift|Enter|Tab|Esc|px|rem|ms|English|Welcome|Word|Excel)\b|\b[\w./:-]*\d[\w./:-]*/g;
const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "CODE", "KBD", "PRE", "SAMP", "NOSCRIPT", "CANVAS", "SVG"]);
const ATTRS = ["placeholder", "aria-label", "title", "alt"];

const textOriginal = new WeakMap();
const textApplied = new WeakMap();
const attrOriginal = new WeakMap();
const attrApplied = new WeakMap();

let current = { fontFamily: "inter", fontSize: 15, script: "lat", lang: 0 };
let observer = null;
let applying = 0;
let queued = false;

function clampSize(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 15;
  return Math.min(20, Math.max(12, Math.round(n)));
}

function familyOf(id) {
  return FONT_FAMILIES[id] || FONT_FAMILIES.inter;
}

export function readAppearance() {
  let fontFamily = "inter";
  let fontSize = 15;
  let script = "lat";
  let lang = 0;
  let hasFamily = false;
  let hasFont = false;
  let hasLang = false;
  try {
    const family = localStorage.getItem(KEY_FAMILY);
    const size = localStorage.getItem(KEY_SIZE);
    const storedScript = localStorage.getItem(KEY_SCRIPT);
    const storedLang = localStorage.getItem(KEY_LANG);
    if (family && FONT_FAMILIES[family]) {
      fontFamily = family;
      hasFamily = true;
    }
    if (size != null && size !== "") {
      fontSize = clampSize(size);
      hasFont = true;
    }
    if (storedScript === "cyr" || storedScript === "lat") {
      script = storedScript;
    }
    if (storedLang != null && storedLang !== "") {
      lang = Number(storedLang) || 0;
      hasLang = true;
      script = lang === 1 ? "cyr" : "lat";
    }
  } catch (err) { /* saqlangan sozlama o‘qilmasa standart qoladi */ }
  return { fontFamily, fontSize, script, lang, hasFamily, hasFont, hasLang };
}

function writeAppearance(prefs) {
  try {
    localStorage.setItem(KEY_FAMILY, prefs.fontFamily);
    localStorage.setItem(KEY_SIZE, String(prefs.fontSize));
    localStorage.setItem(KEY_SCRIPT, prefs.script);
    localStorage.setItem(KEY_LANG, String(prefs.lang));
  } catch (err) { /* maxfiy rejimda ham ko‘rinish qo‘llanadi */ }
}

function paint(prefs) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const size = clampSize(prefs.fontSize);
  root.style.setProperty("--app-font-family", familyOf(prefs.fontFamily));
  root.style.setProperty("--app-font-size", size + "px");
  root.style.setProperty("--app-font-scale", String(size / 15));
  root.style.fontFamily = familyOf(prefs.fontFamily);
  root.style.fontSize = size + "px";
  root.dataset.font = prefs.fontFamily;
  root.dataset.fontSize = String(size);
  root.dataset.script = prefs.script;
}

function applyCase(src, cyr) {
  const letters = src.replace(/[^A-Za-z]/g, "");
  if (!letters) return cyr;
  if (letters === letters.toUpperCase()) return cyr.toUpperCase();
  if (letters[0] === letters[0].toUpperCase()) return cyr.charAt(0).toUpperCase() + cyr.slice(1);
  return cyr;
}

function digraph(text, i) {
  const a = text[i];
  const b = text[i + 1] || "";
  const c = text[i + 2] || "";
  const pair = (a + b).toLowerCase();
  const head = a.toLowerCase();
  if ((head === "o" || head === "g") && APOSTROPHE.test(b)) {
    return { len: 2, src: a + b, cyr: head === "o" ? "ў" : "ғ" };
  }
  if (pair === "sh") return { len: 2, src: a + b, cyr: "ш" };
  if (pair === "ch") return { len: 2, src: a + b, cyr: "ч" };
  if (pair === "yo" && !APOSTROPHE.test(c)) return { len: 2, src: a + b, cyr: "ё" };
  if (pair === "yu") return { len: 2, src: a + b, cyr: "ю" };
  if (pair === "ya") return { len: 2, src: a + b, cyr: "я" };
  if (pair === "ts") return { len: 2, src: a + b, cyr: "ц" };
  if (pair === "ye") return { len: 2, src: a + b, cyr: "е" };
  return null;
}

function mapE(prev) {
  if (!prev || /[\s\d.,;:!?()[\]{}"«»\-—/\\]/.test(prev) || CYR_VOWEL.test(prev)) return "э";
  return "е";
}

function convertPlain(text) {
  let out = "";
  for (let i = 0; i < text.length;) {
    const dig = digraph(text, i);
    if (dig) {
      out += applyCase(dig.src, dig.cyr);
      i += dig.len;
      continue;
    }
    const ch = text[i];
    const low = ch.toLowerCase();
    if (low === "e") {
      const cyr = mapE(out.slice(-1));
      out += ch === "E" ? cyr.toUpperCase() : cyr;
      i += 1;
      continue;
    }
    const mapped = LETTERS[low];
    if (mapped) {
      out += ch === low ? mapped : mapped.toUpperCase();
      i += 1;
      continue;
    }
    if (APOSTROPHE.test(ch) && /[а-яўқғҳ]/i.test(out.slice(-1)) && /[a-z]/i.test(text[i + 1] || "")) {
      out += "ъ";
      i += 1;
      continue;
    }
    out += ch;
    i += 1;
  }
  return out;
}

export function toCyrillic(value) {
  const text = String(value ?? "");
  if (!/[A-Za-z]/.test(text)) return text;
  const kept = [];
  const masked = text.replace(PROTECT, (match) => {
    const token = `\uE000${kept.length}\uE001`;
    kept.push(match);
    return token;
  });
  const converted = convertPlain(masked);
  return converted.replace(/\uE000(\d+)\uE001/g, (_, index) => kept[Number(index)] || "");
}

function blocked(el) {
  if (!el || el.nodeType !== 1) return false;
  if (SKIP_TAGS.has(el.tagName)) return true;
  if (el.hasAttribute?.("data-no-script")) return true;
  if (el.classList?.contains("doc")) return true;
  if (el.closest?.("[data-no-script], .doc, kbd, code, pre, samp, textarea, input, script, style, svg, canvas")) return true;
  if (el.closest?.("[contenteditable='true']") && el.getAttribute("contenteditable") !== "true") return true;
  return false;
}

function convertText(node) {
  const cur = node.nodeValue;
  if (cur == null || !cur.trim()) return;
  const prev = textApplied.get(node);
  if (current.script !== "cyr") {
    const src = textOriginal.get(node);
    if (src != null && prev === cur && cur !== src) {
      textApplied.set(node, src);
      node.nodeValue = src;
    }
    return;
  }
  if (prev === cur) return;
  textOriginal.set(node, cur);
  const next = toCyrillic(cur);
  textApplied.set(node, next);
  if (next !== cur) node.nodeValue = next;
}

function convertAttrs(el) {
  let originals = attrOriginal.get(el);
  let applied = attrApplied.get(el);
  if (!originals) {
    originals = {};
    attrOriginal.set(el, originals);
  }
  if (!applied) {
    applied = {};
    attrApplied.set(el, applied);
  }
  ATTRS.forEach((name) => {
    if (!el.hasAttribute(name)) return;
    const cur = el.getAttribute(name) || "";
    if (current.script !== "cyr") {
      const src = originals[name];
      if (src != null && applied[name] === cur && cur !== src) {
        applied[name] = src;
        el.setAttribute(name, src);
      }
      return;
    }
    if (applied[name] === cur) return;
    originals[name] = cur;
    const next = toCyrillic(cur);
    applied[name] = next;
    if (next !== cur) el.setAttribute(name, next);
  });
}

function visit(node) {
  if (!node) return;
  if (node.nodeType === 3) {
    if (!blocked(node.parentElement)) convertText(node);
    return;
  }
  if (node.nodeType !== 1) return;
  if (node.tagName === "INPUT" || node.tagName === "TEXTAREA") {
    convertAttrs(node);
    return;
  }
  if (SKIP_TAGS.has(node.tagName) || node.hasAttribute("data-no-script") || node.classList.contains("doc")) return;
  convertAttrs(node);
  if (node.getAttribute("contenteditable") === "true") return;
  if (blocked(node)) return;
  node.childNodes.forEach(visit);
}

function refresh(root) {
  if (!root) return;
  applying += 1;
  try { visit(root); }
  finally { applying -= 1; }
}

function schedule() {
  if (current.script !== "cyr" || queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    if (current.script === "cyr" && document.body) refresh(document.body);
  });
}

function startObserver() {
  if (observer || typeof document === "undefined" || !document.body) return;
  if (current.script === "cyr") refresh(document.body);
  observer = new MutationObserver(() => {
    if (applying || current.script !== "cyr") return;
    schedule();
  });
  observer.observe(document.body, {
    childList: true,
    characterData: true,
    subtree: true,
    attributes: true,
    attributeFilter: ATTRS,
  });
}

export function applyAppearance(prefs, persist = true) {
  const next = {
    fontFamily: FONT_FAMILIES[prefs.fontFamily] ? prefs.fontFamily : "inter",
    fontSize: clampSize(prefs.fontSize),
    script: prefs.script === "cyr" ? "cyr" : "lat",
    lang: Number.isFinite(Number(prefs.lang)) ? Number(prefs.lang) : (prefs.script === "cyr" ? 1 : 0),
  };
  if (next.lang === 1) next.script = "cyr";
  if (next.lang !== 1) next.script = "lat";
  const scriptChanged = next.script !== current.script;
  current = next;
  paint(current);
  if (persist) writeAppearance(current);
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("lingvo-appearance", { detail: { ...current } }));
  }
  if (scriptChanged && typeof document !== "undefined") refresh(document.body);
  return current;
}

export function applyFromSettings(state) {
  const lang = Number(state?.lang) || 0;
  return applyAppearance({
    fontFamily: state?.font_family || current.fontFamily,
    fontSize: state?.font ?? current.fontSize,
    script: lang === 1 ? "cyr" : "lat",
    lang,
  }, true);
}

export function bootAppearance() {
  if (typeof window !== "undefined") window.__lingvoAppearance = api;
  const saved = readAppearance();
  applyAppearance(saved, false);
  if (typeof document === "undefined") return;
  const arm = () => {
    startObserver();
    if (current.script === "cyr" && document.body) refresh(document.body);
  };
  if (document.body) arm();
  else document.addEventListener("DOMContentLoaded", arm, { once: true });
  requestAnimationFrame(arm);
  window.addEventListener("load", arm);
}

const api = {
  read: readAppearance,
  apply: applyAppearance,
  applyFromSettings,
  toCyrillic,
  boot: bootAppearance,
  refresh: () => { if (typeof document !== "undefined" && document.body) refresh(document.body); },
};
