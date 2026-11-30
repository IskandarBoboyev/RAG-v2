import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api.js";
import { AgentFaceAvatar } from "../components/AgentFaceAvatar.jsx";
import { startVoiceSession } from "../voice/session.js";
import { COUNTRIES, CentralAsiaMap } from "./CentralAsiaMap.jsx";
import { DocumentDossier } from "./DocumentDossier.jsx";
import { GlobeCanvas, countryFocus } from "./GlobeTransition.jsx";
import { IntakeCharts } from "./Metric3DChart.jsx";
import { analysisQuery, branchesForQuestion, countryCode, countryName, isConfirmed, keepUzbekChips, localBrief, missLine, mentionedCountries, rowCountry, scriptCyr, shareBag, topicFrom, visibleTopics } from "./countryModel.js";
import { foldText, formatReading, interpretCommand, loadChat, pageByRoute, queueRead, queueToast, readPageContent, rememberChat, takeOpenTags } from "./pageAgent.js";
import { HeaderTools } from "../theme/HeaderTools.jsx";
import { applyTheme } from "../theme/theme.js";
import { RichText, stripMd } from "../ui/richText.jsx";
import "./executive.css";

function navLabels() {
  const studio = scriptCyr() ? "AI Студио" : "AI Studio";
  return [
    ["/", "Rahbar"],
    ["/analyst", "Hujjatlar"],
    ["/studio", studio],
  ];
}

const MORE = [
  ["/denoise", "Shovqin tozalash"],
  ["/reports", "Hisobotlar"],
  ["/monitoring", "Monitoring"],
  ["/tarjimon", "Tarjimon"],
  ["/pipeline", "Jarayon"],
  ["/glossary", "Glossariy"],
  ["/admin", "Boshqaruv"],
  ["/settings", "Sozlamalar"],
  ["/v1-home", "Bosh sahifa"],
];

const PROMPTS = [
  "Qaysi davlatlardan maʼlumot bor?",
  "Soʻnggi muhim xabarlar",
  "Muhim xabarlar qayerdan kelgan?",
];

const AGENT_LINKS = [
  ["Rahbar panelini och", "Rahbar"],
  ["Hujjatlar sahifasini och", "Hujjatlar"],
  ["AI Studio sahifasini och", "AI Studio"],
  ["Monitoringni ko‘rsat", "Monitoring"],
  ["Hisobotlarni och", "Hisobotlar"],
  ["Sozlamalarni och", "Sozlamalar"],
  ["Shu sahifada nima bor?", "Shu sahifa"],
  ["Tojikiston bo‘yicha ma’lumot ber", "Tojikiston"],
];

function AgentBar({ onAsk }) {
  return (
    <div className="exec-agent">
      <div className="exec-agent-head"><i /> <span>AI Agent</span> <b>Faol</b></div>
      <div className="exec-agent-links">
        {AGENT_LINKS.map(([phrase, label]) => (
          <button key={phrase} type="button" onClick={() => onAsk(phrase)}>{label}</button>
        ))}
      </div>
    </div>
  );
}

const RANGES = [
  ["today", "Bugun"],
  ["7d", "7 kun"],
  ["30d", "30 kun"],
  ["all", "Barchasi"],
];

const BRIEF_STYLES = [
  ["thesis_3", "3 bandli tezis"],
  ["brief_memo", "Qisqa maʼlumotnoma"],
  ["custom", "Maxsus soʻrov"],
];

function show(value) {
  return value == null ? "—" : String(value);
}

async function getJson(path) {
  const headers = {};
  const token = typeof localStorage !== "undefined" ? localStorage.getItem("lingvo.token") : "";
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(path, { headers });
  if (!res.ok) throw new Error(res.status + " " + path);
  return res.json();
}

function inRange(row, range) {
  if (range === "all") return true;
  const time = new Date(row?.created_at || "").getTime();
  if (!Number.isFinite(time)) return false;
  if (range === "today") {
    const now = new Date();
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    return time >= start && time < start + 86400000;
  }
  const span = range === "7d" ? 7 : 30;
  return time >= Date.now() - span * 86400000;
}

function readTotal(summary, docs) {
  const sub = summary?.kpi?.today_received?.sub || "";
  const match = /jami\s+(\d+)/i.exec(sub);
  if (match) return Number(match[1]);
  return Array.isArray(docs) ? docs.length : null;
}

function readKpi(summary, key) {
  const value = summary?.kpi?.[key]?.value;
  return Number.isFinite(value) ? value : null;
}

function readAnswer(paragraphs) {
  const lines = [];
  for (const para of paragraphs || []) {
    if (Array.isArray(para)) {
      const text = para.filter((part) => typeof part === "string").join("").trim();
      if (text) lines.push(text);
    } else if (typeof para === "string" && para.trim()) lines.push(para.trim());
  }
  return lines.join("\n\n");
}

function sourceLit(sources) {
  const values = sources && typeof sources === "object" ? Object.values(sources) : [];
  const ids = [];
  const files = [];
  values.forEach((src) => {
    if (!src || typeof src !== "object") return;
    if (src.document_id != null && String(src.document_id)) ids.push(String(src.document_id));
    const file = src.file_name || src.file || "";
    if (file) files.push(file);
  });
  return { ids, files };
}

function sourceTags(sources, asked) {
  const values = sources && typeof sources === "object" ? Object.values(sources) : [];
  const named = asked && asked.length ? new Set(asked) : null;
  const seen = new Set();
  const tags = [];
  for (const src of values) {
    if (!src || typeof src !== "object") continue;
    const file = src.file_name || src.file || "";
    const code = countryCode(src.country_code || src.cc || src.country || "");
    if (named && (!code || !named.has(code))) continue;
    const key = code + "|" + file;
    if (!file || seen.has(key)) continue;
    seen.add(key);
    tags.push((code ? code + " · " : "") + file);
  }
  return tags;
}

function sourceSeries(sources, asked) {
  const named = asked && asked.length ? new Set(asked) : null;
  const bag = Object.fromEntries(COUNTRIES.map((country) => [country.code, 0]));
  const values = sources && typeof sources === "object" ? Object.values(sources) : [];
  for (const src of values) {
    if (!src || typeof src !== "object") continue;
    const code = countryCode(src.country_code || src.cc || src.country || "");
    if (!code || !(code in bag)) continue;
    if (named && !named.has(code)) continue;
    bag[code] += 1;
  }
  return COUNTRIES.map((country) => ({ code: country.code, label: country.name, value: bag[country.code] }));
}

function BriefBody({ markdown }) {
  return (
    <div className="md">
      {String(markdown || "").split("\n").map((line, index) => (
        line.startsWith("#")
          ? <h4 key={index}>{stripMd(line.replace(/^#+\s*/, ""))}</h4>
          : <div key={index}>{line ? <RichText text={line} /> : "\u00a0"}</div>
      ))}
    </div>
  );
}

export function ExecutiveDashboard() {
  const navigate = useNavigate();
  const [mode, setMode] = useState("map");
  const modeRef = useRef("map");
  const [view, setView] = useState("globe");
  const viewRef = useRef("globe");
  const landAt = useRef(0);
  const flyTimer = useRef(0);
  const worldRef = useRef(null);
  const anchorRef = useRef(null);
  const globeZoom = useRef(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const moreRef = useRef(null);
  const [zoom, setZoom] = useState(1);
  const [range, setRange] = useState("all");
  const [summary, setSummary] = useState(null);
  const [docs, setDocs] = useState(null);
  const [phase, setPhase] = useState(() => (loadChat().length ? "panel_open" : "idle"));
  const [chatOpen, setChatOpen] = useState(true);
  const [chatWide, setChatWide] = useState(false);
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState(loadChat);
  const [branches, setBranches] = useState([]);
  const [selected, setSelected] = useState("");
  const [dossier, setDossier] = useState(null);
  const [netCat, setNetCat] = useState(null);
  const [litDocs, setLitDocs] = useState({ ids: [], files: [] });
  const logRef = useRef(null);
  const [openTopic, setOpenTopic] = useState(null);
  const [asked, setAsked] = useState([]);
  const [hoverCountry, setHoverCountry] = useState("");
  const [aim, setAim] = useState(null);
  const [borderReveal, setBorderReveal] = useState(0);
  const [missNote, setMissNote] = useState("");
  const [error, setError] = useState("");
  const [voice, setVoice] = useState(null);
  const [briefFor, setBriefFor] = useState(null);
  const [briefStyle, setBriefStyle] = useState("");
  const [customAsk, setCustomAsk] = useState("");
  const [busyBrief, setBusyBrief] = useState(false);
  const sessionRef = useRef("");
  const voiceRef = useRef(null);
  const seqRef = useRef(0);
  const timerRef = useRef(0);
  const acceptRef = useRef(() => {});
  const docsRef = useRef([]);
  const keepSceneRef = useRef(false);
  const localNoteRef = useRef("");
  const resetRef = useRef(() => {});
  docsRef.current = docs || [];

  useEffect(() => {
    let stop = false;
    const pull = () => {
      Promise.all([api.dashboardSummary(), getJson("/api/v1/documents")])
        .then(([dash, list]) => {
          if (stop) return;
          setSummary(dash);
          setDocs(Array.isArray(list?.items) ? list.items.filter(isConfirmed) : []);
          setError("");
        })
        .catch((err) => { if (!stop) setError(err.message || "Maʼlumot yuklanmadi"); });
    };
    pull();
    const timer = window.setInterval(pull, 30000);
    return () => { stop = true; window.clearInterval(timer); };
  }, []);

  useEffect(() => () => {
    window.clearTimeout(timerRef.current);
    window.clearTimeout(flyTimer.current);
  }, []);

  useEffect(() => {
    if (!moreOpen) return undefined;
    const close = (event) => {
      if (!moreRef.current?.contains(event.target)) setMoreOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [moreOpen]);

  useEffect(() => {
    if (dossier) return undefined;
    const node = logRef.current;
    if (!node) return undefined;
    node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
    return undefined;
  }, [messages, phase, dossier]);

  useEffect(() => {
    const hook = {
      context: () => ({ scope: "all", files: [], pinnedFile: "", sessionId: sessionRef.current || "" }),
      accept: (body) => acceptRef.current(body),
      stopMic: () => {},
    };
    window.__lingvoChat = hook;
    return () => {
      if (window.__lingvoChat === hook) delete window.__lingvoChat;
      if (!window.__lingvoAgent) {
        voiceRef.current?.stop();
        voiceRef.current = null;
      }
    };
  }, []);

  const filtered = useMemo(() => (docs || []).filter((row) => inRange(row, range)), [docs, range]);
  const counts = useMemo(() => {
    if (!docs) return null;
    const bag = shareBag(filtered);
    const total = filtered.length;
    const uz = filtered.filter((row) => rowCountry(row) === "UZ").length;
    const all = filtered.filter((row) => rowCountry(row) === "ALL").length;
    bag.UZ = { n: uz, pct: total ? Math.round((uz / total) * 100) : 0 };
    bag.ALL = { n: all, pct: total ? Math.round((all / total) * 100) : 0 };
    return bag;
  }, [docs, filtered]);
  const preview = useMemo(() => {
    const bag = {};
    for (const country of COUNTRIES) {
      bag[country.code] = visibleTopics(filtered.filter((row) => rowCountry(row) === country.code), 2);
    }
    return bag;
  }, [filtered]);
  const focus = asked.length
    ? asked
    : (phase === "searching" || !branches.length ? null : branches.map((item) => item.code));
  const totalDocs = readTotal(summary, docs);
  const kpis = [
    ["Jami hujjat", totalDocs],
    ["RAG indekslangan", readKpi(summary, "processed_done")],
    ["Bugun kelgan", readKpi(summary, "today_received")],
    ["Muhim", readKpi(summary, "important_total")],
  ];

  function showView(next) {
    viewRef.current = next;
    setView(next);
    if (next === "map") setBorderReveal((value) => value + 1);
  }

  function beginFly() {
    if (viewRef.current !== "globe") {
      landAt.current = performance.now();
      window.clearTimeout(flyTimer.current);
      return;
    }
    const land = performance.now() + 1700;
    landAt.current = land;
    showView("fly");
    window.clearTimeout(flyTimer.current);
    flyTimer.current = window.setTimeout(() => {
      if (viewRef.current === "fly") showView(modeRef.current === "graph" ? "graph" : "map");
    }, 1700);
  }

  function beginRetreat() {
    if (viewRef.current === "globe" || viewRef.current === "retreat") return;
    window.clearTimeout(flyTimer.current);
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setZoom(1);
      showView("globe");
      return;
    }
    setZoom(1);
    showView("retreat");
    flyTimer.current = window.setTimeout(() => {
      if (viewRef.current === "retreat") showView("globe");
    }, 1500);
  }

  useEffect(() => {
    const node = worldRef.current;
    if (!node) return undefined;
    const onWheel = (event) => {
      const summary = event.target.closest?.(".exec-detail, .exec-dossier ol, .exec-net-docs");
      if (summary) {
        const down = event.deltaY > 0;
        const atTop = summary.scrollTop <= 0;
        const atBottom = summary.scrollTop + summary.clientHeight >= summary.scrollHeight - 1;
        if ((down && atBottom) || (!down && atTop)) event.preventDefault();
        return;
      }
      event.preventDefault();
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => node.removeEventListener("wheel", onWheel);
  }, []);

  function reveal(payload, seq, query) {
    const named = branchesForQuestion(payload?.sources, docsRef.current, query);
    let next = named.matched;
    const code = named.asked[0];
    if (code) {
      const rows = (docsRef.current || []).filter((row) => rowCountry(row) === code);
      if (rows.length) next = [{ code, count: rows.length, topics: rows.map(topicFrom).filter(Boolean).slice(0, 12), kind: "match" }];
    }
    const liveCount = code
      ? (docsRef.current || []).filter((row) => rowCountry(row) === code).length
      : (docsRef.current || []).length;
    const chips = keepUzbekChips(payload?.suggestions, code, liveCount);
    const wait = Math.max(0, landAt.current - performance.now());
    window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => {
      if (seq !== seqRef.current) return;
      setAsked(named.asked);
      setMissNote(missLine(named.missing));
      if (viewRef.current === "fly" && modeRef.current !== "graph") showView("map");
      if (!keepSceneRef.current) {
        setBranches(next);
        setSelected(next[0]?.code || "");
      }
      setOpenTopic(null);
      setPhase("branching");
      timerRef.current = window.setTimeout(() => {
        if (seq !== seqRef.current) return;
        const opened = takeOpenTags(readAnswer(payload?.paragraphs));
        const raw = opened.text || "";
        const missed = /mos parcha topilmadi|мос парча топилмади|berilgan ma.lumot yo|берилган ма.лумот йў/i.test(raw);
        const text = missed ? (localNoteRef.current || "Berilgan hujjatlarda bu savol bo‘yicha parcha yo‘q.") : (raw || localNoteRef.current || "Javob matni kelmadi");
        setMessages((prev) => {
          const next = prev.concat([{
            role: "ai",
            text,
            sources: payload?.sources || {},
            suggestions: chips,
            meta: null,
          }]);
          rememberChat(next);
          return next;
        });
        setPhase("panel_open");
        setLitDocs(sourceLit(payload?.sources));
        if (opened.route) {
          const page = pageByRoute(opened.route);
          queueToast((page?.label || "Sahifa") + " sahifasi ochildi.");
          navigate(opened.route);
        }
      }, 780);
    }, wait);
  }

  function speak(query, reply) {
    const next = messages.concat(
      [{ role: "user", text: query }],
      [{ role: "ai", text: reply, sources: {}, suggestions: [], meta: null }],
    );
    rememberChat(next);
    setMessages(next);
    setError("");
    setBriefFor(null);
    setDraft("");
    setChatOpen(true);
    setPhase("panel_open");
    return reply;
  }

  function openNetwork(code) {
    modeRef.current = "graph";
    setMode("graph");
    setChatOpen(true);
    setNetCat(null);
    setLitDocs({ ids: [], files: [] });
    if (viewRef.current !== "globe" && viewRef.current !== "retreat" && viewRef.current !== "graph") showView("graph");
    pickCountry(code);
  }

  function agentCommand(query) {
    const text = foldText(query);
    const country = mentionedCountries(query)[0] || (/\bumumiy\b/.test(text) ? "ALL" : "");
    const pageWord = /\bsahifa\b/.test(text);
    const motion = /\b(och|oching|ochib|ot|oting|korsat|korsating|qayt|qayting)\b/.test(text);
    if (/bugun/.test(text) && /filtr/.test(text)) {
      setRange("today");
      return speak(query, "Marhamat, bugungi hujjatlarni oldim.");
    }
    if (/yaqinlashtir/.test(text)) {
      zoomScene(-1);
      return speak(query, "Marhamat, yaqinlashtirdim.");
    }
    if (/uzoqlashtir/.test(text)) {
      zoomScene(1);
      return speak(query, "Marhamat, uzoqlashtirdim.");
    }
    const ordinal = text.includes("uchinchi") ? 2 : text.includes("ikkinchi") ? 1 : text.includes("birinchi") ? 0 : -1;
    if (ordinal >= 0 && /hujjat|och/.test(text)) {
      const topic = (branches.find((item) => item.code === (selected || country))?.topics || [])[ordinal];
      if (topic) openDocument(topic);
      return speak(query, topic ? "Marhamat, hujjatni ochdim." : "Kechirasiz, bu o‘rinda hujjat ko‘rinmayapti.");
    }
    if (/xarita/.test(text) && (text === "xarita" || /och|qayt|korsat|ot\b/.test(text))) {
      modeRef.current = "map";
      setMode("map");
      if (viewRef.current === "globe" || viewRef.current === "retreat") beginFly();
      else showView("map");
      if (country) pickCountry(country);
      return speak(query, "Tayyor, xaritani ochdim.");
    }
    if (!pageWord && /globus/.test(text) && /\b(och|oching|qayt|qayting)\b/.test(text)) {
      beginRetreat();
      return speak(query, "Tayyor, globusni ochdim.");
    }
    if (!pageWord && country && (/\btarmo/.test(text) || /\b(ot|oting)\b/.test(text) || motion)) {
      openNetwork(country);
      return speak(query, "Xo‘p bo‘ladi, " + countryName(country) + " tarmog‘ini ochdim.");
    }
    if (!pageWord && (modeRef.current === "graph" || viewRef.current === "graph")) {
      let catId = "";
      let label = "";
      if (/\b(pdf|tahlil)\b/.test(text) && motion) {
        catId = "pdf";
        label = "Tahlil / PDF";
      } else if (/\baudio\b/.test(text) && motion) {
        catId = "audio";
        label = "Audio";
      } else if (/\bhujjat/.test(text) && motion) {
        catId = "docs";
        label = "Hujjatlar";
      }
      if (catId) {
        setNetCat({ id: catId, n: Date.now() });
        return speak(query, "Xo‘p bo‘ladi, " + label + " toifasini ochdim.");
      }
    }
    const command = interpretCommand(query, "/");
    if (!command) return "";
    if (command.action === "theme") {
      applyTheme(command.theme);
      return speak(query, command.theme === "light" ? "Kunduzgi rejim yoqildi." : "Tungi rejim yoqildi.");
    }
    setError("");
    setBriefFor(null);
    setDraft("");
    if (command.action === "read" && command.current) {
      const page = readPageContent();
      const next = messages.concat(
        [{ role: "user", text: query }],
        [{ role: "ai", text: formatReading(command.label, page), sources: {}, suggestions: [] }],
      );
      rememberChat(next);
      setMessages(next);
      setPhase("panel_open");
      setChatOpen(true);
      return formatReading(command.label, page);
    }
    if (command.action === "open" && command.current) {
      const reply = "Marhamat, " + command.label + " ochiq.";
      const next = messages.concat(
        [{ role: "user", text: query }],
        [{ role: "ai", text: reply, sources: {}, suggestions: [] }],
      );
      rememberChat(next);
      setMessages(next);
      setPhase("panel_open");
      setChatOpen(true);
      return reply;
    }
    const note = "Marhamat, " + command.label + " sahifasiga o‘tdik.";
    const next = messages.concat(
      [{ role: "user", text: query }],
      command.action === "open" ? [{ role: "ai", text: note, sources: {}, suggestions: [] }] : [],
    );
    rememberChat(next);
    setMessages(next);
    if (command.action === "read") queueRead({ route: command.route, label: command.label, query });
    else queueToast(note);
    navigate(command.route);
    return note;
  }

  function openDocument(topic) {
    setChatOpen(true);
    setPhase("panel_open");
    setDossier({
      token: String(topic?.key || topic?.id || topic?.title || "doc") + ":" + Date.now(),
      id: topic?.id || "",
      country: topic?.country || "",
      title: topic?.title || topic?.file || "Hujjat",
      file: topic?.file || "",
      created: topic?.created || "",
      kind: topic?.kind || "",
      summary: localBrief(topic),
    });
  }

  async function ask(text, keepScene) {
    const query = String(text || "").trim();
    if (!query || phase === "searching") return;
    if (agentCommand(query)) return;
    keepSceneRef.current = Boolean(keepScene);
    const seq = ++seqRef.current;
    const history = messages.filter((item) => item.role === "user").map((item) => item.text).slice(-3);
    setError("");
    setBriefFor(null);
    setDraft("");
    setOpenTopic(null);
    if (!keepScene) {
      setBranches([]);
      localNoteRef.current = "";
      setDossier(null);
    }
    setAsked(mentionedCountries(query));
    setMissNote("");
    if (!keepScene) beginFly();
    setPhase("searching");
    setMessages((prev) => {
      const next = prev.map((item) => (item.role === "ai" ? { ...item, suggestions: [] } : item)).concat([{ role: "user", text: query }]);
      rememberChat(next);
      return next;
    });
    const started = performance.now();
    try {
      const res = await api.chat({
        query: analysisQuery(query),
        scope: "all",
        files: [],
        source_filter: "",
        history,
        session_id: sessionRef.current || "",
      });
      if (seq !== seqRef.current) return;
      sessionRef.current = res?.session_id || sessionRef.current;
      const elapsed = performance.now() - started;
      if (elapsed < 700) await new Promise((resolve) => window.setTimeout(resolve, 700 - elapsed));
      if (seq !== seqRef.current) return;
      reveal(res, seq, query);
    } catch (err) {
      if (seq !== seqRef.current) return;
      const wait = Math.max(0, landAt.current - performance.now());
      window.setTimeout(() => {
        if (seq !== seqRef.current) return;
        setError(err.message || "So‘rov yuborilmadi");
        setPhase("panel_open");
      }, wait);
    }
  }

  acceptRef.current = (body) => {
    const query = String(body?.query || "").trim();
    if (!query) return "";
    const heard = agentCommand(query);
    if (heard) return String(heard).slice(0, 420);
    if (!Array.isArray(body?.paragraphs)) return "";
    const seq = ++seqRef.current;
    sessionRef.current = body.session_id || sessionRef.current;
    setError("");
    setBriefFor(null);
    setOpenTopic(null);
    setBranches([]);
    setAsked(mentionedCountries(query));
    setMissNote("");
    beginFly();
    setPhase("searching");
    setMessages((prev) => prev.map((item) => (item.role === "ai" ? { ...item, suggestions: [] } : item)).concat([{ role: "user", text: query }]));
    window.setTimeout(() => reveal(body, seq, query), 700);
  };

  function zoomScene(direction) {
    if (viewRef.current === "graph") {
      setZoom((value) => (direction < 0
        ? Math.min(2.17, +(value + 0.12).toFixed(2))
        : Math.max(0.72, +(value - 0.12).toFixed(2))));
      return;
    }
    globeZoom.current?.nudge(direction);
  }

  async function pickCountry(code) {
    if (phase === "searching") return;
    setNetCat(null);
    setLitDocs({ ids: [], files: [] });
    if (code === "ALL") {
      setSelected("ALL");
      setAsked([]);
      setAim(null);
      setMissNote("");
      setOpenTopic(null);
      const rows = (docsRef.current || []).filter(isConfirmed).filter((row) => rowCountry(row) === "ALL").filter((row) => inRange(row, range));
      setBranches([{ code: "ALL", count: rows.length, topics: rows.map(topicFrom).filter(Boolean).slice(0, 12), kind: "active" }]);
      modeRef.current = "graph";
      setMode("graph");
      if (viewRef.current === "globe" || viewRef.current === "retreat") beginFly();
      else showView("graph");
      return;
    }
    const focusAt = countryFocus(code);
    setSelected(code);
    setAsked([code]);
    setMissNote("");
    setOpenTopic(null);
    if (focusAt) setAim(focusAt);
    if (viewRef.current === "globe" || viewRef.current === "retreat") {
      if (modeRef.current !== "graph") {
        modeRef.current = "map";
        setMode("map");
      }
      beginFly();
    }
    const localRows = (docsRef.current || []).filter(isConfirmed).filter((row) => rowCountry(row) === code).filter((row) => inRange(row, range));
    setBranches([{ code, count: localRows.length, topics: localRows.map(topicFrom).filter(Boolean).slice(0, 12), kind: "active" }]);
  }

  async function pickTopic(topic) {
    setOpenTopic({ ...topic, body: "Tarjima ochilmoqda…", mode: "loading", original: "" });
    if (!topic.id) {
      setOpenTopic({ ...topic, body: "Hujjat identifikatori yo‘q", mode: "missing", original: topic.text || "" });
      return;
    }
    try {
      const row = await api.document(topic.id);
      const translation = String(row?.translated_text || row?.title_uz || "").trim();
      const original = String(row?.full_text || topic.text || "").trim();
      if (translation) {
        setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, body: translation, original, mode: "translation" } : prev));
        return;
      }
      setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, body: "Автоматик таржима қилинмоқда...", original, mode: "loading" } : prev));
      const saved = await api.retranslateDocument(topic.id);
      const ready = String(saved?.translated_text || "").trim();
      setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, body: ready || "Tarjima olinmadi", original, mode: ready ? "translation" : "error" } : prev));
    } catch (err) {
      setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, body: err.message || "Tarjima ochilmadi", mode: "error", original: "" } : prev));
    }
  }

  async function translateTopic(topic) {
    if (!topic?.id) return;
    setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, mode: "loading", body: "Tarjima tayyorlanmoqda…" } : prev));
    try {
      const saved = await api.retranslateDocument(topic.id);
      const translation = String(saved?.translated_text || "").trim();
      setOpenTopic((prev) => (prev && prev.key === topic.key ? {
        ...prev,
        body: translation,
        mode: translation ? "translation" : "missing",
      } : prev));
    } catch (err) {
      setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, body: err.message || "Tarjima olinmadi", mode: "error" } : prev));
    }
  }

  async function runBrief(index, style, custom) {
    const message = messages[index];
    const chip = (message?.suggestions || []).find((item) => item?.type === "report");
    if (!chip || busyBrief) return;
    setBusyBrief(true);
    setError("");
    try {
      const res = await api.chatBriefReport({
        session_id: sessionRef.current || "",
        topic: chip.topic || "",
        document_ids: chip.document_ids || [],
        style,
        custom_instruction: custom || "",
      });
      if (res?.session_id) sessionRef.current = res.session_id;
      setMessages((prev) => prev.map((item) => (item.role === "ai" ? { ...item, suggestions: [] } : item)).concat([{
        role: "ai",
        text: res?.content_md || "",
        sources: {},
        suggestions: [],
        meta: {
          is_brief_report: true,
          title: res?.title || chip.topic || "Hisobot",
          content_md: res?.content_md || "",
          document_ids: chip.document_ids || [],
        },
      }]));
      setBriefFor(null);
      setBriefStyle("");
    } catch (err) {
      setError(err.message || "Hisobot olinmadi");
    } finally {
      setBusyBrief(false);
    }
  }

  async function downloadBrief(message) {
    const meta = message?.meta || {};
    if (!meta.content_md) return;
    try {
      await api.exportReport({ format: "docx", content_md: meta.content_md, title: meta.title || "Hisobot" });
    } catch (err) {
      setError(err.message || "DOCX yuklanmadi");
    }
  }

  async function archiveBrief(index) {
    const message = messages[index];
    const meta = message?.meta || {};
    if (!meta.content_md || message.archived) return;
    try {
      const res = await api.saveReportFromChat({
        title: meta.title || "Chatdan qisqacha hisobot",
        content_md: meta.content_md,
        country_code: branches[0]?.code || "ALL",
        doc_count: (meta.document_ids || []).length,
      });
      if (!res?.report_id) return;
      setMessages((prev) => prev.map((item, itemIndex) => (itemIndex === index ? { ...item, archived: true } : item)));
    } catch (err) {
      setError(err.message || "Arxivga saqlanmadi");
    }
  }

  async function openListener() {
    setError("");
    setChatOpen(true);
    if (phase !== "searching") setPhase("panel_open");
    if (window.__lingvoAgent?.listen) {
      try { await window.__lingvoAgent.listen(); } catch (err) { setError(err.message || "Mikrofon ochilmadi"); }
      return;
    }
    try {
      if (!voiceRef.current) voiceRef.current = await startVoiceSession((next) => setVoice(next));
      voiceRef.current.listenNow();
    } catch (err) {
      setError(err.message || "Mikrofon ochilmadi");
    }
  }

  function closeListener() {
    if (window.__lingvoAgent?.stop) window.__lingvoAgent.stop();
    voiceRef.current?.stop();
    voiceRef.current = null;
    setVoice(null);
  }

  useEffect(() => {
    const onVoice = (event) => setVoice(event.detail || null);
    const onUi = (event) => {
      const detail = event.detail || {};
      if (detail.action === "range") setRange(detail.range);
      if (detail.action === "zoom") zoomScene(detail.direction);
      if (detail.action === "view") {
        if (detail.view === "globe") beginRetreat();
        if (detail.view === "map") { modeRef.current = "map"; setMode("map"); showView("map"); }
        if (detail.view === "graph") { modeRef.current = "graph"; setMode("graph"); showView("graph"); }
      }
      if (detail.action === "country") {
        if (detail.view === "map") { modeRef.current = "map"; setMode("map"); showView("map"); }
        if (detail.view === "graph") { modeRef.current = "graph"; setMode("graph"); }
        pickCountry(detail.code);
      }
      if (detail.action === "reset") resetRef.current();
      if (detail.action === "doc") {
        const topic = (branches.find((item) => item.code === selected)?.topics || [])[detail.index || 0];
        if (topic) openDocument(topic);
      }
    };
    window.addEventListener("lingvo-voice", onVoice);
    window.addEventListener("lingvo-ui", onUi);
    return () => {
      window.removeEventListener("lingvo-voice", onVoice);
      window.removeEventListener("lingvo-ui", onUi);
    };
  }, [branches, selected]);

  function reset() {
    seqRef.current += 1;
    window.clearTimeout(timerRef.current);
    sessionRef.current = "";
    setPhase("idle");
    showView("globe");
    setMessages([]);
    rememberChat([]);
    setBranches([]);
    setSelected("");
    setAsked([]);
    setMissNote("");
    setOpenTopic(null);
    setDossier(null);
    setAim(null);
    setHoverCountry("");
    setDraft("");
    setBriefFor(null);
    setError("");
  }
  resetRef.current = reset;

  const shifted = chatOpen;
  const lastUser = [...messages].reverse().find((item) => item.role === "user");
  const lastAnswer = [...messages].reverse().find((item) => item.role === "ai" && !item.meta?.is_brief_report && !/mos parcha topilmadi|мос парча топилмади|berilgan ma.lumot yo|берилган ма.лумот йў/i.test(item.text || ""));
  const chipSource = [...messages].reverse().find((item) => item.role === "ai" && item.suggestions?.length);
  const chipCode = asked[0] || mentionedCountries((chipSource?.suggestions || []).map((chip) => chip.query || chip.label || "").join(" "))[0] || "";
  const chipTotal = chipCode
    ? (docs || []).filter((row) => rowCountry(row) === chipCode).length
    : (docs || []).length;
  const taggedCount = sourceTags(lastAnswer?.sources, asked).length;
  const branchCount = branches.reduce((sum, item) => sum + (item.count || item.topics?.length || 0), 0);
  const selectedCode = selected || (asked.length === 1 ? asked[0] : "");
  const selectedStat = selectedCode && counts ? counts[selectedCode] : null;
  const selectedCount = selectedStat ? selectedStat.n : (filtered.length);
  const selectedShare = selectedStat ? selectedStat.pct : (filtered.length ? 100 : 0);
  const selectedTopics = (branches.find((item) => item.code === selectedCode)?.topics || [])
    .slice()
    .sort((a, b) => String(b.created || "").localeCompare(String(a.created || "")));
  const countryNote = selectedCode
    ? (selectedTopics[0] ? localBrief(selectedTopics[0]) : countryName(selectedCode) + " bo‘yicha hozircha tasdiqlangan hujjat yo‘q.")
    : "";
  const census = ["AF", "TJ", "KG", "KZ", "TM", "UZ", "ALL"].map((code) => (code === "ALL" ? countryName("ALL") : code) + " · " + (counts?.[code]?.n || 0)).join(", ");
  const sourceCount = selectedCode ? selectedCount : Math.max(taggedCount, branchCount);
  const countryCount = Math.max(asked.length, branches.length);
  const sourceLine = scriptCyr()
    ? countryCount + " давлат · " + sourceCount + " манба"
    : countryCount + " davlat · " + sourceCount + " manba";
  const corpusSeries = COUNTRIES.map((country) => ({
    code: country.code,
    label: country.name,
    value: counts ? (counts[country.code]?.n || 0) : null,
  }));
  const answerSeries = sourceSeries(lastAnswer?.sources, asked);
  return (
    <main className="exec">
      <header className="exec-top">
        <div className="exec-zone exec-brand">
          <i className="exec-mark" aria-hidden="true" />
          <b>Maxsus AI</b>
        </div>
        <nav className="exec-nav" aria-label="Bo‘limlar">
          {navLabels().map(([href, label]) => <Link key={href} className={"exec-pill" + (href === "/" ? " is-on" : "")} to={href}>{label}</Link>)}
          <div className="exec-more" ref={moreRef}>
            <button type="button" className={"exec-pill" + (moreOpen ? " is-on" : "")} aria-expanded={moreOpen ? "true" : "false"} onClick={() => setMoreOpen((open) => !open)}>Boshqa ▾</button>
            {moreOpen ? (
              <div className="exec-more-menu" role="menu">
                {MORE.map(([href, label]) => <Link key={href} to={href} onClick={() => setMoreOpen(false)}>{label}</Link>)}
              </div>
            ) : null}
          </div>
        </nav>
        <HeaderTools onNew={reset} />
      </header>
      <div className="exec-body">
        <div className={"exec-stage" + (shifted ? " is-shifted" : "") + (shifted && chatWide ? " is-wide-chat" : "") + (mode === "graph" ? " is-network" : "")}>
          <div className="exec-strip">
            <IntakeCharts
              rows={docs ? filtered : null}
              range={range}
              onRange={setRange}
              onPick={(code) => {
                modeRef.current = "map";
                setMode("map");
                if (viewRef.current === "globe" || viewRef.current === "retreat") beginFly();
                else showView("map");
                pickCountry(code);
              }}
            />
          </div>
          <div className="exec-ticks" aria-hidden="true"><i /><i /></div>
          <div className={"exec-hud" + (view === "globe" ? " is-on" : "")} aria-hidden="true"><i /><i /><i /><i /></div>
          {view === "globe" ? <div className="exec-reticle" aria-hidden="true" /> : null}
          <div ref={worldRef} className="exec-world" data-view={view} style={{ transform: `scale(${zoom})` }}>
            <div className="exec-tilt">
            <div className={"exec-map-layer" + (view === "globe" ? " is-hidden" : "") + (view === "fly" ? " is-rising" : "") + (view === "map" || view === "graph" ? " is-open" : "") + (view === "retreat" ? " is-receding" : "")}>
              <CentralAsiaMap
                mode={mode}
                anchorRef={anchorRef}
                counts={counts}
                focus={focus}
                phase={phase}
                branches={branches}
                selected={selected}
                openTopic={openTopic}
                preview={preview}
                asked={asked}
                hover={hoverCountry}
                onHover={setHoverCountry}
                pulse={(view === "map" || view === "graph") && (phase === "panel_open" || (Boolean(selected) && phase !== "searching"))}
                onCountry={pickCountry}
                onClose={() => { setBranches([]); setSelected(""); }}
                onAnalyze={openDocument}
                onOpenTree={() => { modeRef.current = "graph"; setMode("graph"); showView("graph"); }}
                docs={filtered}
                onTopic={pickTopic}
                onTranslate={translateTopic}
                onShowOriginal={(topic) => setOpenTopic((prev) => (prev && prev.key === topic.key ? { ...prev, mode: "original", body: prev.original || topic.text || "" } : prev))}
                catHint={netCat}
                lit={litDocs}
              />
            </div>
            <div className="exec-globe is-live">
              <GlobeCanvas
                motion={view === "fly" ? "approach" : view === "retreat" ? "retreat" : view === "globe" ? "spin" : "hold"}
                focus={focus}
                anchorRef={anchorRef}
                hover={hoverCountry}
                active={selected}
                aim={aim}
                onPick={pickCountry}
                onHover={setHoverCountry}
                zoomRef={globeZoom}
                reveal={borderReveal}
                onFar={() => {
                  if (viewRef.current === "globe" || viewRef.current === "retreat") return;
                  window.clearTimeout(flyTimer.current);
                  setZoom(1);
                  showView("globe");
                }}
                onNear={() => {
                  if (viewRef.current !== "globe") return;
                  setMode("map");
                  showView("map");
                }}
              />
            </div>
            </div>
          </div>
          <div className="exec-scene-dock" role="toolbar" aria-label="Xarita boshqaruvi">
            <div className="exec-seg">
              <button type="button" className={view === "globe" ? "is-on" : ""} onClick={beginRetreat}>Globus</button>
              <button type="button" className={view === "map" && mode === "map" ? "is-on" : ""} onClick={() => { modeRef.current = "map"; setMode("map"); if (viewRef.current === "globe" || viewRef.current === "retreat") beginFly(); else showView("map"); }}>Xarita</button>
              <button type="button" className={view === "graph" || mode === "graph" ? "is-on" : ""} onClick={() => { modeRef.current = "graph"; setMode("graph"); setChatOpen(true); if (phase !== "searching") setPhase("panel_open"); const top = selected || [...COUNTRIES].sort((a, b) => (counts?.[b.code]?.n || 0) - (counts?.[a.code]?.n || 0))[0]?.code; if (top) { if (viewRef.current !== "globe" && viewRef.current !== "retreat" && viewRef.current !== "graph") showView("graph"); pickCountry(top); } else if (viewRef.current === "globe" || viewRef.current === "retreat") beginFly(); else showView("graph"); }}>Tarmoq</button>
            </div>
            <div className="exec-seg">
              <button type="button" aria-label="Kichraytirish" onClick={() => zoomScene(1)}>−</button>
              <button type="button" aria-label="Kattalashtirish" onClick={() => zoomScene(-1)}>+</button>
            </div>
            <button type="button" className="exec-dock-full" onClick={() => setPhase("idle")}>To‘liq ekran</button>
            <button
              type="button"
              className={"exec-agent-launch" + (voice?.on ? " is-on" : "")}
              onClick={openListener}
            >
              <i />AI Agent
            </button>
          </div>
          {voice?.on ? (
            <div className="exec-listener" role="status">
              <button type="button" className="exec-listener-face" aria-label="Darhol tinglash" onClick={() => voiceRef.current?.listenNow()}>
                <AgentFaceAvatar
                  state={voice.face || (voice.phase === "listening" ? "listening" : voice.phase === "speaking" ? "speaking" : voice.phase === "thinking" || voice.phase === "searching" ? "thinking" : "idle")}
                  playbackAnalyser={voice.playbackAnalyser || null}
                  micStream={voice.micStream || null}
                />
              </button>
              <p>{voice.label || "Eshityapman..."}</p>
              <button type="button" className="exec-listener-stop" onClick={closeListener}>Yopish</button>
            </div>
          ) : null}
        </div>
        {missNote ? <p className="exec-miss">{missNote}</p> : null}
        <section className={"exec-dock" + (phase === "searching" || phase === "branching" ? " is-compact" : "")} aria-label="RAG chat">
          <AgentBar onAsk={ask} />
          <div className="exec-live"><i />Tizim faol · {filtered.length} hujjat</div>
          <p className="exec-census" data-live-stats>{census}</p>
          <div className="exec-kpis">
            {kpis.map(([label, value]) => (
              <div key={label}><span>{label}</span><b className="exec-num">{show(value)}</b></div>
            ))}
          </div>
          <form className="exec-ask" onSubmit={(event) => { event.preventDefault(); ask(draft); }}>
            <input
              value={draft}
              placeholder={selectedCode && selectedCode !== "ALL" ? (countryName(selectedCode) + " bo‘yicha savolingizni yozing...") : "Savolingizni yozing..."}
              onChange={(event) => setDraft(event.target.value)}
              aria-label="RAG savol"
            />
            <button type="submit" className="exec-icon" aria-label="Yuborish">↑</button>
            <button type="button" className={"exec-mic" + (voice?.on ? " is-on" : "")} aria-label="Zilola ovozli agent" aria-pressed={voice?.on ? "true" : "false"} onClick={openListener}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M6 11a6 6 0 0 0 12 0M12 17v4" /></svg>
            </button>
          </form>
          <div className="exec-prompts">
            {(selectedCode && selectedCode !== "ALL"
              ? [
                  countryName(selectedCode) + " bo‘yicha umumiy xulosa ber",
                  countryName(selectedCode) + " bo‘yicha so‘nggi muhim xabarlar",
                  countryName(selectedCode) + " manbalari ro‘yxatini ko‘rsat",
                ]
              : PROMPTS
            ).map((text) => <button key={text} type="button" onClick={() => ask(text)}>{text}</button>)}
          </div>
          {error ? <p className="exec-err">{error}</p> : null}
          <div className="exec-voicebar">
            <em>Ovozli agent (Zilola){voice?.label ? " — " + voice.label : ""}</em>
            <button type="button" className="exec-teal" onClick={() => ask(draft)}>AI Agent</button>
          </div>
        </section>
        {!shifted ? (
          <button type="button" className="exec-chat-reopen" onClick={() => { setChatOpen(true); setPhase("panel_open"); }}>« AI Agent</button>
        ) : null}
        <aside className={"exec-panel" + (shifted ? " is-open" : "") + (chatWide ? " is-wide" : "") + (dossier ? " is-dossier" : "")} aria-hidden={shifted ? "false" : "true"} aria-label={dossier ? "Hujjat tahlili" : "AI Agent"}>
          <div className="exec-chat-face">
          <AgentBar onAsk={ask} />
          <header>
            <div>
              {lastUser ? <div className="exec-q">{lastUser.text}</div> : null}
              <p className="exec-source-line">{sourceLine}</p>
            </div>
            <div className="exec-panel-tools">
              <button type="button" title={chatWide ? "Normallashtirish" : "Kengaytirish"} onClick={() => setChatWide((open) => !open)}>{chatWide ? "⇔" : "⤢"}</button>
              <button type="button" title="Yig‘ish" onClick={() => setChatOpen(false)}>»</button>
            </div>
          </header>
          <div className="exec-kpi-grid">
            <div><span>Jami hujjat</span><b>{selectedCount}</b></div>
            <div><span>Faol manba</span><b>{selectedCount}</b></div>
            <div><span>Ulushi</span><b>{selectedShare}%</b></div>
            <div><span>Holat</span><b>{phase === "searching" ? "Qidiruv" : "Tayyor"}</b></div>
          </div>
          {countryNote ? <p className="exec-ai-note">{countryNote.slice(0, 220)}</p> : (lastAnswer?.text && !selectedCode ? <p className="exec-ai-note">{String(lastAnswer.text).slice(0, 220)}</p> : null)}
          <div className="exec-log" ref={logRef}>
            {missNote ? <p className="exec-miss is-inline">{missNote}</p> : null}
            {messages.map((message, index) => (
              <article key={index} className={"exec-msg" + (message.role === "user" ? " is-user" : "")}>
                {message.meta?.is_brief_report ? (
                  <div className="exec-brief">
                    <h3>{stripMd(message.meta.title)}</h3>
                    <BriefBody markdown={message.meta.content_md} />
                    <div className="exec-actions">
                      <button type="button" onClick={() => downloadBrief(message)}>DOCX yuklab olish</button>
                      <button type="button" onClick={() => archiveBrief(index)} disabled={message.archived}>{message.archived ? "Arxivga saqlandi" : "Arxivga saqlash"}</button>
                    </div>
                  </div>
                ) : <p><RichText text={message.text} /></p>}
                {message.role === "ai" && sourceTags(message.sources, asked).length ? (
                  <div className="exec-src">{sourceTags(message.sources, asked).map((tag) => <span key={tag}>{tag}</span>)}</div>
                ) : null}
                {message.role === "ai" && message.suggestions?.length && keepUzbekChips(message.suggestions, chipCode, chipTotal).length ? (
                  <div className="exec-chips">
                    {keepUzbekChips(message.suggestions, chipCode, chipTotal).map((chip, chipIndex) => (
                      <button
                        key={chipIndex}
                        type="button"
                        className={"exec-chip" + (chip.type === "report" ? " is-report" : "")}
                        onClick={() => {
                          if (chip.type === "report") {
                            setBriefFor(index);
                            setBriefStyle("");
                            return;
                          }
                          ask(chip.query || chip.label || "");
                        }}
                      >
                        {chip.label || chip.query}
                      </button>
                    ))}
                  </div>
                ) : null}
                {briefFor === index ? (
                  <div className="exec-styles">
                    {BRIEF_STYLES.map(([id, label]) => (
                      <button key={id} type="button" onClick={() => {
                        setBriefStyle(id);
                        if (id !== "custom") runBrief(index, id, "");
                      }}>{label}</button>
                    ))}
                    {briefStyle === "custom" ? (
                      <form className="exec-custom" onSubmit={(event) => { event.preventDefault(); runBrief(index, "custom", customAsk); }}>
                        <input value={customAsk} onChange={(event) => setCustomAsk(event.target.value)} placeholder="Qanday hisobot kerak?" aria-label="Maxsus so‘rov" />
                        <button type="submit" disabled={busyBrief}>Yuborish</button>
                      </form>
                    ) : null}
                  </div>
                ) : null}
              </article>
            ))}
            {busyBrief ? <p className="exec-err">Gemma hisobot tayyorlanmoqda…</p> : null}
          </div>
          <form className="exec-ask" onSubmit={(event) => { event.preventDefault(); ask(draft); }}>
            <input
              value={draft}
              placeholder={selectedCode && selectedCode !== "ALL" ? (countryName(selectedCode) + " bo‘yicha savolingizni yozing...") : "Savolingizni yozing..."}
              onChange={(event) => setDraft(event.target.value)}
              aria-label="Davomiy savol"
            />
            <button type="submit" className="exec-icon" aria-label="Yuborish">↑</button>
            <button type="button" className={"exec-mic" + (voice?.on ? " is-on" : "")} aria-label="Zilola ovozli agent" onClick={openListener}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M6 11a6 6 0 0 0 12 0M12 17v4" /></svg>
            </button>
          </form>
          {error && shifted ? <p className="exec-err">{error}</p> : null}
          </div>
          {dossier ? (
            <DocumentDossier
              key={dossier.token}
              topic={dossier}
              onBack={() => setDossier(null)}
              onDraft={(query) => {
                setDossier(null);
                if (query) setDraft(query);
              }}
            />
          ) : null}
        </aside>
      </div>
    </main>
  );
}
