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
      quiet(api.documents()).then((data) => {
        logic.ITEMS = (data?.items || []).map((d) => ({
          ...d,
          day: d.day || "Bugun",
          file: d.file,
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
          brief: data.brief || [],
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
        logic.setState({
          docId: String(doc.id),
          doc,
          fullText: doc.full_text || "",
          translated: doc.translated_text || "",
          note: doc.analyst_note || "",
          busy: "",
          err: "",
          saveNote: "",
        });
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
    const aiTurn = (paragraphs, sources) => ({ role: "ai", paras: paragraphs && paragraphs.length ? paragraphs : [["Javob yo‘q"]], sources: sources || {} });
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
        return { role: "ai", paras: [[m.text || "", ...ids]], sources };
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
      const ai = aiTurn(payload.paragraphs, payload.sources);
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
      if (!q || s.thinking) return;
      let chats = s.chats;
      let id = s.active;
      if (!id) {
        this.seq = (this.seq || 0) + 1;
        id = "c" + Date.now() + "-" + this.seq;
        const title = q.split(/\s+/).slice(0, 7).join(" ").replace(/[?.!,]$/, "");
        chats = [{ id, title, proj: s.proj, day: 0, when: "hozir", pinned: false, msgs: [] }].concat(chats);
      }
      chats = chats.map((c) => (c.id === id ? { ...c, msgs: c.msgs.concat([{ role: "user", text: q }]) } : c));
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
        place(aiTurn(res.paragraphs, res.sources), res.session_id, res.kb_stats);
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
    const PERIODS = ["today", "week", "month", "quarter"];
    const TOPICS = ["Suv resurslari", "Chegara va tranzit", "Energetika", "Ikki tomonlama savdo", "Mintaqaviy xavfsizlik", "Siyosiy mojarolar va inqirozlar", "Ikki tomonlama munosabatlar"];
    const GRIF = { m: "MAXFIY · FAQAT XIZMAT FOYDALANISHI UCHUN", x: "XIZMAT FOYDALANISHI UCHUN", o: "" };
    const grifOf = () => GRIF[logic.state?.grif] || "";
    const inPeriod = (iso, period) => {
      const stamp = Date.parse(iso || "");
      if (!stamp) return true;
      if (period === "today") {
        const start = new Date();
        start.setHours(0, 0, 0, 0);
        return stamp >= start.getTime();
      }
      const days = { week: 7, month: 30, quarter: 92 }[period] || 7;
      return Date.now() - stamp <= days * 86400000;
    };
    logic.captureDraft = function () {
      if (!this.ed) return;
      const text = this.ed.innerText || "";
      const html = inlineHtml(this.ed);
      const words = (text.match(/\S+/g) || []).length;
      const rest = (this.state.versions || []).filter((v) => v.label !== "AI qoralamasi");
      const versions = [{ v: 1, label: "AI qoralamasi", when: this.now(), words, text, html }].concat(rest.map((v, i) => ({ ...v, v: i + 2 })));
      this.base = text;
      this.setState({ versions, cmpV: 1, savedAt: this.now() });
    };
    logic.regen = function () {
      const s = this.state || {};
      const selected = Object.keys(s.cs || {}).filter((k) => s.cs[k]);
      const topics = Object.keys(s.ts || {}).filter((k) => s.ts[k]).map((k) => TOPICS[Number(k)]).filter(Boolean);
      let versions = s.versions || [];
      if ((s.edited || s.editing) && this.ed) {
        const text = this.ed.innerText || "";
        versions = versions.concat([{ v: versions.length + 1, label: "Qayta tayyorlashdan oldin", when: this.now(), words: (text.match(/\S+/g) || []).length, text, html: inlineHtml(this.ed) }]);
      }
      this._hold = "";
      this.frozen = null;
      this.setState({ reportDemo: false, exportErr: "", versions, gen: true });
      const token = (this._rep = (this._rep || 0) + 1);
      return api.generateReport({
        template: s.tpl,
        period: PERIODS[s.period] || "today",
        countries: selected.length >= 5 ? [] : selected,
        topics,
        sources: s.src || {},
      }).then((res) => {
        if (this._rep !== token) return;
        this.frozen = null;
        this.setState({ report: res, reportDemo: false, edited: false, editing: false, docMounted: false, freshCount: 0 }, () => {
          this.setState({ docMounted: true });
          setTimeout(() => this.captureDraft(), 80);
        });
      }).catch((err) => {
        if (this._rep !== token) return;
        this.setState({ report: null, reportDemo: true, exportErr: "Hisobot olinmadi: " + (err?.message || "server javob bermadi") });
      });
    };
    logic.copyWhole = async function () {
      if (!this.ed) return;
      const ok = await copyHtml(wrapHtml(inlineHtml(this.ed), this.live?.title, grifOf()), this.ed.innerText || "");
      this.setState({ note: ok ? "Hisobot nusxalandi" : "Nusxalab boʻlmadi", exportErr: ok ? "" : "Nusxalab boʻlmadi" });
    };
    logic.copyVersion = async function () {
      const item = (this.state.versions || []).find((v) => v.v === this.state.cmpV);
      if (!item?.html) {
        this.setState({ exportErr: "Bu versiyada asl matn saqlanmagan" });
        return;
      }
      const ok = await copyHtml(wrapHtml(item.html, this.live?.title, grifOf()), item.text || "");
      this.setState({ note: ok ? "Versiya nusxalandi" : "Nusxalab boʻlmadi", exportErr: ok ? "" : "Nusxalab boʻlmadi" });
    };
    logic.exportDocument = function (format) {
      if (!this.ed) return Promise.reject(new Error("Hisobot ochilmagan"));
      return api.exportReport(format, inlineHtml(this.ed), this.live?.title || "Hisobot", grifOf()).catch((err) => {
        this.setState({ exportErr: err?.message || "Eksport boʻlmadi" });
        throw err;
      });
    };
    logic.exportVersion = function () {
      const item = (this.state.versions || []).find((v) => v.v === this.state.cmpV);
      if (!item?.html) {
        this.setState({ exportErr: "Bu versiyada asl matn saqlanmagan" });
        return Promise.resolve();
      }
      return api.exportReport("DOCX (Word)", item.html, this.live?.title || "Hisobot", grifOf()).catch((err) => {
        this.setState({ exportErr: err?.message || "Eksport boʻlmadi" });
      });
    };
    logic.restoreVersion = function () {
      const item = (this.state.versions || []).find((v) => v.v === this.state.cmpV);
      if (!item?.html) {
        this.setState({ exportErr: "Bu versiyada asl matn saqlanmagan" });
        return;
      }
      this._hold = item.html;
      this.frozen = this.live;
      this.setState({ edited: true, editing: true, docMounted: false, exportErr: "" }, () => {
        this.setState({ docMounted: true });
        setTimeout(() => { if (this.ed) this.ed.innerHTML = item.html; }, 40);
      });
    };
    logic.saveVersion = function () {
      if (!this.ed) return;
      const text = this.ed.innerText || "";
      const html = inlineHtml(this.ed);
      const v = this.state.versions.length + 1;
      this.setState({ versions: this.state.versions.concat([{ v, label: "Qoʻlda saqlangan", when: this.now(), words: (text.match(/\S+/g) || []).length, text, html }]), dirty: false, savedAt: this.now(), note: "v" + v + " saqlandi" });
    };
    const origVals = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = origVals();
      const fresh = logic.state.freshCount || 0;
      v.reportDemo = !!logic.state.reportDemo;
      v.exportErr = logic.state.exportErr || "";
      v.freshOn = fresh > 0;
      v.freshApplyOn = fresh > 0 && !logic.state.editing && !logic.state.edited;
      v.freshText = fresh + " ta yangi material keldi — Yangilash";
      v.freshApply = () => { if (!logic.state.editing && !logic.state.edited) logic.regen(); };
      v.copyDoc = () => logic.copyWhole();
      v.downloadReport = () => logic.exportDocument("DOCX (Word)");
      v.verRestore = () => logic.restoreVersion();
      v.verCopy = () => logic.copyVersion();
      v.verExport = () => logic.exportVersion();
      return v;
    };
    const seen = new Set();
    let primed = false;
    let stream = null;
    const onJobs = (ev) => {
      let data;
      try { data = JSON.parse(ev.data); } catch (err) { return; }
      const jobs = (data.jobs || []).filter((job) => job.status === "done");
      if (!primed) {
        jobs.forEach((job) => seen.add(job.doc_id));
        primed = true;
        return;
      }
      const period = PERIODS[logic.state.period] || "today";
      const selected = Object.keys(logic.state.cs || {}).filter((k) => logic.state.cs[k]);
      let added = 0;
      jobs.forEach((job) => {
        if (seen.has(job.doc_id)) return;
        seen.add(job.doc_id);
        const code = String(job.country_code || "").toUpperCase();
        const countryOk = selected.length >= 5 || selected.length === 0 || selected.includes(code);
        if (countryOk && inPeriod(job.created_at, period)) added += 1;
      });
      if (added) logic.setState({ freshCount: (logic.state.freshCount || 0) + added });
    };
    logic.componentDidMount = function () {
      primed = false;
      if (stream) stream.close();
      try {
        stream = new EventSource("/api/v1/pipeline/stream");
        stream.onmessage = onJobs;
      } catch (err) { stream = null; }
    };
    logic.componentWillUnmount = function () {
      if (stream) stream.close();
      stream = null;
    };
    logic.regen();
  }

  if (name === "Glossary") {
    const orig = logic.renderVals.bind(logic);
    logic.renderVals = function () {
      const v = orig();
      const wrap = (fn, kind) => () => {
        if (fn) fn();
        if (kind === "export") quiet(api.exportGlossary());
        else quiet(api.glossaryEvent(kind));
      };
      v.exportAll = wrap(v.exportAll, "export");
      v.doImport = wrap(v.doImport, "import");
      v.edSave = wrap(v.edSave, "save");
      if (Array.isArray(v.pending)) {
        v.pending = v.pending.map((p) => ({
          ...p,
          approve: wrap(p.approve, "approve"),
          reject: wrap(p.reject, "reject"),
        }));
      }
      return v;
    };
    quiet(api.glossary());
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
    const loadBrowse = (path) => {
      const token = ++browseToken;
      const chosen = String(path || "");
      logic.setState({ kbBrowsePath: chosen });
      api.browseFolders(chosen).then((data) => {
        if (token !== browseToken) return;
        logic.setState({
          kbBrowsePath: data.path || chosen,
          kbBrowseParent: data.parent || "",
          kbDirItems: data.dirs || [],
        });
      }).catch(() => {
        if (token !== browseToken) return;
        logic.setState({ kbDirItems: [], kbMsg: "Papka oynasi ochilmadi. Administrator sifatida kiring.", kbMsgInk: "#B91C1C" });
      });
    };
    const typedPath = () => {
      const input = document.querySelector('div[role="dialog"][aria-label="Papka tanlash"] input');
      const typed = input && input.value ? input.value.trim() : "";
      return typed || String(logic.state.kbBrowsePath || "").trim();
    };
    quiet(api.adminUsers()).then((data) => {
      if (data?.users?.length) {
        logic._users = data.users;
        logic.setState({});
      }
    });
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
      if (logic._users) v.users = logic._users;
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
          logic.setState({ kbBrowseCode: row.code, kbPickMode: "computer", kbCountry: row.code, kbMsg: "" });
          const input = document.getElementById("kb-computer-folder");
          if (input) input.click();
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
      v.kbPickComputer = () => {
        const input = document.getElementById("kb-computer-folder");
        if (input) input.click();
      };
      v.kbComputerPick = (event) => {
        const files = event && event.target && event.target.files;
        const code = logic.state.kbBrowseCode || logic.state.kbCountry || "AF";
        if (event && event.target) event.target.value = "";
        if (!files || !files.length) return;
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
        api.patchFolder(code, { folder_path: path, create_if_missing: true }).then((saved) => {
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
          const detail = (err && (err.detail || err.message)) || "Saqlanmadi";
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
        const folder = (logic.state.kbMode || "file") === "folder";
        const input = document.querySelector(folder ? "label.dropzone input[webkitdirectory]" : "label.dropzone input[type=file]:not([webkitdirectory])");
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
      };
      return v;
    };
  }

  if (name === "Settings") {
    quiet(api.settings()).then((data) => {
      if (!data) return;
      const patch = {};
      if (typeof data.lang === "number") patch.lang = data.lang;
      if (typeof data.theme === "number") patch.theme = data.theme;
      if (typeof data.font === "number") patch.font = data.font;
      if (Object.keys(patch).length) logic.setState(patch);
    });
  }

  if (name === "Inbox") {
    quiet(api.inbox()).then((data) => {
      if (data && typeof data.threshold === "number") logic.setState({ th: data.threshold });
    });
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
      v.exportStudio = (event) => {
        const format = String(event.target.value || "").toLowerCase();
        event.target.value = "";
        if (format !== "docx" && format !== "txt") return;
        const transcript = String(logic.state.fullTranscript || "").trim();
        const result = String(logic.state.studioOut || "").trim();
        if (!transcript && !result) {
          logic.setState({ studioErr: "Eksport uchun matn yoʻq" });
          return;
        }
        logic.setState({ studioErr: "" });
        api.studioExport({
          format,
          title: logic.state.fileName || "AI Studio",
          transcript,
          result,
        }).catch((err) => logic.setState({ studioErr: err?.message || "Eksport boʻlmadi" }));
      };
      v.saveKb = () => {
        const transcript = String(logic.state.fullTranscript || "").trim();
        const summary = String(logic.state.studioOut || "").trim();
        if (!transcript && !summary) {
          logic.setState({ studioErr: "Bazaga qoʻshish uchun matn yoʻq" });
          return;
        }
        logic.setState({ studioErr: "", kbNote: "" });
        api.studioSaveKb({
          title: logic.state.fileName || "AI Studio",
          country_code: "UZ",
          transcript,
          summary,
        }).then((res) => {
          const n = res && res.rag_chunks_count != null ? res.rag_chunks_count : 0;
          logic.setState({ kbNote: "Bazaga qoʻshildi (" + n + " boʻlak)", studioErr: "" });
        }).catch((err) => logic.setState({ studioErr: err?.message || "Bazaga qoʻshilmadi" }));
      };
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
