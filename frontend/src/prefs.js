const FONT_KEY = "lingvo.fontFamily";
const SIZE_KEY = "lingvo.fontSize";
const SCRIPT_KEY = "lingvo.script";

const STACKS = {
  Inter: 'Inter, "Segoe UI", system-ui, sans-serif',
  "Space Grotesk": '"Space Grotesk", "Segoe UI", system-ui, sans-serif',
  "Source Serif 4": '"Source Serif 4", Georgia, "Liberation Serif", serif',
  "JetBrains Mono": '"JetBrains Mono", "DejaVu Sans Mono", ui-monospace, monospace',
  "system-ui": 'system-ui, "Segoe UI", sans-serif',
};

const LETTERS = {
  a: "а", b: "б", d: "д", f: "ф", g: "г", h: "ҳ", i: "и", j: "ж",
  k: "к", l: "л", m: "м", n: "н", o: "о", p: "п", q: "қ", r: "р", s: "с",
  t: "т", u: "у", v: "в", x: "х", y: "й", z: "з",
};
const CYR_VOWEL = /[аеёиоуэюяўӣӯ]/i;
const APOSTROPHE = /['\u2018\u2019\u201B\u02BB\u02BC`\u00B4\u2032]/;
const PROTECT = /https?:\/\/[^\s]+|\/api\/[^\s]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|[\w.-]+\.(?:txt|pdf|docx?|png|jpe?g|wav|mp3|json|html?|zip|svg)\b|[A-Z][A-Z0-9]{1,7}\b|\b(?:Ctrl|Alt|Shift|Enter|Tab|Esc|px|rem|ms)\b|\b[\w./:-]*\d[\w./:-]*/g;
const ATTRS = ["placeholder", "aria-label", "title", "alt"];

const sources = new WeakMap();
const applied = new WeakMap();
let observer = null;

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
  if ((head === "o" || head === "g") && APOSTROPHE.test(b)) return { len: 2, src: a + b, cyr: head === "o" ? "ў" : "ғ" };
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
    out += ch;
    i += 1;
  }
  return out;
}

export function latinToCyrillic(text) {
  const value = String(text ?? "");
  if (!/[A-Za-z]/.test(value)) return value;
  const kept = [];
  const masked = value.replace(PROTECT, (match) => {
    const token = `\uE000${kept.length}\uE001`;
    kept.push(match);
    return token;
  });
  return convertPlain(masked).replace(/\uE000(\d+)\uE001/g, (_, index) => kept[Number(index)] || "");
}

function skipElement(el) {
  if (!el || el.nodeType !== 1) return false;
  const tag = el.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SCRIPT" || tag === "STYLE" || tag === "CODE" || tag === "KBD" || tag === "PRE" || tag === "SAMP" || tag === "NOSCRIPT" || tag === "SVG" || tag === "CANVAS") return true;
  if (el.hasAttribute?.("data-no-script") || el.classList?.contains("doc")) return true;
  if (el.isContentEditable) return true;
  if (el.closest && el.closest("input, textarea, script, style, code, kbd, pre, samp, noscript, svg, canvas, [data-no-script], .doc, [contenteditable='true']")) return true;
  return false;
}

const attrSources = new WeakMap();
const attrApplied = new WeakMap();

function paint(node, script) {
  if (!node || node.nodeType !== 3 || skipElement(node.parentElement)) return;
  const current = node.nodeValue;
  if (current == null || !String(current).trim()) return;
  const prev = applied.get(node);
  if (script !== "cyrillic") {
    const original = sources.get(node);
    if (original != null && prev === current && current !== original) {
      applied.set(node, original);
      node.nodeValue = original;
    }
    return;
  }
  if (prev === current) return;
  sources.set(node, current);
  const next = latinToCyrillic(current);
  applied.set(node, next);
  if (next !== current) node.nodeValue = next;
}

function paintAttrs(el, script) {
  if (!el || el.nodeType !== 1 || skipElement(el)) return;
  let originals = attrSources.get(el);
  let painted = attrApplied.get(el);
  if (!originals) attrSources.set(el, originals = {});
  if (!painted) attrApplied.set(el, painted = {});
  ATTRS.forEach((name) => {
    if (!el.hasAttribute(name)) return;
    const current = el.getAttribute(name) || "";
    if (script !== "cyrillic") {
      const original = originals[name];
      if (original != null && painted[name] === current && current !== original) {
        painted[name] = original;
        el.setAttribute(name, original);
      }
      return;
    }
    if (painted[name] === current) return;
    originals[name] = current;
    const next = latinToCyrillic(current);
    painted[name] = next;
    if (next !== current) el.setAttribute(name, next);
  });
}

function walk(root, script) {
  if (!root) return;
  if (root.nodeType === 3) {
    paint(root, script);
    return;
  }
  if (root.nodeType === 1 && skipElement(root)) return;
  if (root.nodeType === 1) paintAttrs(root, script);
  const nodes = root.childNodes ? [...root.childNodes] : [];
  for (const child of nodes) walk(child, script);
}

export function readPrefs() {
  let fontFamily = "Inter";
  let fontSize = 15;
  let script = "latin";
  let hasFamily = false;
  let hasFont = false;
  let hasScript = false;
  try {
    const family = localStorage.getItem(FONT_KEY);
    const size = localStorage.getItem(SIZE_KEY);
    const stored = localStorage.getItem(SCRIPT_KEY);
    if (family && STACKS[family]) {
      fontFamily = family;
      hasFamily = true;
    }
    if (size != null && size !== "") {
      fontSize = Number(size) || fontSize;
      hasFont = true;
    }
    if (stored === "cyrillic" || stored === "latin") {
      script = stored;
      hasScript = true;
    }
  } catch (err) { /* saqlash yopiq */ }
  fontSize = Math.min(20, Math.max(12, fontSize));
  return { fontFamily, fontSize, script, hasFamily, hasFont, hasScript };
}

export function applyPrefs(prefs, persist = true) {
  const next = prefs || readPrefs();
  const stack = STACKS[next.fontFamily] || STACKS.Inter;
  const root = document.documentElement;
  root.style.setProperty("--app-font-family", stack);
  root.style.setProperty("--app-font-size", next.fontSize + "px");
  root.style.setProperty("--app-font-scale", String(next.fontSize / 15));
  root.style.fontFamily = stack;
  root.style.fontSize = next.fontSize + "px";
  root.setAttribute("data-font", next.fontFamily);
  root.setAttribute("data-font-size", String(next.fontSize));
  root.setAttribute("data-script", next.script);
  if (document.body) document.body.style.fontSize = next.fontSize + "px";
  if (persist) {
    try {
      localStorage.setItem(FONT_KEY, next.fontFamily);
      localStorage.setItem(SIZE_KEY, String(next.fontSize));
      localStorage.setItem(SCRIPT_KEY, next.script);
    } catch (err) { /* saqlash yopiq */ }
  }
  walk(document.body, next.script);
  window.dispatchEvent(new CustomEvent("lingvo-prefs", { detail: next }));
}

export function applyFromSettings(state) {
  const saved = readPrefs();
  const lang = Number(state?.lang);
  const script = lang === 1 ? "cyrillic" : "latin";
  const fontSize = Number(state?.font) || saved.fontSize;
  const fontFamily = state?.font_family || saved.fontFamily;
  applyPrefs({ fontFamily, fontSize, script });
}

function watch() {
  if (observer || !document.body) return;
  observer = new MutationObserver((records) => {
    const script = document.documentElement.getAttribute("data-script") || "latin";
    for (const record of records) {
      if (record.type === "characterData") paint(record.target, script);
      record.addedNodes.forEach((node) => walk(node, script));
    }
  });
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    characterData: true,
    attributes: true,
    attributeFilter: ATTRS,
  });
}

export function bootPrefs() {
  const run = () => {
    applyPrefs(readPrefs(), false);
    watch();
  };
  if (document.body) run();
  else document.addEventListener("DOMContentLoaded", run);
}
