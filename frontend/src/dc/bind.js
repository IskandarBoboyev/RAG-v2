import { api } from "../api.js";
import { encodeWav, resample } from "../voice/wav.js";
import { copyHtml, inlineHtml, wrapHtml } from "./reportHtml.js";
import { cutMap, demoSamples, encodeTrack, loadChannel, sourceSamples, timelinePieces, trimPlaybackUrl, zipStore } from "./audioExport.js";

const player = typeof Audio !== "undefined" ? new Audio() : null;
let demoClock = 0;

function playSrc(url) {
  if (!player || !url) return false;
  if (player.src === url && !player.paused) {
    player.pause();
    return false;
  }
  player.src = url;
  player.play().catch(() => {});
  return true;
}

function concatPcm(parts) {
  let n = 0;
  for (const part of parts) n += part.length;
  const out = new Float32Array(n);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

function beginChatMic(logic) {
  stopZilola();
  const audio = { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true };
  let ctx = null;
  let stream = null;
  let proc = null;
  let source = null;
  let closed = false;
  const chunks = [];
  const finish = async (abort) => {
    if (closed) return;
    closed = true;
    logic._micStop = null;
    try { proc?.disconnect(); source?.disconnect(); } catch (err) { /* yozuv tugadi */ }
    stream?.getTracks().forEach((track) => track.stop());
    const sampleRate = ctx?.sampleRate || 48000;
    try { await ctx?.close(); } catch (err) { /* kontekst yopilgan */ }
    if (abort) {
      logic.setState({ listening: false });
      return;
    }
    const pcm = concatPcm(chunks.map((chunk) => resample(chunk, sampleRate, 16000)));
    if (pcm.length < 6400) {
      logic.setState({ listening: false, micNote: "Juda qisqa. Qayta gapiring." });
      return;
    }
    logic.setState({ listening: false, micNote: "Matnga aylantirilmoqda…" });
    const form = new FormData();
    form.append("file", encodeWav(pcm, 16000), "sorov.wav");
    let text = "";
    try {
      const res = await api.transcribe(form);
      text = String(res?.text || "").trim();
    } catch (err) {
      logic.setState({ micNote: "Nutq xizmati javob bermadi." });
      return;
    }
    if (!text) {
      logic.setState({ micNote: "Gap aniqlanmadi. Qayta urinib koʻring." });
      return;
    }
    logic.setState({ micNote: "", draft: text });
    logic.ask(text);
  };
  logic._micStop = (abort) => { finish(!!abort); };
  navigator.mediaDevices.getUserMedia({ audio, video: false }).then(async (next) => {
    if (closed) {
      next.getTracks().forEach((track) => track.stop());
      return;
    }
    stream = next;
    ctx = new AudioContext();
    await ctx.resume();
    if (closed) {
      stream.getTracks().forEach((track) => track.stop());
      try { await ctx.close(); } catch (err) { /* yozuv bekor */ }
      return;
    }
    source = ctx.createMediaStreamSource(stream);
    proc = ctx.createScriptProcessor(4096, 1, 1);
    const mute = ctx.createGain();
    mute.gain.value = 0;
    proc.onaudioprocess = (event) => {
      if (closed) return;
      chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
    };
    source.connect(proc);
    proc.connect(mute);
    mute.connect(ctx.destination);
    logic.setState({ listening: true, micNote: "" });
  }).catch(() => {
    closed = true;
    logic._micStop = null;
    logic.setState({ listening: false, micNote: "Mikrofon ochilmadi." });
  });
}

function downloadUrl(url, name) {
  if (!url) return;
  const a = document.createElement("a");
  a.href = url;
  a.download = name || "audio.wav";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function wavUrl(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
}

function quiet(p) {
  return Promise.resolve(p).catch(() => null);
}

let zilolaAudio = null;
let zilolaCtx = null;

function stopZilola() {
  if (zilolaAudio) {
    zilolaAudio.pause();
    zilolaAudio.src = "";
    zilolaAudio = null;
  }
}

async function playZilola(text) {
  stopZilola();
  const spoken = String(text || "").replace(/\s+/g, " ").replace(/^Javob bilim bazasidagi parchalar asosida yozildi\.?\s*/, "").trim().slice(0, 600);
  if (!spoken) return false;
  if (!zilolaCtx) zilolaCtx = new AudioContext();
  await zilolaCtx.resume();
  const res = await api.speak(spoken);
  if (!res || !res.audio_wav_base64) return false;
  const url = wavUrl(res.audio_wav_base64);
  const audio = new Audio(url);
  zilolaAudio = audio;
  audio.onended = () => { if (zilolaAudio === audio) zilolaAudio = null; };
  try {
    await audio.play();
    return true;
  } catch (err) {
    const raw = await (await fetch(url)).arrayBuffer();
    const buf = await zilolaCtx.decodeAudioData(raw.slice(0));
    const node = zilolaCtx.createBufferSource();
    node.buffer = buf;
    node.connect(zilolaCtx.destination);
    node.start();
    return true;
  }
}

function wireIngest(logic) {
  const orig = logic.renderVals.bind(logic);
  logic.renderVals = function () {
    const v = orig();
    const s = logic.state || {};
    v.ingestBusy = !!s.ingestBusy;
    v.ingestDone = !!s.ingestDone && !s.ingestBusy;
    v.ingestFail = s.ingestFail || "";
    v.pickIngest = (event) => ingestPicked(event, logic);
    return v;
  };
}

async function ingestPicked(event, logic) {
  const input = event.target;
  const file = input.files && input.files[0];
  if (input) input.value = "";
  if (!file) return;
  logic.setState({ ingestBusy: true, ingestDone: false, ingestFail: "" });
  const form = new FormData();
  form.append("file", file);
  form.append("country_code", "ALL");
  try {
    const res = await fetch("/api/v1/rag/ingest", { method: "POST", body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.indexed) throw new Error(typeof data.detail === "string" ? data.detail : "Fayl qoʻshilmadi");
    if (Array.isArray(logic.ITEMS)) {
      logic.ITEMS.unshift({
        id: "up-" + Date.now(),
        t: new Date().toTimeString().slice(0, 5),
        day: "Bugun",
        cc: data.country_code && data.country_code !== "ALL" ? data.country_code : "AF",
        kind: data.kind || "txt",
        lang: "uz",
        st: "ai",
        file: data.file,
        head: data.file,
        sum: "Bilim bazasiga qoʻshildi",
      });
    }
    logic.setState({ ingestBusy: false, ingestDone: true, ingestFail: "", pinnedFile: data.file || file.name, pinnedOn: true });
  } catch (err) {
    logic.setState({ ingestBusy: false, ingestDone: false, ingestFail: err && err.message ? err.message : "Matn ajratilmadi" });
  }
}

export function bindPage(name, logic, ctx) {
  if (name === "Main") {
    const pull = () => {
      const strip = (raw) => String(raw || "").replace(/\*\*([^*\n]+)\*\*/g, "$1").replace(/\*([^*\n]+)\*/g, "$1");
      quiet(api.documents()).then((data) => {
        logic.ITEMS = (data?.items || []).map((d) => ({
          ...d,
          day: d.day || "Bugun",
          file: d.file,
          head: strip(d.head || d.headline || d.title_uz || ""),
          headline: strip(d.headline || ""),
          title_uz: strip(d.title_uz || ""),
          summary: strip(d.summary || d.summary_uz || ""),
          sum: strip(d.sum || d.summary_uz || d.summary || ""),
        }));
        logic.setState({});
      });
      quiet(api.dashboardSummary()).then((data) => {
        if (!data) return;
        const kpi = data.kpi || {};
        const today = kpi.today_received || {};
        const done = kpi.processed_done || {};
        const imp = kpi.important_total || {};
        const seen = kpi.analyst_reviewed || {};
        const unread = Number(data.unread_badge || 0);
        logic.setState({
          kpiToday: today.value || 0,
          kpiTodaySub: today.sub || "",
          kpiDone: done.value || 0,
          kpiDoneSub: done.sub || "",
          kpiImp: imp.value || 0,
          kpiImpSub: imp.sub || "",
          kpiSeen: seen.value || 0,
          kpiSeenSub: seen.sub || "",
          noteCount: unread ? String(unread) : "",
          noteChip: unread ? (unread + " ta yangi") : "Yangi yoʻq",
          noteOn: unread > 0,
          noteLabel: unread ? ("Bildirishnomalar, " + unread + " ta yangi") : "Yangi yoʻq",
          brief: (data.brief || []).map((row) => (typeof row === "string"
            ? strip(row)
            : { ...row, text: strip(row?.text || row?.title || "") })),
          briefAt: data.brief_updated_at ? ("AI · " + data.brief_updated_at) : "AI",
          actions: data.recent_actions || [],
        });
      });
    };
    pull();
    logic._dashTimer = setInterval(pull, 5000);
    wireIngest(logic);
  }

  if (name === "Material") {
    quiet(api.documents()).then((data) => {
      if (!data?.items?.length) return;
      logic.M = data.items;
      const id = ctx.id;
      const hit = id && id !== "demo" ? data.items.find((d) => d.id === id || d.file === id) : null;
      logic.setState(hit ? { sel: hit.id } : {});
    });
    quiet(ctx.id && ctx.id !== "demo" ? api.document(ctx.id) : null);
  }

  if (name === "Analyst") {
    const numeric = (value) => {
      const raw = String(value || "");
      return raw.indexOf("in-") === 0 ? raw.slice(3) : raw;
    };
    logic.openDoc = async (id) => {
      const key = numeric(id);
      if (!key) return;
      logic.setState({ busy: "ochilmoqda", err: "" });
      try {
        const doc = await api.documentDetail(key);
        window.history.replaceState(null, "", "/analyst?id=" + encodeURIComponent(key));
        const translated = doc.translated_text || doc.translation_text || "";
        logic.setState({
          docId: String(doc.id),
          doc,
          fullText: doc.full_text || "",
          translated,
          note: doc.analyst_note || "",
          busy: String(translated).trim() ? "" : "tarjima",
          err: "",
          saveNote: String(translated).trim() ? "" : "Автоматик таржима қилинмоқда...",
        });
        requestAnimationFrame(() => {
          document.querySelectorAll("[data-pane]").forEach((pane) => { pane.scrollTop = 0; });
        });
        if (!String(translated).trim()) {
          if (String(doc.full_text || "").trim()) await logic.translateDoc();
          else logic.setState({ busy: "", saveNote: "", err: "Tarjima uchun matn yo‘q" });
        }
      } catch (err) {
        logic.setState({ busy: "", err: err && err.message ? err.message : "Hujjat ochilmadi" });
      }
    };
    logic.saveDoc = async () => {
      const id = logic.state.docId;
      if (!id) return;
      logic.setState({ busy: "saqlanmoqda", err: "", saveNote: "" });
      try {
        const saved = await api.updateDocument(id, {
          full_text: logic.state.fullText || "",
          translated_text: logic.state.translated || "",
          analyst_note: logic.state.note || "",
        });
        const count = saved.rag_chunks_count || 0;
        logic.setState({
          busy: "",
          saveNote: saved.reindexed ? ("Saqlandi · RAG yangilandi (" + count + " bo‘lak)") : "Saqlandi",
          doc: saved.document || logic.state.doc,
        });
      } catch (err) {
        logic.setState({ busy: "", err: err && err.message ? err.message : "Saqlanmadi" });
      }
    };
    logic.markDoc = async () => {
      const id = logic.state.docId;
      const doc = logic.state.doc;
      if (!id || !doc) return;
      const next = !doc.analyst_important;
      try {
        await api.flag(id, next);
        logic.setState({ doc: { ...doc, analyst_important: next } });
      } catch (err) {
        logic.setState({ err: err && err.message ? err.message : "Muhimlik saqlanmadi" });
      }
    };
    logic.reviewDoc = async () => {
      const id = logic.state.docId;
      const doc = logic.state.doc;
      if (!id || !doc) return;
      try {
        const saved = await api.toggleReview(id, !doc.analyst_reviewed);
        logic.setState({ doc: { ...doc, analyst_reviewed: !!saved.analyst_reviewed } });
      } catch (err) {
        logic.setState({ err: err && err.message ? err.message : "Holat saqlanmadi" });
      }
    };
    logic.translateDoc = async () => {
      const id = logic.state.docId;
      if (!id) return;
      logic.setState({ busy: "tarjima", err: "", saveNote: "" });
      try {
        const saved = await api.retranslateDocument(id);
        logic.setState({
          busy: "",
          translated: saved.translated_text || "",
          saveNote: "Tarjima saqlandi · RAG yangilandi (" + (saved.rag_chunks_count || 0) + " bo‘lak)",
        });
      } catch (err) {
        logic.setState({ busy: "", err: err && err.message ? err.message : "Tarjima olinmadi" });
      }
    };
    logic.boot = async () => {
      try {
        const data = await api.documents();
        logic.items = data?.items || [];
        const wanted = numeric(new URLSearchParams(window.location.search).get("id") || "");
        const first = logic.items[0] ? numeric(logic.items[0].id) : "";
        logic.setState({ empty: logic.items.length === 0, err: "" });
        if (wanted) await logic.openDoc(wanted);
        else if (first) await logic.openDoc(first);
      } catch (err) {
        logic.setState({ err: err && err.message ? err.message : "Ro‘yxat yuklanmadi", empty: true });
      }
    };
  }

  if (name === "RagChat") {
    const isServerId = (id) => /^[0-9a-f]{32}$/.test(String(id || ""));
    const chatWhen = (iso) => {
      const t = Date.parse(iso || "");
      if (!t) return "hozir";
      const d = new Date(t);
      return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    };
    const chatDay = (iso) => {
      const t = Date.parse(iso || "");
      if (!t) return 0;
      const start = new Date();
      start.setHours(0, 0, 0, 0);
      if (t >= start.getTime()) return 0;
      if (t >= start.getTime() - 86400000) return 1;
      return 6;
    };
    const mapChat = (row) => ({
      id: row.id,
      title: row.title || "Yangi chat",
      proj: null,
      day: chatDay(row.updated_at || row.created_at),
      when: chatWhen(row.updated_at || row.created_at),
      pinned: false,
      msgs: [],
    });
    const aiTurn = (paragraphs, sources, suggestions, meta) => ({
      role: "ai",
      paras: paragraphs && paragraphs.length ? paragraphs : [["Javob yo‘q"]],
      sources: sources || {},
      suggestions: Array.isArray(suggestions) ? suggestions : [],
      meta: meta || {},
    });
    const pinnedFromUrl = new URLSearchParams(window.location.search).get("file") || "";
    logic.catalog = [];
    logic.setState({ chats: [], active: null, projects: [], pinnedFile: pinnedFromUrl, kbDocs: 0, kbChunks: 0 });
    logic.openSession = async function (id) {
      let data = null;
      try { data = await api.chatSession(id); } catch (err) { return; }
      const msgs = (data.messages || []).map((m) => {
        if (m.role === "user") return { role: "user", text: m.text || "" };
        const sources = m.sources || {};
        const ids = Object.keys(sources).map((key) => Number(key)).filter((n) => !Number.isNaN(n));
        return { role: "ai", paras: [[m.text || "", ...ids]], sources, suggestions: m.suggestions || [], meta: m.meta || {} };
      });
      const s = this.state || {};
      const chats = (s.chats || []).some((c) => c.id === id)
        ? s.chats.map((c) => (c.id === id ? { ...c, title: data.title || c.title, msgs } : c))
        : [{ id, title: data.title || "Yangi chat", proj: null, day: 0, when: "hozir", pinned: false, msgs }].concat(s.chats || []);
      this.setState({ chats, active: id, proj: null, src: null, menu: null, chatMenu: false, pinnedFile: data.pinned_file || s.pinnedFile || "" });
    };
    logic.removeChat = async function (id) {
      try { await api.deleteChat(id); } catch (err) { /* ro‘yxatdan ham tushadi */ }
      const s = this.state || {};
      this.setState({
        chats: (s.chats || []).filter((c) => c.id !== id),
        active: s.active === id ? null : s.active,
        menu: null,
        chatMenu: false,
      });
    };
    logic.exportChat = async function (id) {
      if (!isServerId(id)) return;
      try { await api.exportChatDocx(id); } catch (err) { /* yuklab olish ochilmadi */ }
    };
    logic.acceptVoice = function (payload) {
      const q = String(payload?.query || "").trim();
      if (!q || !Array.isArray(payload.paragraphs)) return;
      const s = this.state || {};
      const sid = payload.session_id || (isServerId(s.active) ? s.active : "");
      const user = { role: "user", text: q };
      const ai = aiTurn(payload.paragraphs, payload.sources, payload.suggestions);
      let chats = s.chats || [];
      if (!sid || !chats.some((c) => c.id === sid)) {
        const id = sid || ("c" + Date.now());
        const title = q.split(/\s+/).slice(0, 7).join(" ").replace(/[?.!,]$/, "");
        chats = [{ id, title, proj: null, day: 0, when: "hozir", pinned: false, msgs: [user, ai] }].concat(chats);
        this.setState({ chats, active: id, thinking: null, draft: "" });
      } else {
        chats = chats.map((c) => (c.id === sid ? { ...c, msgs: (c.msgs || []).concat([user, ai]) } : c));
        this.setState({ chats, active: sid, thinking: null, draft: "" });
      }
      if (payload.kb_stats) this.setState({ kbDocs: payload.kb_stats.indexed_docs || 0, kbChunks: payload.kb_stats.total_chunks || 0 });
      if (this.scrollEnd) this.scrollEnd();
    };
    window.__lingvoChat = {
      context: () => {
        const s = logic.state || {};
        const proj = ((s.chats || []).find((c) => c.id === s.active) || {}).proj || s.proj;
        const project = (s.projects || []).find((p) => p.id === proj);
        const files = project ? (project.files || []).filter((name) => typeof name === "string" && name) : [];
        return {
          scope: s.scope || "all",
          files,
          pinnedFile: s.pinnedFile || "",
          sessionId: isServerId(s.active) ? s.active : "",
        };
      },
      accept: (payload) => logic.acceptVoice(payload),
      stopMic: () => { if (logic._micStop) logic._micStop(true); stopZilola(); },
    };
    logic.bootChats = async () => {
      try {
        const [list, stats, docs] = await Promise.all([api.chats(), api.ragStats(), api.documents()]);
        logic.catalog = (docs?.items || []).map((row) => ({
          id: String(row.id || "").replace(/^in-/, ""),
          file: row.file || "",
          cc: row.cc || "",
        })).filter((row) => row.file);
        const kb = stats?.kb_stats || {};
        const saved = (list?.items || []).map(mapChat);
        const open = logic.state || {};
        const kept = (open.chats || []).filter((c) => !isServerId(c.id) && (c.msgs || []).length);
        const live = new Map(saved.map((c) => [c.id, c]));
        (open.chats || []).forEach((c) => {
          if (live.has(c.id) && (c.msgs || []).length) live.set(c.id, { ...live.get(c.id), msgs: c.msgs });
        });
        logic.setState({
          chats: kept.concat([...live.values()]),
          projects: open.projects || [],
          kbDocs: kb.indexed_docs || 0,
          kbChunks: kb.total_chunks || 0,
          pinnedFile: open.pinnedFile || pinnedFromUrl,
        });
      } catch (err) { /* ro‘yxat keyinroq ochiladi */ }
    };
    logic.bootChats();
    wireIngest(logic);
    const origVals = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = origVals();
      if (Array.isArray(v.msgs)) {
        v.msgs = v.msgs.map((m) => {
          if (typeof m.listen !== "function") return m;
          const text = (m.paras || []).map((p) => (p.parts || []).filter((x) => x.isT).map((x) => x.t).join("")).join(" ");
          const fn = m.listen;
          return {
            ...m,
            listen: () => {
              if (logic._micStop) logic._micStop(true);
              if (m.listenOn === "true") {
                stopZilola();
                fn();
                return;
              }
              fn();
              playZilola(text);
            },
          };
        });
      }
      v.spRead = () => {
        const sp = logic.SRC && logic.SRC[logic.state.src];
        playZilola(sp && (sp.uz || sp.orig));
      };
      const snap = logic.state || {};
      v.micNote = snap.micNote || "";
      v.pinnedFile = snap.pinnedFile || "";
      v.pinnedOn = !!snap.pinnedFile;
      v.clearPin = () => logic.setState({ pinnedFile: "", att: [] });
      v.pickIngest = (event) => ingestPicked(event, logic);
      if (snap.thinking) v.thinkText = "Javob yozilmoqda…";
      v.toggleMic = () => {
        if (logic._micStop) {
          logic._micStop();
          return;
        }
        beginChatMic(logic);
      };
      return v;
    };
    const unmount = logic.componentWillUnmount?.bind(logic);
    logic.componentWillUnmount = function () {
      if (this._micStop) this._micStop(true);
      if (unmount) unmount();
    };
    logic.ask = function (text) {
      const s = this.state;
      const q = String(text || "").trim();
      if (!q || s.thinking || this._askLock) return;
      this._askLock = true;
      let chats = s.chats;
      let id = s.active;
      if (!id) {
        this.seq = (this.seq || 0) + 1;
        id = "c" + Date.now() + "-" + this.seq;
        const title = q.split(/\s+/).slice(0, 7).join(" ").replace(/[?.!,]$/, "");
        chats = [{ id, title, proj: s.proj, day: 0, when: "hozir", pinned: false, msgs: [] }].concat(chats);
      }
      chats = chats.map((c) => (c.id === id ? {
        ...c,
        msgs: (c.msgs || []).map((m) => (m.role === "ai" ? { ...m, suggestions: [] } : m)).concat([{ role: "user", text: q }]),
      } : c));
      const proj = (s.chats.find((c) => c.id === id) || {}).proj || s.proj;
      const project = (s.projects || []).find((p) => p.id === proj);
      const pinned = s.pinnedFile ? [s.pinnedFile] : [];
      const projectFiles = project ? (project.files || []).filter((item) => typeof item === "string" && item) : [];
      const files = pinned.length ? pinned : (s.scope === "proj" ? projectFiles : []);
      const prior = ((s.chats || []).find((c) => c.id === id) || { msgs: [] }).msgs.filter((m) => m.role === "user").map((m) => m.text).slice(-3);
      this.setState({ chats, active: id, proj: null, draft: "", att: [], thinking: { id, step: 1 }, menu: null, chatMenu: false });
      if (this.scrollEnd) this.scrollEnd();
      const token = (this._askSeq = (this._askSeq || 0) + 1);
      const place = (ai, sid, kb) => {
        this._askLock = false;
        if (this._askSeq !== token) return;
        const nextId = sid || id;
        this.setState({
          thinking: null,
          active: nextId,
          kbDocs: kb ? (kb.indexed_docs || 0) : this.state.kbDocs,
          kbChunks: kb ? (kb.total_chunks || 0) : this.state.kbChunks,
          chats: this.state.chats.map((c) => (c.id === id ? { ...c, id: nextId, msgs: c.msgs.concat([ai]) } : c)),
        });
        if (this.scrollEnd) this.scrollEnd();
      };
      quiet(api.chat({
        query: q,
        scope: files.length ? "all" : s.scope,
        project: proj,
        files,
        source_filter: files[0] || "",
        history: prior,
        session_id: isServerId(id) ? id : "",
      })).then((res) => {
        if (this._askSeq !== token) return;
        if (!res || !res.paragraphs) {
          place(aiTurn([["Javob olinmadi. Qayta urinib ko‘ring."]], {}), "", null);
          return;
        }
        place(aiTurn(res.paragraphs, res.sources, res.suggestions), res.session_id, res.kb_stats);
      });
    };
    logic.openBrief = function (item) {
      const s = this.state || {};
      const chats = (s.chats || []).map((c) => (c.id !== s.active ? c : {
        ...c,
        msgs: (c.msgs || []).map((m) => (m.role === "user" ? m : { ...m, suggestions: [] })),
      }));
      this.setState({
        chats,
        briefOn: true,
        briefBusy: false,
        briefTopic: item.topic || "",
        briefIds: item.document_ids || [],
        briefCustom: "",
      });
    };
    logic.runBrief = function (style, custom) {
      const s = this.state || {};
      if (s.briefBusy) return;
      const id = s.active;
      this.setState({ briefBusy: true });
      quiet(api.chatBriefReport({
        session_id: isServerId(id) ? id : "",
        topic: s.briefTopic || "",
        document_ids: s.briefIds || [],
        style,
        custom_instruction: custom || "",
      })).then((res) => {
        if (!res || !res.content_md) {
          this.setState({ briefBusy: false });
          return;
        }
        const ai = aiTurn([[res.content_md]], {}, [], { is_brief_report: true, title: res.title, content_md: res.content_md, document_ids: s.briefIds || [] });
        const nextId = res.session_id || id;
        this.setState({
          briefBusy: false,
          briefOn: false,
          active: nextId || id,
          chats: (this.state.chats || []).map((c) => (c.id === id ? { ...c, id: nextId || id, msgs: (c.msgs || []).concat([ai]) } : c)),
        });
        if (this.scrollEnd) this.scrollEnd();
      });
    };
    logic.downloadBrief = function (message) {
      const meta = (message && message.meta) || {};
      const markdown = meta.content_md || "";
      if (!markdown) return;
      quiet(api.exportReport({ format: "docx", content_md: markdown, title: meta.title || "Hisobot" }));
    };
    logic.archiveBrief = function (chatId, index) {
      const s = this.state || {};
      const chat = (s.chats || []).find((c) => c.id === chatId);
      const message = chat && chat.msgs && chat.msgs[index];
      const meta = (message && message.meta) || {};
      if (!meta.content_md || message.archived) return;
      quiet(api.saveReportFromChat({
        title: meta.title || "Chatdan qisqacha hisobot",
        content_md: meta.content_md,
        country_code: "ALL",
        doc_count: (meta.document_ids || []).length,
      })).then((res) => {
        if (!res || !res.report_id) return;
        this.setState({
          chats: (this.state.chats || []).map((c) => (c.id !== chatId ? c : {
            ...c,
            msgs: c.msgs.map((m, i) => (i === index ? { ...m, archived: true } : m)),
          })),
        });
      });
    };
    const regen = logic.regen.bind(logic);
    logic.regen = function () {
      const s = this.state;
      const C = s.chats.find((c) => c.id === s.active);
      const lastUser = C && [...C.msgs].reverse().find((m) => m.role === "user");
      if (lastUser) this.ask(lastUser.text);
      else regen();
    };
  }

  if (name === "Reports") {
    const TEMPLATES = [
      ["daily", "Kunlik hisobot"],
      ["executive", "Rahbariyat brifingi"],
      ["country", "Davlat boʻyicha maʼlumotnoma"],
    ];
    const PERIODS = [
      ["today", "Bugun"],
      ["week", "Hafta"],
      ["month", "Oy"],
      ["quarter", "Chorak"],
    ];
    const COUNTRIES = [["KZ", "Qozogʻiston"], ["KG", "Qirgʻiziston"], ["TJ", "Tojikiston"], ["TM", "Turkmaniston"], ["AF", "Afgʻoniston"]];
    const sectionText = (report, key) => ((report?.sections || []).find((item) => item.key === key) || {}).text || "";
    logic.boot = async function () {
      try {
        const data = await api.reports();
        this.setState({ archive: data?.items || [], err: "" });
      } catch (err) {
        this.setState({ err: err?.message || "Arxiv yuklanmadi" });
      }
    };
    logic.openReport = async function (id) {
      try {
        const row = await api.report(id);
        this.setState({
          reportId: row.id,
          title: row.title || "Hisobot",
          md: row.content_md || "",
          html: row.content_html || "",
          summary: "",
          risk: "",
          rec: "",
          sources: [],
          docCount: row.doc_count || 0,
          empty: !(row.content_md || row.content_html),
          err: "",
        });
      } catch (err) {
        this.setState({ err: err?.message || "Hisobot ochilmadi" });
      }
    };
    logic.removeReport = async function (id) {
      try {
        await api.deleteReport(id);
      } catch (err) {
        this.setState({ err: err?.message || "Oʻchirilmadi" });
        return;
      }
      const archive = (this.state.archive || []).filter((item) => item.id !== id);
      const clear = this.state.reportId === id;
      this.setState({
        archive,
        reportId: clear ? null : this.state.reportId,
        md: clear ? "" : this.state.md,
        html: clear ? "" : this.state.html,
        title: clear ? "" : this.state.title,
        empty: clear ? true : this.state.empty,
      });
    };
    logic.regen = async function () {
      const s = this.state || {};
      const selected = Object.keys(s.cs || {}).filter((key) => s.cs[key]);
      this.setState({ busy: true, err: "" });
      try {
        const res = await api.generateReport({
          template: s.template || "daily",
          period: s.period || "week",
          countries: selected.length >= 5 ? [] : selected,
          topics: [],
        });
        const archive = [{ id: res.report_id, title: res.title, template: res.template, period: res.period, doc_count: (res.counts || {}).docs || 0, created_at: res.generated_at }].concat(s.archive || []);
        this.setState({
          busy: false,
          reportId: res.report_id,
          title: res.title || "Hisobot",
          md: res.content_md || "",
          html: res.content_html || "",
          summary: sectionText(res, "sum"),
          risk: sectionText(res, "risk"),
          rec: sectionText(res, "rec"),
          sources: res.sources || [],
          docCount: (res.counts || {}).docs || 0,
          empty: !((res.counts || {}).docs),
          archive,
          err: "",
        });
      } catch (err) {
        this.setState({ busy: false, err: err?.message || "Hisobot olinmadi" });
      }
    };
    logic.exportDocument = function (format) {
      const s = this.state || {};
      if (!s.reportId && !s.md && !s.html) {
        this.setState({ err: "Avval hisobot tayyorlang" });
        return Promise.resolve();
      }
      return api.exportReport({
        format,
        report_id: s.reportId || null,
        html: s.html || "",
        content_md: s.md || "",
        title: s.title || "Hisobot",
      }).catch((err) => {
        this.setState({ err: err?.message || "Eksport boʻlmadi" });
        throw err;
      });
    };
    logic.copyReport = async function () {
      const text = String(this.state.md || this.state.summary || "").trim();
      if (!text) {
        this.setState({ err: "Nusxa uchun matn yoʻq" });
        return;
      }
      try {
        await navigator.clipboard.writeText(text);
        this.setState({ note: "Nusxalandi", err: "" });
      } catch (err) {
        this.setState({ err: "Nusxa olinmadi" });
      }
    };
    const orig = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = orig();
      v.templates = TEMPLATES.map(([id, label]) => ({ id, label, pressed: (logic.state.template || "daily") === id ? "true" : "false", pick: () => logic.setState({ template: id }) }));
      v.periods = PERIODS.map(([id, label]) => ({ id, label, pressed: (logic.state.period || "week") === id ? "true" : "false", pick: () => logic.setState({ period: id }) }));
      v.countries = COUNTRIES.map(([id, label]) => ({ id, label, pressed: (logic.state.cs || {})[id] ? "true" : "false", pick: () => {
        const cs = { ...(logic.state.cs || {}) };
        cs[id] = !cs[id];
        logic.setState({ cs });
      } }));
      v.generate = () => logic.regen();
      v.openReport = (id) => logic.openReport(id);
      v.removeReport = (id) => logic.removeReport(id);
      v.copyReport = () => logic.copyReport();
      v.downloadPdf = () => logic.exportDocument("PDF");
      v.downloadReport = () => logic.exportDocument(logic.state.format || "DOCX (Word)");
      return v;
    };
  }

  if (name === "Glossary") {
    const paint = (items) => logic.setState({ items: items || [], err: "" });
    logic.boot = () => {
      api.glossary().then((data) => paint(data?.items || [])).catch((err) => logic.setState({ err: err?.message || "Glossariy yuklanmadi", items: [] }));
    };
    logic.saveTerm = () => {
      const ed = logic.state.ed || {};
      const body = {
        source_term: ed.source_term || "",
        target_term: ed.target_term || "",
        lang_pair: ed.lang_pair || "uz-ru",
        domain: ed.domain || "Umumiy",
        status: ed.status || "approved",
      };
      const req = ed.id ? api.patchGlossary(ed.id, body) : api.saveGlossary(body);
      req.then(() => api.glossary()).then((data) => {
        logic.setState({ items: data?.items || [], ed: null, note: "Saqlandi", err: "" });
      }).catch((err) => logic.setState({ err: err?.message || "Saqlanmadi" }));
    };
    logic.removeTerm = (id) => {
      api.deleteGlossary(id).then(() => api.glossary()).then((data) => {
        logic.setState({ items: data?.items || [], note: "Oʻchirildi", err: "" });
      }).catch((err) => logic.setState({ err: err?.message || "Oʻchirilmadi" }));
    };
    logic.exportTerms = () => {
      api.exportGlossary().catch((err) => logic.setState({ err: err?.message || "Eksport boʻlmadi" }));
    };
    logic.importCsv = (event) => {
      const file = event && event.target && event.target.files && event.target.files[0];
      if (event && event.target) event.target.value = "";
      if (!file) return;
      const form = new FormData();
      form.append("file", file, file.name);
      api.importGlossary(form).then((data) => {
        logic.setState({ items: data?.items || [], note: (data?.imported || 0) + " ta atama import qilindi", err: "" });
      }).catch((err) => logic.setState({ err: err?.message || "Import boʻlmadi" }));
    };
  }

  if (name === "Denoise") {
    const orig = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = orig();
      const s = logic.state;
      v.fileName = s.fileName || "Radio_efir_intervyu_19-11.mp3";
      v.fileMeta = s.fileMeta || "12:40 · 44,1 kHz · oʻzbek tili";
      v.jobNote = s.jobNote || "Avtomatik tozalash yoqilgan";
      v.seekWave = (sec) => {
        logic.setState({ waveCur: sec });
        if (player && Number.isFinite(sec)) {
          try { player.currentTime = sec; } catch (err) { /* ijro hali boshlanmagan */ }
        }
      };
      if (player && !player.__wave) {
        player.__wave = true;
        player.addEventListener("timeupdate", () => {
          try {
            if (!logic.state) return;
            const cur = player.currentTime || 0;
            const on = !player.paused;
            if (logic.__playTarget === "trim") logic.setState({ trimCur: cur, trimPlay: on });
            else logic.setState({ waveCur: cur, waveOn: on });
          } catch (err) { /* sahifa yopilgan */ }
        });
        player.addEventListener("ended", () => {
          try {
            if (!logic.state) return;
            if (logic.__playTarget === "trim") logic.setState({ trimPlay: false, trimCur: 0 });
            else logic.setState({ waveOn: false, waveCur: 0 });
          } catch (err) { /* sahifa yopilgan */ }
        });
      }
      const audioUrl = () => {
        const now = logic.state;
        if (now.waveMode === "orig") return now.origUrl || "";
        return now.cleanUrl || now.origUrl || "";
      };
      v.toggleMain = () => {
        const url = audioUrl();
        if (!url) {
          if (demoClock) {
            clearInterval(demoClock);
            demoClock = 0;
            logic.setState({ waveOn: false });
            return;
          }
          const total = logic.state.durSec || 760;
          logic.setState({ waveOn: true });
          demoClock = setInterval(() => {
            const cur = (logic.state.waveCur || 0) + 0.2;
            if (cur >= total) {
              clearInterval(demoClock);
              demoClock = 0;
              logic.setState({ waveCur: 0, waveOn: false });
            } else logic.setState({ waveCur: cur, waveOn: true });
          }, 200);
          return;
        }
        if (demoClock) {
          clearInterval(demoClock);
          demoClock = 0;
        }
        logic.__playTarget = "main";
        const playing = playSrc(url);
        logic.setState({ waveOn: playing, trimPlay: false, jobNote: playing && !logic.state.cleanUrl && logic.state.waveMode !== "orig" ? "Server 3 ulanmagan — asl audio ijro etilmoqda" : logic.state.jobNote });
      };
      const pickLayer = (mode, ab) => () => {
        const now = logic.state;
        const was = !!(player && !player.paused);
        const at = player && Number.isFinite(player.currentTime) ? player.currentTime : (now.waveCur || 0);
        logic.setState({ waveMode: mode, ab });
        const next = mode === "orig" ? now.origUrl : (now.cleanUrl || now.origUrl);
        if (was && next && player) {
          const keep = player.src;
          player.src = next;
          if (player.src !== keep) {
            try { player.currentTime = at; } catch (err) { /* yangi manba hali tayyor emas */ }
          }
          player.play().catch(() => {});
        }
      };
      v.pickOrig = pickLayer("orig", "orig");
      v.pickClean = pickLayer("clean", "clean");
      v.pickHybrid = pickLayer("hybrid", "clean");
      const saveBlob = (blob, name) => {
        const href = URL.createObjectURL(blob);
        downloadUrl(href, name);
        setTimeout(() => URL.revokeObjectURL(href), 8000);
      };
      const rateOf = () => {
        const n = Number(logic.state.expRate);
        return n === 8000 || n === 44100 ? n : 16000;
      };
      const typeOf = () => {
        const t = logic.state.expType;
        return t === "mp3" || t === "flac" ? t : "wav";
      };
      const rateTag = (rate) => (rate === 44100 ? "44.1kHz" : (rate / 1000) + "kHz");
      const buildTrack = async (kind) => {
        const now = logic.state;
        const url = kind === "orig" ? now.origUrl : (now.cleanUrl || now.origUrl);
        if (!url) {
          const demo = demoSamples(kind);
          return { ...encodeTrack(demo.channel, demo.rate, rateOf(), typeOf()), sample: true };
        }
        const loaded = await loadChannel(url);
        const pieces = timelinePieces({ ...now, durSec: loaded.dur || now.durSec });
        const channel = sourceSamples(kind, loaded.ch, loaded.rate, pieces);
        return { ...encodeTrack(channel, loaded.rate, rateOf(), typeOf()), sample: false };
      };
      const exportNamed = async (kind, label) => {
        if (logic.__exporting) return;
        logic.__exporting = true;
        logic.setState({ exportNote: "Tayyorlanmoqda…" });
        try {
          const made = await buildTrack(kind);
          const base = (logic.state.fileName || "audio").replace(/\.[^.]+$/, "");
          const name = base + "-" + label + "-" + rateTag(rateOf()) + "." + made.ext;
          saveBlob(made.blob, name);
          const extra = made.sample ? "Namuna, 16 s. Toʻliq yozuv uchun audio yuklang." : "";
          logic.setState({ exportNote: "Yuklab olindi · " + name + (made.note || extra ? " · " + [made.note, extra].filter(Boolean).join(" ") : "") });
        } catch (err) {
          logic.setState({ exportNote: "Yuklab olinmadi" });
        } finally {
          logic.__exporting = false;
        }
      };
      v.dlClean = () => exportNamed(logic.state.waveMode === "orig" ? "orig" : "clean", logic.state.waveMode === "orig" ? "asl" : "toza");
      v.dlTrim = () => exportNamed("trim", "qisqa");
      v.dlMap = () => {
        const now = logic.state;
        const pieces = now.origUrl || now.cleanUrl ? timelinePieces(now) : demoSamples("trim").pieces;
        const blob = new Blob([JSON.stringify(cutMap(pieces), null, 2)], { type: "application/json" });
        const base = (now.fileName || "audio").replace(/\.[^.]+$/, "");
        saveBlob(blob, base + "-kesish.json");
        logic.setState({ exportNote: "Kesish xaritasi yuklab olindi" });
      };
      v.dlZip = async () => {
        if (logic.__exporting) return;
        logic.__exporting = true;
        logic.setState({ exportNote: "Arxiv tayyorlanmoqda…" });
        try {
          const clean = await buildTrack(logic.state.cleanUrl ? "clean" : "orig");
          const trim = await buildTrack("trim");
          const pieces = (logic.state.origUrl || logic.state.cleanUrl) ? timelinePieces(logic.state) : demoSamples("trim").pieces;
          const tag = rateTag(rateOf());
          const files = [
            { name: "toza-" + tag + "." + clean.ext, data: new Uint8Array(await clean.blob.arrayBuffer()) },
            { name: "qisqa-" + tag + "." + trim.ext, data: new Uint8Array(await trim.blob.arrayBuffer()) },
            { name: "kesish.json", data: new TextEncoder().encode(JSON.stringify(cutMap(pieces), null, 2)) },
          ];
          const base = (logic.state.fileName || "audio").replace(/\.[^.]+$/, "");
          saveBlob(zipStore(files), base + "-tozalangan.zip");
          logic.setState({ exportNote: "Arxiv yuklab olindi · " + base + "-tozalangan.zip" + (clean.note ? " · " + clean.note : "") });
        } catch (err) {
          logic.setState({ exportNote: "Arxiv yigʻilmadi" });
        } finally {
          logic.__exporting = false;
        }
      };
      const source = s.cleanUrl || s.origUrl || "";
      if (source && logic.__trimFor !== source && !logic.__trimBusy) {
        logic.__trimBusy = true;
        trimPlaybackUrl(source, s).then((made) => {
          if (logic.__trimPrev && logic.__trimPrev !== made.url) URL.revokeObjectURL(logic.__trimPrev);
          logic.__trimFor = source;
          logic.__trimPrev = made.url;
          logic.setState({ trimSrc: made.url, trimDur: made.duration });
        }).catch(() => { logic.__trimFor = ""; }).finally(() => { logic.__trimBusy = false; });
      }
      v.seekTrim = (sec) => {
        logic.setState({ trimCur: sec });
        if (player && logic.__playTarget === "trim" && Number.isFinite(sec)) {
          try { player.currentTime = sec; } catch (err) { /* ijro hali boshlanmagan */ }
        }
      };
      v.toggleTrim = async () => {
        if (demoClock) {
          clearInterval(demoClock);
          demoClock = 0;
        }
        if (logic.state.trimPlay) {
          if (player && logic.__playTarget === "trim" && !player.paused) player.pause();
          logic.setState({ trimPlay: false });
          return;
        }
        if (player && !player.paused) player.pause();
        logic.__playTarget = "trim";
        logic.setState({ waveOn: false, trimPlay: true });
        let url = logic.state.trimSrc || "";
        const file = logic.state.cleanUrl || logic.state.origUrl || "";
        if (!url && file) {
          try {
            const made = await trimPlaybackUrl(file, logic.state);
            if (logic.__trimPrev && logic.__trimPrev !== made.url) URL.revokeObjectURL(logic.__trimPrev);
            logic.__trimFor = file;
            logic.__trimPrev = made.url;
            url = made.url;
            logic.setState({ trimSrc: made.url, trimDur: made.duration, trimPlay: true });
          } catch (err) {
            url = "";
          }
        }
        if (!url) {
          const total = logic.state.trimDur || 532;
          demoClock = setInterval(() => {
            const cur = (logic.state.trimCur || 0) + 0.2;
            if (cur >= total) {
              clearInterval(demoClock);
              demoClock = 0;
              logic.setState({ trimCur: 0, trimPlay: false });
            } else logic.setState({ trimCur: cur, trimPlay: true });
          }, 200);
          return;
        }
        logic.setState({ trimPlay: playSrc(url) });
      };
      if (typeof v.saveDs === "function") {
        const fn = v.saveDs;
        v.saveDs = () => {
          fn();
          quiet(api.saveDataset({ name: logic.state.dsName || logic.state.ds, format: logic.state.fmt, model: "standart-v9" }));
        };
      }
      return v;
    };
  }

  if (name === "Admin") {
    const applyFolders = (items) => {
      if (!items) return;
      const kbAuto = {};
      items.forEach((item) => {
        kbAuto[item.country_code] = !!item.auto_enabled;
      });
      logic.setState({ kbRemote: items, kbAuto });
    };
    let browseToken = 0;
    const loadBrowse = (path, hostOverride) => {
      const token = ++browseToken;
      const chosen = String(path || "");
      const host = hostOverride !== undefined ? hostOverride : (logic.state.kbHost || "");
      logic.setState({ kbBrowsePath: chosen, kbHost: host });
      api.browseFolders(chosen, host).then((data) => {
        if (token !== browseToken) return;
        logic.setState({
          kbBrowsePath: data.path || chosen,
          kbBrowseParent: data.parent || "",
          kbDirItems: data.dirs || [],
        });
      }).catch((err) => {
        if (token !== browseToken) return;
        const detail = (err && (err.detail || err.message)) || "Papka ochilmadi";
        logic.setState({ kbDirItems: [], kbMsg: detail, kbMsgInk: "#B91C1C" });
      });
    };
    const storedPath = (path) => {
      const host = logic.state.kbHost || "";
      const clean = path.startsWith("/") ? path : "/" + path;
      if (host.startsWith("net:")) return "net://" + host.slice(4) + clean;
      if (host.startsWith("ssh:")) return "ssh://" + host.slice(4) + clean;
      return path;
    };
    const typedPath = () => {
      const input = document.querySelector('div[role="dialog"][aria-label="Papka tanlash"] input');
      const typed = input && input.value ? input.value.trim() : "";
      return typed || String(logic.state.kbBrowsePath || "").trim();
    };
    const pullUsers = () => api.adminUsers().then((data) => logic.setState({ adminUsers: data?.users || [] }));
    const pullRoles = () => api.roles().then((data) => logic.setState({ roleNames: data?.roles || [], roleCaps: data?.capabilities || [], grants: data?.grants || {} }));
    const pullAudit = () => api.audit("?limit=100").then((data) => logic.setState({ auditItems: data?.items || [] }));
    const pullKpi = () => Promise.all([api.ragStats(), api.dashboardSummary()]).then(([stats, dash]) => {
      const sub = (dash && dash.kpi && dash.kpi.today_received && dash.kpi.today_received.sub) || "";
      const failSub = (dash && dash.kpi && dash.kpi.processed_done && dash.kpi.processed_done.sub) || "";
      const totalMatch = /jami\s+(\d+)/.exec(sub);
      const failMatch = /(\d+)\s+xato/.exec(failSub);
      const kb = stats && stats.kb_stats ? stats.kb_stats : {};
      logic.setState({
        kbKpi: {
          total: totalMatch ? Number(totalMatch[1]) : 0,
          indexed: Number(kb.indexed_docs || 0),
          chunks: Number(kb.total_chunks || 0),
          failed: failMatch ? Number(failMatch[1]) : 0,
        },
      });
    }).catch(() => {});
    logic.boot = () => { pullUsers(); pullRoles(); pullAudit(); pullKpi(); };
    logic.saveUser = () => {
      const s = logic.state;
      api.createUser({ username: s.userName || "", full_name: s.userFull || "", role: s.userRole || "Tahlilchi", active: true }).then((data) => {
        logic.setState({ adminUsers: data?.users || [], userOpen: false, userName: "", userFull: "", note: "" , kbMsg: "Foydalanuvchi qoʻshildi", kbMsgInk: "#15803D" });
      }).catch((err) => logic.setState({ kbMsg: err?.message || "Foydalanuvchi saqlanmadi", kbMsgInk: "#B91C1C" }));
    };
    logic.removeUser = (id) => {
      api.deleteUser(id).then((data) => logic.setState({ adminUsers: data?.users || [] })).catch((err) => logic.setState({ kbMsg: err?.message || "Oʻchirilmadi", kbMsgInk: "#B91C1C" }));
    };
    logic.toggleRole = (role, cap) => {
      const grants = JSON.parse(JSON.stringify(logic.state.grants || {}));
      grants[role] = grants[role] || {};
      grants[role][cap] = !grants[role][cap];
      logic.setState({ grants });
      api.saveRoles({ grants }).then((data) => logic.setState({ roleNames: data?.roles || [], roleCaps: data?.capabilities || [], grants: data?.grants || grants })).catch((err) => logic.setState({ kbMsg: err?.message || "Rol saqlanmadi", kbMsgInk: "#B91C1C" }));
    };
    logic.addFolder = () => {
      const s = logic.state;
      api.createFolder({ code: s.newCode || "", path: s.newPath || "", auto_enabled: s.newAuto !== false, classification: "xizmat_uchun" }).then((data) => {
        applyFolders(data?.items);
        logic.setState({ newCode: "", newPath: "", kbMsg: "Papka qoʻshildi", kbMsgInk: "#15803D" });
      }).catch((err) => logic.setState({ kbMsg: err?.message || "Papka qoʻshilmadi", kbMsgInk: "#B91C1C" }));
    };
    logic.removeFolder = (code) => {
      api.deleteFolder(code).then((data) => {
        applyFolders(data?.items);
        logic.setState({ kbMsg: code + " papkasi oʻchirildi", kbMsgInk: "#0F172A" });
      }).catch((err) => logic.setState({ kbMsg: err?.message || "Oʻchirilmadi", kbMsgInk: "#B91C1C" }));
    };
    logic.downloadBackup = () => {
      api.backupDb().then(() => pullAudit()).catch((err) => logic.setState({ kbMsg: err?.message || "Zaxira olinmadi", kbMsgInk: "#B91C1C" }));
    };
    logic.restoreBackup = (event) => {
      const file = event && event.target && event.target.files && event.target.files[0];
      if (event && event.target) event.target.value = "";
      if (!file) return;
      const form = new FormData();
      form.append("file", file, file.name);
      api.restoreDb(form).then((data) => {
        logic.setState({ kbMsg: "Baza tiklandi. Zaxira: " + (data?.backup_saved || ""), kbMsgInk: "#15803D" });
        logic.boot();
        quiet(api.folders()).then((rows) => applyFolders(rows?.items));
      }).catch((err) => logic.setState({ kbMsg: err?.message || "Tiklash boʻlmadi", kbMsgInk: "#B91C1C" }));
    };
    quiet(api.folders()).then((data) => applyFolders(data?.items));
    const kinds = { pdf: ["PDF", "#B91C1C"], docx: ["DOCX", "#1D4ED8"], jpg: ["JPG", "#D97706"], jpeg: ["JPG", "#D97706"], png: ["PNG", "#D97706"], txt: ["TXT", "#475569"], xlsx: ["XLSX", "#047857"], mp3: ["MP3", "#6D28D9"], wav: ["WAV", "#6D28D9"], mp4: ["MP4", "#6D28D9"] };
    const take = (list) => {
      const counts = {};
      const files = [];
      Array.from(list || []).forEach((file) => {
        const rel = file.webkitRelativePath || file.name;
        const base = rel.split("/").pop() || "";
        if (!base || base.startsWith(".") || /^(thumbs\.db|desktop\.ini)$/i.test(base)) return;
        const ext = (base.split(".").pop() || "").toLowerCase();
        if (!kinds[ext]) return;
        files.push(file);
        const kind = kinds[ext][0];
        counts[kind] = counts[kind] || { n: 0, dot: kinds[ext][1], kind };
        counts[kind].n += 1;
      });
      logic._uploadFiles = files;
      const chips = Object.values(counts);
      logic.setState({
        kbReady: files.length > 0,
        kbChips: chips,
        kbSummary: files.length ? files.length + " ta fayl · " + chips.map((chip) => chip.n + " " + chip.kind).join(" · ") : "Qoʻllab-quvvatlanadigan fayl topilmadi",
        kbDrag: false,
      });
    };
    logic._takeUploads = take;
    const pollBatch = (id) => {
      clearTimeout(logic._batchTimer);
      const tick = () => {
        api.batch(id).then((data) => {
          const total = data.total || 0;
          const fin = (data.done || 0) + (data.failed || 0) + (data.skipped || 0);
          const pct = total ? Math.min(100, Math.round((fin / total) * 100)) : 0;
          logic.setState({
            kbBatchOn: true,
            kbPct: pct + "%",
            kbDoneN: String(data.done || 0),
            kbSkipN: String(data.skipped || 0),
            kbFailN: String(data.failed || 0),
            kbNowFile: data.current_file || "—",
            kbBatchLive: data.status !== "done",
          });
          if (data.status !== "done") logic._batchTimer = setTimeout(tick, 700);
        }).catch(() => {});
      };
      tick();
    };
    const orig = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = orig();
      if (Array.isArray(logic.state.adminUsers)) v.users = logic.state.adminUsers.map((user) => ({ ...user, remove: () => logic.removeUser(user.id) }));
      v.kbCountries = (v.kbCountries || []).map((row) => ({
        ...row,
        toggle: () => {
          const next = !row.on;
          api.patchFolder(row.code, { auto_enabled: next }).then((data) => {
            if (data?.items) applyFolders(data.items);
          }).catch(() => {
            logic.setState({ kbMsg: "Avto saqlanmadi. Administrator sifatida kiring.", kbMsgInk: "#B91C1C" });
          });
        },
        pickServer: () => {
          logic.setState({ kbBrowseCode: row.code, kbPickMode: "server", kbMsg: "", kbBrowsePath: row.path || "/" });
          loadBrowse(row.path || "/");
        },
        pickComputer: () => {
          const host = "net:" + (window.location.hostname || "127.0.0.1");
          logic.setState({
            kbBrowseCode: row.code,
            kbPickMode: "server",
            kbCountry: row.code,
            kbHost: host,
            kbBrowsePath: "/mnt/lexar-data",
            kbMsg: "Shu kompyuter. Papkani tanlab saqlang.",
            kbMsgInk: "#1E3A5F",
          });
          loadBrowse("/mnt/lexar-data", host);
        },
        openBrowse: () => {
          logic.setState({ kbBrowseCode: row.code, kbPickMode: "server", kbMsg: "" });
          loadBrowse(row.path || "/");
        },
        scan: () => {
          api.scanFolder(row.code).then((data) => {
            if (data?.items) applyFolders(data.items);
            const found = data && typeof data.found === "number" ? data.found : 0;
            const added = data && typeof data.ingested === "number" ? data.ingested : 0;
            const have = data && typeof data.already_indexed === "number" ? data.already_indexed : 0;
            logic.setState({ kbMsg: "Topildi: " + found + ", Yangi qoʻshildi: " + added + ", Bazada mavjud: " + have, kbMsgInk: "#0F172A" });
          }).catch(() => logic.setState({ kbMsg: "Skaner ishlamadi", kbMsgInk: "#B91C1C" }));
        },
        remove: () => logic.removeFolder(row.code),
      }));
      v.kbDirs = (logic.state.kbDirItems || []).map((dir) => ({
        name: dir.name,
        open: () => {
          logic.setState({ kbBrowsePath: dir.path, kbMsg: "Tanlandi: " + dir.path, kbMsgInk: "#1E3A5F" });
          loadBrowse(dir.path);
        },
      }));
      const mode = logic.state.kbPickMode || "server";
      v.kbServerMode = mode !== "computer";
      v.kbComputerMode = mode === "computer";
      v.kbModeServer = () => logic.setState({ kbPickMode: "server" });
      v.kbModeComputer = () => logic.setState({ kbPickMode: "computer" });
      v.setKbBrowsePath = (event) => logic.setState({ kbBrowsePath: event.target.value });
      v.typeKbBrowsePath = (event) => logic.setState({ kbBrowsePath: event.target.value });
      v.kbBrowseOpen = () => loadBrowse(logic.state.kbBrowsePath || "/");
      v.kbUseServer = () => {
        logic.setState({ kbHost: "", kbBrowsePath: "/home/admin1", kbMsg: "Lingvo serverining o‘z diski.", kbMsgInk: "#1E3A5F" });
        loadBrowse("/home/admin1", "");
      };
      v.kbUseHere = () => {
        const host = "net:" + (window.location.hostname || "127.0.0.1");
        logic.setState({ kbHost: host, kbBrowsePath: "/mnt/lexar-data", kbMsg: "Shu kompyuter: " + window.location.hostname, kbMsgInk: "#1E3A5F" });
        loadBrowse("/mnt/lexar-data", host);
      };
      v.kbUseSsh = () => {
        const typed = window.prompt("user@server, masalan admin1@192.168.1.47", "admin1@192.168.1.47");
        if (!typed) return;
        const host = "ssh:" + typed.trim();
        logic.setState({ kbHost: host, kbBrowsePath: "/", kbMsg: "SSH: " + typed.trim(), kbMsgInk: "#1E3A5F" });
        loadBrowse("/", host);
      };
      v.kbRootMnt = () => loadBrowse("/mnt");
      v.kbRootHome = () => loadBrowse(logic.state.kbHost ? "/home" : "/home/admin1");
      v.kbRootLexar = () => loadBrowse("/mnt/lexar-data");
      v.kbPickLocal = () => {
        const raw = logic.state.kbCountry || "AF";
        const code = raw === "ALL" || raw === "AUTO_FROM_SUBFOLDER" ? "AF" : raw;
        const host = "net:" + (window.location.hostname || "127.0.0.1");
        logic.setState({
          kbBrowseCode: code,
          kbPickMode: "server",
          kbCountry: code,
          kbHost: host,
          kbBrowsePath: "/mnt/lexar-data",
          kbMsg: "Shu kompyuterdagi papkani tanlang va saqlang.",
          kbMsgInk: "#1E3A5F",
        });
        loadBrowse("/mnt/lexar-data", host);
      };
      v.kbPickComputer = () => v.kbPickLocal();
      v.kbComputerPick = (event) => {
        const files = event && event.target && event.target.files;
        const code = logic.state.kbBrowseCode || logic.state.kbCountry || "AF";
        if (event && event.target) event.target.value = "";
        if (!files || !files.length) {
          logic.setState({ kbMsg: "Tanlangan papkada fayl ko‘rinmadi. Kuzatish uchun ro‘yxatdan yo‘lni saqlang.", kbMsgInk: "#1E3A5F" });
          return;
        }
        const form = new FormData();
        Array.from(files).forEach((file) => {
          form.append("files", file, file.name);
          form.append("relative_paths", file.webkitRelativePath || file.name);
        });
        form.append("country_code", code);
        form.append("classification", logic.state.kbLvl || "xizmat_uchun");
        form.append("topic", logic.state.kbTopic || "");
        const folder = (files[0].webkitRelativePath || "").split("/")[0] || "papka";
        logic.setState({ kbBusy: true, kbMsg: "Bir martalik yuklash (kuzatilmaydi): " + folder, kbMsgInk: "#1E3A5F" });
        api.uploadBatch(form).then((data) => {
          logic.setState({ kbBusy: false, kbBrowseCode: "", kbPickMode: "server", kbMsg: code + ": " + folder + " bir marta yuklandi, kuzatilmaydi", kbMsgInk: "#15803D" });
          if (data && data.batch_id) pollBatch(data.batch_id);
        }).catch(() => {
          logic.setState({ kbBusy: false, kbMsg: "Kompyuter papkasi yuklanmadi", kbMsgInk: "#B91C1C" });
        });
      };
      v.kbBrowseUp = () => {
        if (logic.state.kbBrowseParent) loadBrowse(logic.state.kbBrowseParent);
      };
      v.kbBrowseChoose = () => {
        const code = logic.state.kbBrowseCode;
        const path = typedPath();
        if (!code || !path) return;
        logic.setState({ kbBrowsePath: path });
        api.patchFolder(code, { folder_path: storedPath(path), create_if_missing: true }).then((saved) => {
          const items = saved?.items || [];
          const item = items.find((row) => row.country_code === code) || saved?.item;
          if (!item || !item.folder_path) {
            logic.setState({ kbMsg: "Papka saqlanmadi", kbMsgInk: "#B91C1C" });
            return;
          }
          applyFolders(items);
          logic.setState({ kbBrowseCode: "", kbDirItems: [], kbBrowsePath: item.folder_path, kbMsg: code + " papkasi saqlandi: " + item.folder_path, kbMsgInk: "#15803D" });
        }).catch((err) => {
          const status = err && err.status ? err.status + " " : "";
          let detail = (err && (err.detail || err.message)) || "Saqlanmadi";
          if (/papka emas|topilmadi/i.test(String(detail)) && path.startsWith("/mnt/lexar-data")) {
            detail += ". Bu papka shu kompyuterda bor, lekin Lingvo serveri (192.168.1.47) da /mnt/lexar-data ulanmagan. Server ko‘radigan yo‘lni tanlang, masalan /home/admin1.";
          }
          logic.setState({ kbMsg: status + detail, kbMsgInk: "#B91C1C" });
        });
      };
      v.kbBrowseClose = () => logic.setState({ kbBrowseCode: "", kbDirItems: [] });
      v.kbFiles = (event) => {
        const files = event && event.target && event.target.files;
        take(files);
        if (event && event.target) event.target.value = "";
      };
      v.kbOpen = () => {
        if ((logic.state.kbMode || "file") === "folder") {
          v.kbPickLocal();
          return;
        }
        const input = document.querySelector("label.dropzone input[type=file]");
        if (input) input.click();
      };
      v.kbDrop = (event) => {
        if (event && event.preventDefault) event.preventDefault();
        const files = event && event.dataTransfer && event.dataTransfer.files;
        if (logic._takeUploads && files) logic._takeUploads(files);
        else logic.setState({ kbDrag: false });
      };
      v.kbUpload = () => {
        if (logic.state.kbBusy) return;
        const country = logic.state.kbCountry || "AF";
        const classification = logic.state.kbLvl || "xizmat_uchun";
        const topic = logic.state.kbTopic || "";
        const fail = () => logic.setState({ kbBusy: false, kbMsg: "Yuklanmadi. Administrator sifatida kiring.", kbMsgInk: "#B91C1C" });
        const start = (data) => {
          logic._uploadFiles = [];
          logic.setState({ kbBusy: false, kbReady: false, kbSummary: "", kbChips: [], kbBatchOn: true, kbBatchLive: true, kbPct: "0%" });
          if (data && data.batch_id) pollBatch(data.batch_id);
        };
        logic.setState({ kbBusy: true, kbMsg: "" });
        if ((logic.state.kbMode || "file") === "server") {
          api.archiveImport({
            folder_path: logic.state.kbServerPath,
            country_code: country,
            classification,
            topic,
            recursive: logic.state.kbRecursive !== false,
          }).then(start).catch(fail);
          return;
        }
        const form = new FormData();
        (logic._uploadFiles || []).forEach((file) => {
          form.append("files", file, file.name);
          form.append("relative_paths", file.webkitRelativePath || file.name);
        });
        form.append("country_code", country);
        form.append("classification", classification);
        form.append("topic", topic);
        api.uploadBatch(form).then(start).catch(fail);
      };
      v.headAct = () => {
        if (logic.state.tab === "kb") v.kbOpen();
        else logic.setState({ userOpen: true, tab: "users" });
      };
      v.saveUser = () => logic.saveUser();
      v.downloadBackup = () => logic.downloadBackup();
      v.restoreBackup = (event) => logic.restoreBackup(event);
      v.addFolder = () => logic.addFolder();
      v.openAudit = () => {
        logic.setState({ tab: "audit" });
        api.audit("?limit=100").then((data) => logic.setState({ auditItems: data?.items || [] }));
      };
      return v;
    };
  }

  if (name === "Settings") {
    const keys = ["lang", "theme", "font", "voice", "pedal", "translate_lang", "speed", "notify_file", "notify_task", "notify_note", "notify_long", "notify_source"];
    const appearance = () => (typeof window !== "undefined" ? window.__lingvoAppearance : null);
    const saved = appearance()?.read?.();
    if (saved) {
      logic.setState({ lang: saved.lang, font: saved.fontSize, font_family: saved.fontFamily });
    }
    logic.persist = (patch) => {
      const next = { ...(logic.state || {}), ...patch };
      logic.setState(patch);
      const body = {};
      keys.forEach((key) => { if (next[key] != null) body[key] = next[key]; });
      appearance()?.applyFromSettings?.(next);
      quiet(api.saveSettings(body));
    };
    quiet(api.settings()).then((data) => {
      const local = appearance()?.read?.();
      const patch = {};
      if (data) keys.forEach((key) => { if (data[key] != null) patch[key] = data[key]; });
      if (local?.hasLang) patch.lang = local.lang;
      if (local?.hasFont) patch.font = local.fontSize;
      patch.font_family = local?.fontFamily || logic.state.font_family || "inter";
      if (Object.keys(patch).length) {
        logic.setState(patch);
        appearance()?.applyFromSettings?.({ ...(logic.state || {}), ...patch });
      }
    });
  }

  if (name === "Inbox") {
    const apply = (data) => {
      logic.analytics = data || {};
      logic.setState({ analytics: data || {}, monErr: "" });
    };
    logic.loadAnalytics = async function () {
      try {
        apply(await api.monitoring());
      } catch (err) {
        this.setState({ monErr: err?.message || "Monitoring yuklanmadi" });
      }
    };
    logic.loadAnalytics();
  }

  if (name === "OCR") quiet(api.ocr());
  if (name === "AIStudio") {
    window.__studioLogic = logic;
    if (new URLSearchParams(window.location.search).get("digest") === "1" || sessionStorage.getItem("lingvo.digestOpen") === "1") {
      sessionStorage.removeItem("lingvo.digestOpen");
      try {
        const saved = JSON.parse(sessionStorage.getItem("lingvo.digest") || "null");
        if (saved && (saved.full_text || saved.summary)) {
          logic.setState({
            liveLines: [{ t: 0, end: 1, who: saved.category || "Dayjest", tr: saved.full_text || saved.summary, uz: saved.summary || "" }],
            fullTranscript: saved.full_text || saved.summary || "",
            fileName: saved.file || "",
            tab: "tx",
            txNote: saved.headline || "Dayjest",
            mediaDur: 1,
          });
        }
      } catch (err) { /* saqlangan dayjest o‘qilmadi */ }
    }
    const run = (action) => {
      const text = String(logic.state.fullTranscript || "").trim();
      if (!text) {
        logic.setState({ studioErr: "Avval transkripsiya tugasin" });
        return;
      }
      const form = new FormData();
      form.append("action", action);
      form.append("text", text);
      logic.setState({ studioBusy: true, studioErr: "", tab: action === "translate" ? "tr" : action === "report" ? "rep" : "sum" });
      api.studio(form).then((res) => {
        logic.setState({ studioBusy: false, studioOut: res?.text || "", studioErr: res?.text ? "" : "Javob boʻsh" });
      }).catch((err) => {
        logic.setState({ studioBusy: false, studioErr: err?.message || "AI javob bermadi" });
      });
    };
    const orig = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = orig();
      const copyKind = (kind) => {
        const text = kind === "out" ? String(logic.state.studioOut || "") : String(logic.state.fullTranscript || "");
        if (!text.trim()) {
          logic.setState({ studioErr: "Nusxa uchun matn yoʻq" });
          return;
        }
        const mark = () => {
          logic.setState({ copied: kind, studioErr: "" });
          clearTimeout(logic._copyTimer);
          logic._copyTimer = setTimeout(() => logic.setState({ copied: "" }), 2000);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(mark).catch(() => logic.setState({ studioErr: "Nusxa olinmadi" }));
          return;
        }
        logic.setState({ studioErr: "Nusxa olinmadi" });
      };
      v.goSum = () => run("summary");
      v.goTr = () => run("translate");
      v.goRep = () => run("report");
      v.genRep = () => run("report");
      v.sendTask = () => run("task");
      v.copyTx = () => copyKind("tx");
      v.copyOut = () => copyKind("out");
      v.copiedTx = logic.state.copied === "tx";
      v.copiedOut = logic.state.copied === "out";
      v.kbNote = logic.state.kbNote || "";
      v.reportLang = logic.state.reportLang || "uz";
      v.setReportLang = (event) => {
        const value = String(event && event.target ? event.target.value : event || "uz");
        const next = value === "original" || value === "bilingual" ? value : "uz";
        logic.setState({ reportLang: next });
      };
      v.exportStudio = (event) => {
        const format = String(event.target.value || "").toLowerCase();
        event.target.value = "";
        if (format !== "docx" && format !== "txt" && format !== "md") return;
        const transcript = String(logic.state.fullTranscript || "").trim();
        const result = String(logic.state.studioOut || logic.state.summaryUz || "").trim();
        const translated = String(logic.state.translatedText || "").trim();
        const reportLang = String(logic.state.reportLang || document.getElementById("studio-report-lang")?.value || "uz");
        if (!transcript && !result && !translated) {
          logic.setState({ studioErr: "Eksport uchun matn yoʻq" });
          return;
        }
        logic.setState({ studioErr: "", reportLang });
        if (format === "md" || format === "txt") {
          const parts = ["# " + (logic.state.titleUz || logic.state.fileName || "AI Studio"), ""];
          if (reportLang === "original") {
            parts.push("## Asl tilida", transcript || result || translated);
          } else if (reportLang === "bilingual") {
            parts.push("## O‘zbekcha", result || translated, "", "## Asl tilida", transcript);
          } else {
            parts.push("## Xulosa", result || translated, "", "## Tarjima", translated, "", "## Transkripsiya", transcript);
          }
          const body = parts.join("\n");
          const blob = new Blob([body], { type: "text/plain;charset=utf-8" });
          const link = document.createElement("a");
          link.href = URL.createObjectURL(blob);
          link.download = format === "md" ? "ai-studio.md" : "ai-studio.txt";
          link.click();
          URL.revokeObjectURL(link.href);
          return;
        }
        api.studioExport({
          format,
          title: logic.state.fileName || "AI Studio",
          transcript,
          result,
          translated_text: translated,
          report_lang: reportLang,
        }).catch((err) => logic.setState({ studioErr: err?.message || "Eksport boʻlmadi" }));
      };
      v.saveKb = () => {
        const transcript = String(logic.state.fullTranscript || "").trim();
        const summary = String(logic.state.studioOut || "").trim();
        if (!transcript && !summary && !String(logic.state.translatedText || "").trim()) {
          logic.setState({ studioErr: "Bazaga qoʻshish uchun matn yoʻq" });
          return;
        }
        logic.setState({ studioErr: "", kbNote: "" });
        api.studioSaveKb({
          title: logic.state.titleUz || logic.state.fileName || "AI Studio",
          title_uz: logic.state.titleUz || "",
          summary_uz: logic.state.summaryUz || summary,
          country_code: logic.state.countryCode || "ALL",
          transcript,
          translated_text: logic.state.translatedText || "",
          summary: logic.state.summaryUz || summary,
        }).then((res) => {
          const n = res && res.rag_chunks_count != null ? res.rag_chunks_count : 0;
          logic.setState({ kbNote: "Bazaga qoʻshildi (" + n + " boʻlak)", studioErr: "" });
        }).catch((err) => logic.setState({ studioErr: err?.message || "Bazaga qoʻshilmadi" }));
      };
      logic.saveKb = v.saveKb;
      v.saveRep = () => {
        const text = logic.state.studioOut || "";
        if (!text) {
          logic.setState({ studioErr: "Avval hisobot tayyorlang" });
          return;
        }
        api.studioSave({ title: "AI Studio", text }).then(() => {
          logic.setState({ repSaved: true, studioErr: "" });
        }).catch((err) => logic.setState({ studioErr: err?.message || "Saqlanmadi" }));
      };
      return v;
    };
    logic.exportDocument = function (format) {
      const node = this.rep;
      const html = node && node.innerText && node.innerText.trim()
        ? node.innerHTML
        : "<p>" + String(this.state.studioOut || "").replace(/</g, "") + "</p>";
      if (!String(html).replace(/<[^>]+>/g, "").trim()) {
        this.setState({ studioErr: "Eksport uchun matn yoʻq" });
        return Promise.reject(new Error("Eksport uchun matn yoʻq"));
      }
      return api.exportReport(format, html, "AI Studio", "");
    };
  }

  if (name !== "Login" && typeof logic.renderVals === "function") {
    const origNotes = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = origNotes() || {};
      const s = this.state || {};
      v.noteCount = s.noteCount || "";
      v.noteChip = s.noteChip || "Yangi yoʻq";
      v.noteOn = !!s.noteOn;
      v.noteOff = !s.noteOn;
      v.noteLabel = s.noteLabel || "Yangi yoʻq";
      v.notes = Array.isArray(s.notes) ? s.notes : [];
      v.notesEmpty = v.notes.length === 0;
      return v;
    };
  }
  if (name !== "Login" && name !== "Main") {
    const pullNotes = () => {
      quiet(api.dashboardSummary()).then((data) => {
        if (!data) return;
        const unread = Number(data.unread_badge || 0);
        const actions = Array.isArray(data.recent_actions) ? data.recent_actions : [];
        logic.setState({
          noteCount: unread ? String(unread) : "",
          noteChip: unread ? (unread + " ta yangi") : "Yangi yoʻq",
          noteOn: unread > 0,
          noteLabel: unread ? ("Bildirishnomalar, " + unread + " ta yangi") : "Yangi yoʻq",
          notes: actions.slice(0, 6).map((row) => ({
            title: row.what || row.file_name || "Harakat",
            meta: [row.t, row.detail || row.who || ""].filter(Boolean).join(" · "),
          })),
        });
      });
    };
    pullNotes();
    const noteTimer = setInterval(pullNotes, 15000);
    const dropNotes = logic.componentWillUnmount?.bind(logic);
    logic.componentWillUnmount = function () {
      clearInterval(noteTimer);
      if (dropNotes) dropNotes();
    };
  }
}
