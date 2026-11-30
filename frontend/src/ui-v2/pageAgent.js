const CHAT_KEY = "lingvo.agentChat";
const READ_KEY = "lingvo.agentRead";
const TOAST_KEY = "lingvo.agentToast";

export const PAGES = [
  { route: "/", label: "Rahbar paneli", keys: ["rahbar panel", "rahbar paneli", "boshqaruv paneli"] },
  { route: "/analyst", label: "Hujjatlar", keys: ["hujjatlar", "hujjat", "tahlilchi oynasi", "tahlilchi"] },
  { route: "/v1-home", label: "Bosh sahifa", keys: ["bosh sahifa", "eski bosh"] },
  { route: "/monitoring", label: "Monitoring", keys: ["tahliliy monitoring", "monitoring", "monitor"] },
  { route: "/reports", label: "Hisobotlar", keys: ["hisobotlar", "hisobot"] },
  { route: "/settings", label: "Sozlamalar", keys: ["sozlamalar", "sozlama"] },
  { route: "/studio", label: "AI Studio", keys: ["ai studiya", "ai studio", "studiya", "studio"] },
  { route: "/denoise", label: "Shovqin tozalash", keys: ["shovqin tozalash", "shovqin", "denoise"] },
  { route: "/glossary", label: "Glossariy", keys: ["glossariy", "glossary"] },
  { route: "/admin", label: "Administrator", keys: ["administrator", "admin", "boshqaruv"] },
  { route: "/pipeline", label: "Jarayon", keys: ["jarayon", "pipeline"] },
  { route: "/tarjimon", label: "Tarjimon", keys: ["tarjimon"] },
  { route: "/ocr", label: "Rasmdan matn", keys: ["rasmdan matn", "ocr"] },
  { route: "/chat", label: "Bilim chati", keys: ["bilim chati", "bilim chat"] },
  { route: "/documents", label: "Hujjatlar ro‘yxati", keys: ["hujjatlar royxati", "kelgan material"] },
];

const FOLD = [
  ["ш", "sh"], ["ч", "ch"], ["ё", "yo"], ["ю", "yu"], ["я", "ya"],
  ["ў", "o"], ["ӯ", "u"], ["ғ", "g"], ["қ", "q"], ["ҳ", "h"], ["ҷ", "j"], ["ӣ", "i"], ["ж", "j"], ["ц", "ts"], ["э", "e"],
  ["а", "a"], ["б", "b"], ["в", "v"], ["г", "g"], ["д", "d"], ["е", "e"], ["з", "z"],
  ["и", "i"], ["й", "y"], ["к", "k"], ["л", "l"], ["м", "m"], ["н", "n"], ["о", "o"],
  ["п", "p"], ["р", "r"], ["с", "s"], ["т", "t"], ["у", "u"], ["ф", "f"], ["х", "x"],
];

const KNOWN = new Set(PAGES.map((page) => page.route));

export function foldText(value) {
  let text = String(value || "").toLowerCase();
  FOLD.forEach(([from, to]) => { text = text.split(from).join(to); });
  return text
    .replace(/[ʻʼ’'`‘]/g, "")
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function wantsOpen(text) {
  return /\b(och|oching|ochib|ochilsin|ochadi|qayt|qayting|qaytish|otkaz|ot|otish|kir|yop|tanla|filtrla|yaqinlashtir|uzoqlashtir|saqla|tayyorla|oqi|almashtir)\b/.test(text);
}

function asksKnowledge(text) {
  return /\b(bormi|haqida|qanday|qachon|nechta|xulosa|top)\b/.test(text) || /tahlil qil|nima deyilgan|nima bor/.test(text);
}

const BARE = {
  orqaga: { action: "back", route: "", label: "Orqaga" },
  xarita: { action: "scene", route: "/", label: "Xarita", scene: "map" },
  tarmoq: { action: "scene", route: "/", label: "Tarmoq", scene: "graph" },
  globus: { action: "scene", route: "/", label: "Globus", scene: "globe" },
  rahbar: { action: "open", route: "/", label: "Rahbar paneli" },
  hujjatlar: { action: "open", route: "/analyst", label: "Hujjatlar" },
  tahlilchi: { action: "open", route: "/analyst", label: "Hujjatlar" },
  studiya: { action: "open", route: "/studio", label: "AI Studio" },
  monitoring: { action: "open", route: "/monitoring", label: "Monitoring" },
  hisobotlar: { action: "open", route: "/reports", label: "Hisobotlar" },
  sozlamalar: { action: "open", route: "/settings", label: "Sozlamalar" },
  tarjimon: { action: "open", route: "/tarjimon", label: "Tarjimon" },
};

function wantsShow(text) {
  return /\b(korsat|korsating)\b/.test(text);
}

function wantsRead(text) {
  return /shu sahifa/.test(text)
    || /sahifada nima bor/.test(text)
    || /sahifani oqi/.test(text)
    || /joriy sahifa/.test(text);
}

function matchPage(text) {
  let best = null;
  let bestLen = 0;
  PAGES.forEach((page) => {
    page.keys.forEach((key) => {
      if (text.includes(key) && key.length > bestLen) {
        best = page;
        bestLen = key.length;
      }
    });
  });
  return best;
}

export function interpretCommand(query, currentPath = "/") {
  const text = foldText(query);
  if (!text) return null;
  if (/kunduzgi rejim/.test(text) && !asksKnowledge(text)) return { action: "theme", theme: "light", label: "Kunduzgi rejim" };
  if (/tungi rejim/.test(text) && !asksKnowledge(text)) return { action: "theme", theme: "dark", label: "Tungi rejim" };
  if (asksKnowledge(text) && !wantsRead(text)) return null;
  const bare = BARE[text];
  if (bare) return { ...bare, current: bare.route === currentPath };
  if (text === "bosh sahifa") return { action: "open", route: "/v1-home", label: "Bosh sahifa", current: currentPath === "/v1-home" };
  if (/globus/.test(text) && /\bqayt/.test(text)) return { action: "scene", route: "/", label: "Globus", scene: "globe", current: false };
  if (/xarita/.test(text) && /\b(korsat|och|qayt)/.test(text)) return { action: "scene", route: "/", label: "Xarita", scene: "map", current: currentPath === "/" };
  const open = wantsOpen(text);
  const show = wantsShow(text);
  const read = wantsRead(text);
  if (show && !open && !read) {
    const shown = matchPage(text);
    if (!shown) return null;
    return { action: "open", route: shown.route, label: shown.label, current: shown.route === currentPath };
  }
  if (!open && !read) return null;
  if (/\b(qayt|qayting|qaytish|orqaga)\b/.test(text) && /\b(rahbar|panel|orqaga)\b/.test(text) && !matchPage(text.replace("rahbar panel", ""))) {
    return { action: "open", route: "/", label: "Rahbar paneli", current: currentPath === "/" };
  }
  const page = matchPage(text);
  if (!page && read) {
    const here = PAGES.find((item) => item.route === currentPath) || PAGES[0];
    return { action: "read", route: here.route, label: here.label, current: true };
  }
  if (!page) return null;
  return {
    action: read ? "read" : "open",
    route: page.route,
    label: page.label,
    current: page.route === currentPath,
  };
}

export function takeOpenTags(value) {
  const routes = [];
  const text = String(value || "").replace(/\[\[\s*open_page:\s*(\/[a-z0-9/_-]*)\s*\]\]/gi, (_, route) => {
    if (KNOWN.has(route)) routes.push(route);
    return "";
  }).replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  return { text, route: routes[0] || "" };
}

export function pageByRoute(route) {
  return PAGES.find((page) => page.route === route) || null;
}

export function formatReading(label, page) {
  if (!page || page.empty) {
    return label + " sahifasi ochildi, lekin hozircha o‘qiladigan ma’lumot yo‘q yoki hali yuklanmoqda.";
  }
  return label + " sahifasidagi ma’lumotlar:\n\n" + page.text;
}

const SKIP = "nav, script, style, noscript, svg, canvas, iframe, .exec-top, .exec-toolbar, .exec-ask, .exec-log, .exec-prompts, .exec-voicebar, .exec-actions, .app-side, .xs-nav, .agent-toast, [data-agent-toast]";

function hidden(el) {
  if (!el || el.nodeType !== 1) return true;
  if (el.closest(SKIP)) return true;
  if (el.getAttribute("aria-hidden") === "true" || el.hasAttribute("hidden")) return true;
  const style = window.getComputedStyle(el);
  return style.display === "none" || style.visibility === "hidden";
}

export function readPageContent(doc = document) {
  const live = doc.querySelector("[data-live-stats]");
  const net = doc.querySelector("[data-net-live]");
  const netText = net ? String(net.getAttribute("data-net-live") || "").replace(/\s+/g, " ").trim() : "";
  if (live) {
    const text = [String(live.textContent || "").replace(/\s+/g, " ").trim(), netText].filter(Boolean).join(". ");
    if (text) return { text, empty: false, loading: false };
  }
  const root = doc.querySelector("main") || doc.getElementById("root") || doc.body;
  if (!root) return { text: "", empty: true, loading: true };
  const seen = new Set();
  const lines = [];
  const push = (value) => {
    const text = String(value || "").replace(/\s+/g, " ").trim();
    if (text.length < 2 || seen.has(text)) return;
    seen.add(text);
    lines.push(text);
  };
  root.querySelectorAll("h1, h2, h3, h4, p, li, tr, figcaption, .exec-live, .exec-err, .exec-miss, .exec-kpis > div, .exec-orb-label, [role='alert']").forEach((el) => {
    if (hidden(el)) return;
    if (el.matches(".exec-kpis > div")) {
      const label = el.querySelector("span")?.textContent || "";
      const value = el.querySelector("b")?.textContent || "";
      push((label + ": " + value).replace(/\s+/g, " "));
      return;
    }
    if (el.matches("tr")) {
      const cells = [...el.querySelectorAll("th, td")].map((cell) => cell.innerText.trim()).filter(Boolean);
      push(cells.join(" | "));
      return;
    }
    push(el.innerText || el.textContent || "");
  });
  let text = lines.join("\n");
  if (text.length > 3800) text = text.slice(0, 3800).replace(/\n[^\n]*$/, "").trim() + "…";
  const loading = /yuklanmoqda|ochilmoqda/i.test(text) && text.length < 220;
  const empty = loading || text.replace(/\s/g, "").length < 24;
  return { text: empty ? "" : text, empty, loading };
}

const STALE_ANSWER = /mos parcha topilmadi|мос парча топилмади|berilgan ma.lumot yo|берилган ма.лумот йў/i;

export function loadChat() {
  try {
    const data = JSON.parse(sessionStorage.getItem(CHAT_KEY) || "[]");
    if (!Array.isArray(data)) return [];
    return data.filter((item) => item && (item.role === "user" || item.role === "ai") && typeof item.text === "string" && !(item.role === "ai" && STALE_ANSWER.test(item.text)));
  } catch (err) {
    return [];
  }
}

export function rememberChat(messages) {
  try { sessionStorage.setItem(CHAT_KEY, JSON.stringify(messages || [])); } catch (err) { /* chat xotirasi yopiq */ }
}

export function queueRead(job) {
  try { sessionStorage.setItem(READ_KEY, JSON.stringify(job)); } catch (err) { /* navbat yozilmadi */ }
}

export function loadRead() {
  try { return JSON.parse(sessionStorage.getItem(READ_KEY) || "null"); } catch (err) { return null; }
}

export function clearRead() {
  try { sessionStorage.removeItem(READ_KEY); } catch (err) { /* navbat o‘chmadi */ }
}

export function queueToast(text) {
  try { sessionStorage.setItem(TOAST_KEY, text); } catch (err) { /* eslatma yozilmadi */ }
}

export function takeToast() {
  try {
    const text = sessionStorage.getItem(TOAST_KEY) || "";
    if (text) sessionStorage.removeItem(TOAST_KEY);
    return text;
  } catch (err) {
    return "";
  }
}
