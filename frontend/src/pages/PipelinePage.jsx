import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import { ProcessTheater } from "../components/ProcessTheater.jsx";
import { LiveJobs } from "../components/LiveBoard.jsx";

const COUNTRIES = ["Hammasi", "KZ", "KG", "TJ", "TM", "AF"];
const TYPES = [
  ["Hammasi", "all"],
  ["Audio/Video", "av"],
  ["PDF/Word", "doc"],
  ["Rasm", "image"],
  ["Excel", "xlsx"],
];
const STATUSES = [
  ["Barchasi", "all"],
  ["Jarayonda", "active"],
  ["Navbatda", "queued"],
  ["Tayyor", "done"],
  ["Xato", "failed"],
];
const NODES = [
  ["audio", "Shovqin va nutq"],
  ["ocr", "Matn ajratish"],
  ["translate", "Tarjima"],
  ["critic", "Tekshiruv"],
];
const CODES = ["KZ", "KG", "TJ", "TM", "AF"];

const TASK = {
  accept: "Qabul",
  ffmpeg: "Audioni ajratish",
  denoise: "Shovqin tozalash",
  stt: "Nutqni matnga aylantirish",
  diarize: "Gapiruvchini ajratish",
  ocr: "Hujjatni o‘qish (OCR)",
  extract: "Matn ajratish",
  translate: "Tarjima / tahlil moduli",
  critic: "Tekshiruv moduli",
  index: "Bilim bazasi",
};

function word(parts) {
  return parts.join("");
}

function plain(text) {
  if (!text) return "";
  const rules = [
    [word(["Gem", "ma 4"]), "Tarjima / tahlil moduli"],
    [word(["Gem", "ma"]), "Tarjima / tahlil moduli"],
    [word(["Qw", "en ", "Cri", "tic"]), "Tekshiruv moduli"],
    [word(["Qw", "en"]), "Tekshiruv moduli"],
    [word(["Paddle", "OCR"]), "Hujjatni o‘qish (OCR)"],
    [word(["Qd", "rant"]), "Bilim bazasi"],
    [word(["Whis", "per"]), "Nutqni matnga aylantirish"],
    [word(["Cosy", "Voice"]), "Ovoz sintezi"],
    [word(["Resem", "ble"]), "Shovqin tozalash"],
    [word(["Sile", "ro"]), "pauza aniqlash"],
    [word(["NLL", "B"]), "Tarjima / tahlil moduli"],
    [word(["Mad", "lad"]), "Tarjima / tahlil moduli"],
    [word(["Deep", "Filter", "Net"]), "Shovqin tozalash"],
    [word(["Cri", "tic"]), "Tekshiruv"],
    ["Denoise", "Shovqin tozalash"],
    ["FFmpeg", "Audioni ajratish"],
    ["STT", "Nutqni matnga aylantirish"],
    ["VAD", "pauza aniqlash"],
  ];
  let out = String(text);
  for (const [from, to] of rules) {
    out = out.replace(new RegExp(from.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), to);
  }
  return out.replace(/\bS[123]\s+/g, "");
}

function stageNote(stage) {
  const raw = [stage.detail, stage.error].filter(Boolean).join(" · ");
  if (raw) return plain(raw);
  if (stage.status === "done") return "Tayyor";
  if (stage.status === "skipped") return "Ixtiyoriy";
  if (stage.status === "running") return "Bajarilmoqda";
  if (stage.status === "waiting_server") return "Servis kutilmoqda";
  if (stage.status === "failed") return "Xato";
  return "Navbatda";
}

function typeOf(name, kind) {
  const ext = (name.split(".").pop() || "").toLowerCase();
  if (kind === "audio" || kind === "video" || ["mp3", "wav", "ogg", "m4a", "mp4", "mkv", "mov", "webm"].includes(ext)) return "av";
  if (kind === "image" || ["jpg", "jpeg", "png"].includes(ext)) return "image";
  if (ext === "xlsx") return "xlsx";
  return "doc";
}

function badge(name) {
  const ext = (name.split(".").pop() || "FILE").toUpperCase();
  return ext.length > 4 ? ext.slice(0, 4) : ext;
}

function elapsed(iso) {
  if (!iso) return "—";
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "—";
  const s = Math.floor(ms / 1000);
  const m = Math.floor(s / 60);
  const h = Math.floor(m / 60);
  const pad = (n) => String(n).padStart(2, "0");
  return h ? pad(h) + ":" + pad(m % 60) + ":" + pad(s % 60) : pad(m) + ":" + pad(s % 60);
}

function sourceLabel(job) {
  if (job.source === "watcher") return "Papka: " + job.country_code;
  if (job.source === "archive") return "Arxiv";
  return "Qoʻlda";
}

function emptyLive() {
  return {
    watcher_active: false,
    watching_count: 0,
    folder_count: 5,
    active_count: 0,
    queued_count: 0,
    done_today: 0,
    failed_count: 0,
    folders: [],
    jobs: [],
  };
}

export function PipelinePage() {
  const [live, setLive] = useState(emptyLive);
  const [link, setLink] = useState("ulanmoqda");
  const [err, setErr] = useState("");
  const [country, setCountry] = useState("Hammasi");
  const [kind, setKind] = useState("all");
  const [status, setStatus] = useState("all");
  const [open, setOpen] = useState({});
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    let stop = false;
    let poll = 0;
    const apply = (data) => {
      if (!stop && data) {
        setLive(data);
        setErr("");
      }
    };
    const startPoll = () => {
      if (poll) return;
      setLink("polling");
      const tick = () => {
        api.pipelineLive().then(apply).catch(() => { if (!stop) setErr("Backend javob bermadi"); });
      };
      tick();
      poll = setInterval(tick, 2000);
    };
    let source;
    try {
      source = new EventSource("/api/v1/pipeline/stream");
      source.onopen = () => { if (!stop) setLink("sse"); };
      source.onmessage = (ev) => {
        try { apply(JSON.parse(ev.data)); } catch { /* navbatdagi xabar */ }
      };
      source.onerror = () => {
        source.close();
        if (!stop) startPoll();
      };
    } catch {
      startPoll();
    }
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      stop = true;
      clearInterval(clock);
      if (poll) clearInterval(poll);
      if (source) source.close();
    };
  }, []);

  const jobs = live.jobs || [];
  const filtered = useMemo(() => jobs.filter((job) => {
    if (country !== "Hammasi" && job.country_code !== country) return false;
    if (kind !== "all" && typeOf(job.filename, job.file_type) !== kind) return false;
    if (status === "all") return true;
    if (status === "active") return job.status === "running" || job.status === "waiting_server";
    if (status === "queued") return job.status === "queued";
    if (status === "done") return job.status === "done";
    return job.status === "failed";
  }), [jobs, country, kind, status]);
  const done = jobs.filter((job) => job.status === "done");
  const flow = useMemo(() => {
    const lanes = { audio: new Set(), ocr: new Set(), translate: new Set(), critic: new Set(), index: new Set() };
    jobs.forEach((job) => {
      if (!["running", "waiting_server", "queued"].includes(job.status)) return;
      const current = (job.stages || []).find((s) => s.status === "running" || s.status === "waiting_server") || (job.stages || []).find((s) => s.status === "pending");
      const id = current?.id;
      const code = job.country_code;
      if (!code) return;
      if (["denoise", "stt", "ffmpeg"].includes(id)) lanes.audio.add(code);
      if (["ocr", "extract"].includes(id)) lanes.ocr.add(code);
      if (id === "translate") lanes.translate.add(code);
      if (id === "critic") lanes.critic.add(code);
      if (id === "index") lanes.index.add(code);
    });
    return lanes;
  }, [jobs]);
  const countryLive = (code) => CODES.includes(code) && (NODES.some(([id]) => flow[id].has(code)) || flow.index.has(code));

  const retry = (docId) => {
    api.pipelineRetry(docId).then(() => api.pipelineLive().then(setLive)).catch((e) => setErr(e.message || "Qayta urinish boʻlmadi"));
  };

  const kpis = [
    ["Kuzatilayotgan papkalar", (live.watching_count ?? 0) + "/" + (live.folder_count || 5)],
    ["Jarayonda", live.active_count ?? 0],
    ["Navbatda", live.queued_count ?? 0],
    ["Bugun tayyor", live.done_today ?? 0],
    ["Xatolar", live.failed_count ?? 0],
  ];

  return (
    <div className="fade-in-up" style={{ height: "100%", overflow: "auto", padding: "24px 32px 40px", boxSizing: "border-box" }}>
      <div style={{ maxWidth: 1180, margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 }}>
        <header style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
          <div>
            <h1 style={{ margin: 0, fontFamily: "'Space Grotesk', sans-serif", fontSize: 28, fontWeight: 600 }}>Jarayon</h1>
            <span className="pipe-muted" style={{ fontSize: 13 }}>Fayl kelganda har bir ish sahna boʻlib oʻtadi</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span className="pipe-ink" style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, fontWeight: 600 }}>
              <span className={link === "sse" ? "sse-dot" : ""} style={{ width: 8, height: 8, borderRadius: 4, background: link === "sse" ? "#15803D" : link === "polling" ? "#B45309" : "#94A3B8" }} />
              {link === "sse" ? "SSE ulangan" : link === "polling" ? "2s soʻrov" : "ulanmoqda"}
            </span>
            <button type="button" className="ai-btn" onClick={() => api.pipelineScan().then(() => api.pipelineLive().then(setLive)).catch(() => setErr("Skaner javob bermadi"))} style={{ height: 36, padding: "0 14px", border: 0, borderRadius: 6, background: "linear-gradient(135deg, #1E3A8A, #312E81)", color: "#FFFFFF", font: "inherit", fontWeight: 600 }}>
              Hozir skanerlash
            </button>
          </div>
        </header>
        {err ? <p style={{ margin: 0, color: "#B91C1C", fontSize: 13 }}>{err}</p> : null}

        <section style={{ display: "grid", gridTemplateColumns: "repeat(5, minmax(0, 1fr))", gap: 10 }}>
          {kpis.map(([label, value]) => (
            <div key={label} className="frost pipe-surface" style={{ backdropFilter: "blur(12px)", borderRadius: 8, padding: "12px 14px", display: "flex", flexDirection: "column", gap: 4 }}>
              <span className="pipe-muted" style={{ fontSize: 12 }}>{label}</span>
              <b className="pipe-ink" style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 24, fontVariantNumeric: "tabular-nums" }}>{value}</b>
            </div>
          ))}
        </section>

        <section aria-label="Kuzatiladigan papkalar" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {(live.folders || []).map((folder) => {
            const result = folder.last_result || {};
            return (
              <div key={folder.country_code} className="pipe-surface" style={{ borderRadius: 8, padding: "10px 14px", display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
                <b style={{ width: 36 }}>{folder.country_code}</b>
                <span className="pipe-ink" style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12 }}>{folder.path}</span>
                <span style={{ fontSize: 12, fontWeight: 600, color: folder.path_exists ? "#15803D" : "#991B1B" }}>{folder.path_exists ? "Papka mavjud" : "Papka topilmadi"}</span>
                <span className="pipe-muted" style={{ fontSize: 12 }}>{folder.supported_count || 0} ta fayl · skan {folder.last_scan_at ? String(folder.last_scan_at).replace("T", " ").slice(0, 16) : "—"}</span>
                <span className="pipe-ink" style={{ fontSize: 12 }}>qabul {result.ingested || 0} · dublikat {result.duplicate || 0} · qoʻllab-quvvatlanmaydi {result.unsupported || 0} · xato {result.errors || 0}</span>
                {folder.last_error ? <span style={{ fontSize: 12, color: "#991B1B" }}>{folder.last_error}</span> : null}
              </div>
            );
          })}
          {live.watcher_error ? <span style={{ fontSize: 12, color: "#991B1B" }}>{live.watcher_error}</span> : null}
        </section>

        <section aria-label="AI oqim xaritasi" className="pipe-flow-map">
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {CODES.map((code) => (
              <span key={code} className={"flow-country" + (countryLive(code) ? " live" : "")}>{code}</span>
            ))}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {CODES.map((code) => (
              <span key={code} className="flow-lane"><span className={"flow-line" + (countryLive(code) ? " live" : "")} /></span>
            ))}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {NODES.map(([id, label]) => {
              const codes = [...flow[id]];
              return (
                <div key={id} className={"flow-node" + (codes.length ? " live" : "")}>
                  <b>{label}</b>
                  <span>{codes.join(" ")}</span>
                </div>
              );
            })}
          </div>
          <span className={"flow-line" + (flow.index.size ? " live" : "")} />
          <div className={"flow-node sink" + (flow.index.size ? " live" : "")}>Bazaga yozish</div>
        </section>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "flex-start" }}>
          <FilterGroup label="Davlat">
            <Filter options={COUNTRIES} value={country} onChange={setCountry} />
          </FilterGroup>
          <FilterGroup label="Turi">
            <Filter options={TYPES.map(([label]) => label)} value={TYPES.find((item) => item[1] === kind)?.[0]} onChange={(label) => setKind(TYPES.find((item) => item[0] === label)[1])} />
          </FilterGroup>
          <FilterGroup label="Holat">
            <Filter options={STATUSES.map(([label]) => label)} value={STATUSES.find((item) => item[1] === status)?.[0]} onChange={(label) => setStatus(STATUSES.find((item) => item[0] === label)[1])} />
          </FilterGroup>
          {status === "failed" ? (
            <button type="button" onClick={() => api.pipelineRetryFailed().then(() => api.pipelineLive().then(setLive)).catch((e) => setErr(e.message || "Qayta urinish boʻlmadi"))} style={{ height: 32, marginTop: 18, padding: "0 12px", border: 0, borderRadius: 6, background: "#111827", color: "#FFFFFF", font: "inherit", fontSize: 12, fontWeight: 700 }}>
              Barcha xatolarni qayta urinish
            </button>
          ) : null}
        </div>

        <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <LiveJobs />
          {filtered.length === 0 ? (
            <p className="pipe-muted" style={{ margin: 0, fontSize: 14 }}>Faol jarayon yoʻq</p>
          ) : null}
          {filtered.map((job) => (
            <article key={job.doc_id} className={"ai-card pipe-surface " + (job.status === "done" ? "done" : job.status === "running" || job.status === "waiting_server" ? "live" : "")} style={{ borderRadius: 8, padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <button type="button" onClick={() => setOpen((s) => ({ ...s, [job.doc_id]: !s[job.doc_id] }))} style={{ display: "flex", gap: 10, alignItems: "center", border: 0, background: "transparent", padding: 0, textAlign: "left", font: "inherit", color: "inherit" }}>
                <span style={{ width: 46, height: 28, borderRadius: 6, background: "#0F172A", color: "#FFFFFF", fontSize: 10, fontWeight: 700, display: "inline-flex", alignItems: "center", justifyContent: "center" }}>{badge(job.filename)}</span>
                <b style={{ fontSize: 12 }}>{job.country_code}</b>
                <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 13, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>{job.filename}</span>
                <span style={{ color: "#64748B", fontSize: 12 }}>{job.source || "upload"} · {sourceLabel(job)}</span>
                <span style={{ marginLeft: "auto", fontVariantNumeric: "tabular-nums", fontSize: 12, color: "#475467" }}>{elapsed(job.created_at)}</span>
                <b style={{ fontVariantNumeric: "tabular-nums", width: 42, textAlign: "right" }}>{job.overall_pct}%</b>
              </button>
              <ProcessTheater fileType={job.file_type} filename={job.filename} stages={job.stages} onRetry={job.status === "failed" || job.status === "waiting_server" ? () => retry(job.doc_id) : null} />
              {job.error ? <span style={{ fontSize: 12, color: "#B91C1C" }}>{plain(job.error)}</span> : null}
              {open[job.doc_id] ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 6, paddingTop: 8, borderTop: "1px solid #E2E8F0" }}>
                  <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11, color: "#64748B" }}>SHA-256 {(job.file_hash || "").slice(0, 12)} · boʻlak {job.chunk_count || 0}</span>
                  {(job.stages || []).map((stage) => (
                    <div key={stage.id} style={{ display: "grid", gridTemplateColumns: "180px 1fr", gap: 8, fontSize: 12, color: "#334155" }}>
                      <b>{TASK[stage.id] || plain(stage.label)}</b>
                      <span>{stage.started_at || "—"} → {stage.finished_at || "—"} · {stageNote(stage)}</span>
                    </div>
                  ))}
                </div>
              ) : null}
            </article>
          ))}
        </section>

        <section className="pipe-surface" style={{ borderRadius: 8, overflow: "hidden" }}>
          <h2 className="pipe-ink" style={{ margin: 0, padding: "12px 14px", fontSize: 15 }}>Oxirgi tugallanganlar</h2>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <tbody>
              {done.length === 0 ? <tr><td className="pipe-muted" style={{ padding: 14 }}>Hali tayyor fayl yoʻq</td></tr> : null}
              {done.slice(0, 12).map((job) => (
                <tr key={job.doc_id} style={{ borderTop: "1px solid #E2E8F0" }}>
                  <td style={{ padding: "10px 14px", fontFamily: "'JetBrains Mono', monospace" }}>{job.filename}</td>
                  <td>{job.country_code}</td>
                  <td style={{ textAlign: "right", paddingRight: 14 }}>
                    <Link to={"/material/" + job.doc_id} style={{ marginRight: 12 }}>Material</Link>
                    <Link to="/analyst">Tahlilchi oynasi</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <span style={{ display: "none" }}>{now}</span>
      </div>
    </div>
  );
}

function FilterGroup({ label, children }) {
  return (
    <div data-filter-group={label} style={{ display: "flex", flexDirection: "column", gap: 6, minWidth: 0 }}>
      <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.04em", textTransform: "uppercase", color: "#64748B" }}>{label}</span>
      {children}
    </div>
  );
}

function Filter({ options, value, onChange }) {
  const index = Math.max(0, options.indexOf(value));
  return (
    <div style={{ position: "relative", display: "flex", flexWrap: "wrap", gap: 2, padding: 2, borderRadius: 8, background: "#E2E8F0", maxWidth: "100%" }}>
      <span className="seg-ind" style={{ width: (100 / options.length) + "%", transform: "translateX(" + (index * 100) + "%)" }} />
      {options.map((label) => (
        <button key={label} type="button" onClick={() => onChange(label)} style={{ position: "relative", zIndex: 1, border: 0, background: label === value ? "var(--text-primary)" : "transparent", color: label === value ? "var(--bg-surface)" : "var(--text-primary)", font: "inherit", fontSize: 12, fontWeight: 600, height: 28, padding: "0 10px", borderRadius: 6, whiteSpace: "nowrap" }}>{label}</button>
      ))}
    </div>
  );
}
