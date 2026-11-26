import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api.js";

const CARD = 88;

function kindOf(job) {
  if (job.file_type === "audio" || job.file_type === "video") return "Audio";
  if (job.file_type === "image") return "Rasm";
  return "Hujjat";
}

function phase(job) {
  if (job.status === "failed") return "Xato";
  if (job.status === "done") return "Tayyor";
  return "Jarayonda";
}

function stageText(job) {
  if (job.current_stage) return job.current_stage;
  const live = (job.stages || []).find((s) => s.status === "running" || s.status === "waiting_server" || s.status === "pending");
  return live ? live.label : phase(job);
}

export function LiveJobs() {
  const [jobs, setJobs] = useState([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    let stop = false;
    const tick = () => {
      api.pipelineLive().then((data) => {
        if (stop || !data) return;
        const active = (data.jobs || []).filter((job) => job.status === "queued" || job.status === "running" || job.status === "waiting_server");
        setJobs(active);
        setErr("");
      }).catch(() => { if (!stop) setErr("Jarayonlar yuklanmadi"); });
    };
    tick();
    const timer = setInterval(tick, 1800);
    return () => { stop = true; clearInterval(timer); };
  }, []);

  return (
    <section aria-label="Faol jarayonlar" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <h2 style={{ margin: 0, fontSize: 16, fontWeight: 650 }}>Faol jarayonlar</h2>
      {err ? <p style={{ margin: 0, color: "#991B1B", fontSize: 13 }}>{err}</p> : null}
      {jobs.length === 0 ? (
        <p style={{ margin: 0, padding: "18px 14px", borderRadius: 10, border: "1px solid #E2E8F0", background: "#FFFFFF", color: "#475467", fontSize: 14 }}>Faol jarayon yoʻq</p>
      ) : (
        <div style={{ maxHeight: CARD * 4 + 36, overflowY: "auto", display: "flex", flexDirection: "column", gap: 8, paddingRight: 4 }}>
          {jobs.map((job) => {
            const pct = Math.max(0, Math.min(100, Number(job.progress ?? job.overall_pct) || 0));
            const bad = job.status === "failed";
            return (
              <article key={job.doc_id} style={{ minHeight: CARD - 8, boxSizing: "border-box", padding: "10px 12px", borderRadius: 10, border: "1px solid #E2E8F0", background: "#FFFFFF", display: "flex", flexDirection: "column", gap: 6 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center", minWidth: 0 }}>
                  <b style={{ fontSize: 14, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{job.filename}</b>
                  <span style={{ flex: "none", fontSize: 11, fontWeight: 700, padding: "2px 8px", borderRadius: 999, background: "#F1F5F9", color: "#0F172A" }}>{kindOf(job)}</span>
                  <span className={bad ? "ui-badge-err" : job.status === "done" ? "ui-badge-ok" : "ui-badge-wait"} style={{ marginLeft: "auto" }}>{phase(job)}</span>
                </div>
                <span style={{ fontSize: 13, color: "#334155" }}>{stageText(job)}</span>
                <div style={{ height: 6, borderRadius: 3, background: "#E2E8F0", overflow: "hidden" }}>
                  <div style={{ width: pct + "%", height: "100%", borderRadius: 3, background: bad ? "#B91C1C" : "#1E3A5F" }} />
                </div>
                <span style={{ fontSize: 12, color: "#64748B" }}>{pct}% · {String(job.started_at || job.created_at || "").replace("T", " ").slice(0, 16)}</span>
                {job.error ? <span style={{ fontSize: 12, color: "#991B1B" }}>{job.error}</span> : null}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

const TYPE = { audio: "Audio", video: "Audio", image: "Rasm", pdf: "Rasm", document: "Hujjat", doc: "Hujjat", txt: "Hujjat", xlsx: "Hujjat" };

function clockOf(iso) {
  const stamp = new Date(iso || "");
  if (Number.isNaN(stamp.getTime())) return "";
  const local = new Date(stamp.getTime() + 5 * 3600 * 1000);
  return String(local.getUTCHours()).padStart(2, "0") + ":" + String(local.getUTCMinutes()).padStart(2, "0");
}

function cardKind(row) {
  return TYPE[row.file_type] || TYPE[row.kind] || "Hujjat";
}

function groupOf(row) {
  const kind = row.kind || "";
  if (kind === "audio" || row.file_type === "audio" || row.file_type === "video") return "audio";
  if (kind === "image") return "image";
  if (kind === "xlsx" || row.file_type === "xlsx") return "xlsx";
  return "doc";
}

const EMPTY_FILTER = { cc: "all", kind: "all", impOnly: false, q: "" };

export function IncomingTable() {
  const navigate = useNavigate();
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState(() => (typeof window !== "undefined" && window.__lingvoDigestFilter) || EMPTY_FILTER);

  useEffect(() => {
    let stop = false;
    const tick = () => {
      api.documents().then((data) => {
        if (stop) return;
        const items = (data?.items || []).slice().sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
        setRows(items);
      }).catch(() => { if (!stop) setRows([]); });
    };
    const onFilter = (event) => setFilter({ ...EMPTY_FILTER, ...(event.detail || {}) });
    window.addEventListener("lingvo-digest-filter", onFilter);
    if (window.__lingvoDigestFilter) setFilter({ ...EMPTY_FILTER, ...window.__lingvoDigestFilter });
    tick();
    const timer = setInterval(tick, 1800);
    return () => { stop = true; clearInterval(timer); window.removeEventListener("lingvo-digest-filter", onFilter); };
  }, []);

  const query = String(filter.q || "").trim().toLowerCase();
  const shown = rows.filter((row) => {
    if (filter.cc && filter.cc !== "all" && row.cc !== filter.cc) return false;
    if (filter.kind && filter.kind !== "all" && groupOf(row) !== filter.kind) return false;
    if (filter.impOnly && !(row.aiImp || row.amark)) return false;
    if (!query) return true;
    const hay = [row.headline, row.head, row.summary, row.sum, row.file].join(" ").toLowerCase();
    return hay.includes(query);
  }).slice(0, 24);

  const openAnalyst = (row) => {
    const raw = String(row.id || "");
    const id = raw.startsWith("in-") ? raw.slice(3) : raw;
    navigate("/analyst?id=" + encodeURIComponent(id));
  };
  const openChat = (row) => {
    navigate("/chat?file=" + encodeURIComponent(row.file || ""));
  };

  return (
    <section aria-label="Dayjest" style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0, maxWidth: "100%" }}>
      {shown.length === 0 ? <p className="ui-empty-state">Tanlangan filtr boʻyicha material topilmadi</p> : null}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 16, minWidth: 0, maxWidth: "100%" }}>
        {shown.map((row) => (
          <article key={row.id} style={{ minWidth: 0, overflow: "hidden", background: "#FFFFFF", border: "1px solid #E2E8F0", borderRadius: "var(--radius-card)", padding: "16px 18px 14px", display: "flex", flexDirection: "column", gap: 10, boxShadow: "0 8px 24px rgba(15, 23, 42, 0.04)" }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", minWidth: 0, fontSize: "var(--fs-meta)", color: "#64748B" }}>
              <b style={{ color: "#9F1239", letterSpacing: "0.04em" }}>{row.cc || "—"}</b>
              <span>{row.category || "Boshqa"}</span>
              <span>{cardKind(row)}</span>
              <span style={{ marginLeft: "auto", fontVariantNumeric: "tabular-nums" }}>{clockOf(row.created_at)}</span>
              {row.rag_indexed ? <span className="ui-badge-ok">RAG ✓ ({row.rag_chunks_count} bo‘lak)</span> : <span className="ui-badge-wait">RAG kutilmoqda</span>}
            </div>
            <h3 style={{ margin: 0, fontFamily: "'Space Grotesk', sans-serif", fontSize: "var(--fs-card-title)", lineHeight: 1.25, letterSpacing: "-0.02em", color: "#0F172A", display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden", overflowWrap: "anywhere" }}>{row.headline || row.head || row.file}</h3>
            <p style={{ margin: 0, fontSize: "var(--fs-body)", lineHeight: 1.55, color: "#334155", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>{row.summary || row.sum || ""}</p>
            <span title={row.file || ""} style={{ display: "block", maxWidth: "100%", fontSize: "var(--fs-meta)", color: "#94A3B8", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{row.file}</span>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 4, minWidth: 0 }}>
              <button type="button" onClick={() => openAnalyst(row)} style={{ height: 36, padding: "0 12px", border: 0, borderRadius: "var(--radius-btn)", background: "#111827", color: "#FFFFFF", font: "inherit", fontSize: "var(--fs-meta)", fontWeight: 700, cursor: "pointer" }}>Tahlilchida ochish</button>
              <button type="button" onClick={() => openChat(row)} style={{ height: 36, padding: "0 12px", border: "1px solid #E2E8F0", borderRadius: "var(--radius-btn)", background: "#FFFFFF", color: "#0F172A", font: "inherit", fontSize: "var(--fs-meta)", fontWeight: 700, cursor: "pointer" }}>Chatda so‘rash</button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
