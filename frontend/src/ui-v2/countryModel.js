export const CODES = ["AF", "TJ", "KG", "KZ", "TM"];

export const COUNTRY_LABEL = {
  AF: "Afgʻoniston",
  TJ: "Tojikiston",
  KG: "Qirgʻiziston",
  KZ: "Qozogʻiston",
  TM: "Turkmaniston",
  UZ: "Oʻzbekiston",
  ALL: "Umumiy",
};

const MENTION = [
  ["AF", ["afgoniston", "afganiston", "afganistan", "afghanistan", "qobul", "kabul"]],
  ["TJ", ["tojikiston", "tojiiston", "tojiston", "tojikstan", "tojikston", "tozhikiston", "tajikistan", "tadjikistan", "dushanbe"]],
  ["KG", ["qirgiziston", "qirgiston", "kirgiziston", "kirgizstan", "kyrgyzstan", "bishkek"]],
  ["KZ", ["qozogiston", "qozoqiston", "qozogstan", "qazaqstan", "kazakhstan", "kazahstan", "kazakh", "astana", "olmaota", "almaty", "nursultan"]],
  ["TM", ["turkmaniston", "turkmeniston", "turkmanstan", "turkmenistan", "ashxobod", "ashgabat", "ashgabad"]],
  ["UZ", ["ozbekiston", "uzbekiston", "oʻzbekiston"]],
];

const SHORT = { af: "AF", tj: "TJ", kg: "KG", kz: "KZ", tm: "TM" };

const ALIASES = {
  AF: "AF", AFG: "AF", "004": "AF", "4": "AF", AFGHANISTAN: "AF", AFGONISTON: "AF",
  TJ: "TJ", TJK: "TJ", "762": "TJ", TAJIKISTAN: "TJ", TOJIKISTON: "TJ",
  KG: "KG", KGZ: "KG", "417": "KG", KYRGYZSTAN: "KG", KIRGIZISTON: "KG", QIRGIZISTON: "KG",
  KZ: "KZ", KAZ: "KZ", "398": "KZ", KAZAKHSTAN: "KZ", QOZOGISTON: "KZ", QOZOQISTON: "KZ",
  TM: "TM", TKM: "TM", "795": "TM", TURKMENISTAN: "TM", TURKMANISTON: "TM",
  UZ: "UZ", UZB: "UZ", "860": "UZ", UZBEKISTON: "UZ", OZBEKISTON: "UZ",
  ALL: "ALL", UMUMIY: "ALL",
};

const CYR = [
  ["ш", "sh"], ["ч", "ch"], ["ё", "yo"], ["ю", "yu"], ["я", "ya"],
  ["ў", "o"], ["ӯ", "u"], ["ғ", "g"], ["қ", "q"], ["ҳ", "h"], ["ҷ", "j"], ["ӣ", "i"],
  ["ж", "j"], ["ц", "ts"], ["э", "e"],
  ["а", "a"], ["б", "b"], ["в", "v"], ["г", "g"], ["д", "d"], ["е", "e"], ["з", "z"],
  ["и", "i"], ["й", "y"], ["к", "k"], ["л", "l"], ["м", "m"], ["н", "n"], ["о", "o"],
  ["п", "p"], ["р", "r"], ["с", "s"], ["т", "t"], ["у", "u"], ["ф", "f"], ["х", "x"], ["ы", "i"],
];

const CYR_NAME = {
  AF: "Афғонистон",
  TJ: "Тожикистон",
  KG: "Қирғизистон",
  KZ: "Қозоғистон",
  TM: "Туркманистон",
  UZ: "Ўзбекистон",
  ALL: "Умумий",
};

const TAJIK_MARK = /[ҷӯӣҶӮӢ]|ифротгаро|ташкилкунандаи|мамнӯъ|мамнуъ/;

function fold(text) {
  let value = String(text || "").toLowerCase();
  CYR.forEach(([from, to]) => { value = value.split(from).join(to); });
  return value.replace(/[ʻʼ'’‘`′]/g, "");
}

export function mentionedCountries(text) {
  const folded = fold(text);
  const found = [];
  for (const [code, words] of MENTION) {
    if (words.some((word) => folded.includes(word))) found.push(code);
  }
  for (const token of folded.split(/[^a-z0-9]+/)) {
    const code = SHORT[token];
    if (code && !found.includes(code)) found.push(code);
  }
  return found;
}

export function missLine(missing) {
  const names = (missing || []).map((code) => COUNTRY_LABEL[code] || code);
  if (!names.length) return "";
  return names.join(", ") + " boʻyicha maʼlumot topilmadi";
}

export function branchesForQuestion(sources, docs, query) {
  const asked = mentionedCountries(query);
  const found = groupSources(sources, docs);
  const matched = asked.length ? found.filter((item) => asked.includes(item.code)) : found;
  const missing = asked.filter((code) => !matched.some((item) => item.code === code));
  return { asked, matched, missing };
}

export function countryCode(value) {
  const raw = String(value || "").trim().toUpperCase().replace(/[ʻʼ'’`]/g, "").replace(/[\s._-]+/g, "");
  if (!raw) return "";
  if (raw === "ALL" || raw === "UMUMIY") return "ALL";
  if (raw === "UZ" || raw === "UZB" || raw === "860") return "UZ";
  return ALIASES[raw] || (CODES.includes(raw) ? raw : "");
}

export function isConfirmed(row) {
  const status = String(row?.status || "");
  if (status === "failed") return false;
  if (row?.rag_indexed === false || row?.rag_indexed === 0) return false;
  const text = String(row?.translated_text || row?.full_text || row?.title_uz || "").trim();
  return Boolean(row?.rag_indexed) && text.length > 20;
}

export function rowCountry(row) {
  const raw = row?.cc || row?.country_code || row?.country || row?.countryCode || row?.country_name;
  if (!String(raw || "").trim()) return "ALL";
  return countryCode(raw);
}

export function clipTitle(text) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (!clean) return "";
  return clean.length > 96 ? clean.slice(0, 95).trimEnd() + "…" : clean;
}

const PHONETIC = /xostasi|jandar|mavzuoy|pechida|shea\s+kane|darunjo|jumlad|voyati|meguy|parvanda|kuzatishmaydi|darmis|xabarxo|griftashu/i;

export function looksForeignTitle(text) {
  const raw = String(text || "");
  if (TAJIK_MARK.test(raw) || PHONETIC.test(raw)) return true;
  const cyr = (raw.match(/[\u0400-\u04FF]/g) || []).length;
  const arab = (raw.match(/[\u0600-\u06FF]/g) || []).length;
  return cyr > 18 || arab > 18;
}

export function scriptCyr() {
  if (typeof document !== "undefined" && document.documentElement.dataset.script === "cyr") return true;
  try {
    return localStorage.getItem("lingvo.script") === "cyr" || localStorage.getItem("lingvo.lang") === "1";
  } catch (err) {
    return false;
  }
}

export function countryName(code) {
  if (scriptCyr()) return CYR_NAME[code] || COUNTRY_LABEL[code] || code;
  return COUNTRY_LABEL[code] || code;
}

export function isBareCountry(text) {
  const codes = mentionedCountries(text);
  if (codes.length !== 1) return false;
  let folded = fold(text);
  MENTION.forEach(([, words]) => {
    words.forEach((word) => { folded = folded.split(word).join(" "); });
  });
  return folded.replace(/[^a-z0-9]+/g, "").length < 3;
}

export function analysisQuery(text) {
  if (!isBareCountry(text)) return text;
  const name = COUNTRY_LABEL[mentionedCountries(text)[0]] || text;
  return name + " bo‘yicha qisqa tahliliy xulosa ber";
}

export function uzbekChips(code, count) {
  const name = countryName(code);
  const total = Math.max(0, Number(count) || 0);
  if (scriptCyr()) {
    return [
      { type: "query", label: name + " бўйича умумий хулоса бер", query: name + " бўйича умумий хулоса бер" },
      { type: "query", label: "Сўнгги келган " + total + " та материални таҳлил қил", query: name + " бўйича сўнгги келган " + total + " та материални таҳлил қил" },
      { type: "query", label: "Асосий хавф ва сигналларни ажратиб бер", query: name + " бўйича асосий хавф ва сигналларни ажратиб бер" },
      { type: "query", label: "Манбалар рўйхатини кўрсат", query: name + " манбалари рўйхатини кўрсат" },
    ];
  }
  return [
    { type: "query", label: name + " bo‘yicha umumiy xulosa ber", query: name + " bo‘yicha umumiy xulosa ber" },
    { type: "query", label: "So‘nggi kelgan " + total + " ta materialni tahlil qil", query: name + " bo‘yicha so‘nggi kelgan " + total + " ta materialni tahlil qil" },
    { type: "query", label: "Asosiy xavf va signallarni ajratib ber", query: name + " bo‘yicha asosiy xavf va signallarni ajratib ber" },
    { type: "query", label: "Manbalar ro‘yxatini ko‘rsat", query: name + " manbalari ro‘yxatini ko‘rsat" },
  ];
}

function liveCount(text, count) {
  const live = String(Math.max(0, Number(count) || 0));
  return String(text || "")
    .replace(/(\d+)\s*та/gi, live + " та")
    .replace(/(\d+)\s*ta\b/gi, live + " ta");
}

export function keepUzbekChips(items, code, count) {
  const clean = (items || []).filter((chip) => {
    const label = String(chip?.label || "");
    const ask = String(chip?.query || "");
    return label && !looksForeignTitle(label) && !looksForeignTitle(ask);
  });
  const base = code && clean.length < 2 ? uzbekChips(code, count) : clean.slice(0, 4);
  return base.map((chip) => ({
    ...chip,
    label: liveCount(chip.label, count),
    query: liveCount(chip.query, count),
  }));
}

export function documentAsk(topic) {
  const name = countryName(topic?.country || "TJ");
  const title = topic?.title && !/^Hujjat\b/.test(topic.title) ? topic.title : "";
  if (scriptCyr()) {
    return title
      ? name + " ҳужжати «" + title + "» бўйича қисқа таҳлил бер"
      : name + " бўйича " + (topic?.id || "") + "-рақамли ҳужжатни таҳлил қил";
  }
  return title
    ? name + " hujjati «" + title + "» bo‘yicha qisqa tahlil ber"
    : name + " bo‘yicha " + (topic?.id || "") + "-raqamli hujjatni tahlil qil";
}

export function displayTitle(row) {
  const file = String(row?.file || row?.file_name || "");
  const translated = String(row?.translated_text || "").split(/\n+/).map((line) => line.trim()).find((line) => line.length > 8);
  const candidates = [row?.title_uz, row?.summary_uz, row?.uz_text, row?.translated_title, translated, row?.summary, row?.sum, row?.headline, row?.head, row?.title];
  for (const item of candidates) {
    const text = String(item || "").replace(/\s+/g, " ").trim();
    if (!text || text === file || looksForeignTitle(text)) continue;
    if (/\.(transcript|translation|txt|wav|png|jpe?g|pdf|docx|xlsx)$/i.test(text)) continue;
    return clipTitle(text);
  }
  if (/\.(wav|mp3|m4a|ogg)$/i.test(file)) {
    const name = countryName(rowCountry(row));
    return "Audio yozuv" + (name ? " (" + name + " · shovqinli transkripsiya)" : "");
  }
  const id = String(row?.id || row?.document_id || "").replace(/^in-/, "");
  return id ? "Hujjat " + id : "";
}

function hasHeadline(row) {
  const file = String(row?.file || "");
  const headline = String(row?.headline || "").trim();
  return Boolean(headline && headline !== file && !/\.(transcript|translation)\.txt$/i.test(headline));
}

export function topicFrom(row) {
  const title = displayTitle(row);
  if (!title) return null;
  const id = String(row?.id || "").replace(/^in-/, "");
  return {
    key: id || row?.file || title,
    id,
    country: rowCountry(row),
    title,
    file: row?.file || row?.file_name || "",
    summary: row?.summary || row?.sum || "",
    summaryUz: row?.summary_uz || row?.uz_text || row?.translated_text || "",
    text: row?.full_text || "",
    created: row?.created_at || row?.day || "",
    kind: String(row?.file || row?.file_name || "").split(".").pop() || "",
  };
}

export function localBrief(topic) {
  const candidates = [topic?.summaryUz, topic?.summary, topic?.text];
  const uz = candidates.map((value) => String(value || "").replace(/\s+/g, " ").trim()).find((value) => value.length > 12 && !looksForeignTitle(value));
  if (uz) return uz.slice(0, 420);
  const file = topic?.file || topic?.title || "material";
  const name = countryName(topic?.country || "");
  const day = String(topic?.created || "").slice(0, 10);
  return (name ? name + " materiali. " : "") + file + (day ? " · " + day : "") + ".";
}

export function documentQuery(topic) {
  const file = String(topic?.file || "").trim();
  if (file) return "«" + file + "» fayli bo‘yicha qisqa tahlil ber";
  const title = topic?.title && !/^Hujjat\b/.test(topic.title) && !looksForeignTitle(topic.title) ? topic.title : "";
  return title ? title + " bo‘yicha qisqa tahlil ber" : "";
}

export function visibleTopics(rows, limit) {
  const rich = (rows || []).filter(hasHeadline);
  return (rich.length ? rich : rows || []).map(topicFrom).filter(Boolean).slice(0, limit);
}

export function shareBag(rows) {
  const list = rows || [];
  const total = list.length;
  const bag = {};
  for (const code of CODES) {
    const n = list.filter((row) => rowCountry(row) === code).length;
    bag[code] = { n, pct: total ? Math.round((n / total) * 100) : 0 };
  }
  return bag;
}

export function groupSources(sources, docs) {
  const values = sources && typeof sources === "object" ? Object.values(sources) : [];
  const buckets = new Map();
  for (const src of values) {
    if (!src || typeof src !== "object") continue;
    const file = src.file_name || src.file || "";
    const rawId = src.document_id;
    const doc = (docs || []).find((row) => {
      const id = String(row.id || "").replace(/^in-/, "");
      return (rawId && id === String(rawId)) || (file && row.file === file);
    });
    const code = countryCode(src.country_code || src.cc || src.country || doc?.cc || doc?.country_code || "");
    if (!code) continue;
    const topic = doc
      ? topicFrom(doc)
      : (file && !/\.(transcript|translation)\.txt$/i.test(file)
        ? { key: String(rawId || file), id: rawId || "", title: clipTitle(file.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ")), file, summary: "", text: "" }
        : null);
    if (!topic || !topic.title) continue;
    const list = buckets.get(code) || [];
    if (!list.some((item) => item.key === topic.key)) list.push(topic);
    buckets.set(code, list);
  }
  return [...buckets.entries()].map(([code, topics]) => ({
    code,
    count: topics.length,
    topics: topics.slice(0, 3),
    kind: "match",
  }));
}
