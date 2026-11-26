import { useEffect, useState } from "react";
import { api } from "../api.js";

function serverBadge(target) {
  const text = String(target || "");
  if (text.includes("S1") || text.includes("Tarjima")) return "Tarjima";
  if (text.includes("S2") || text.includes("Tekshiruv")) return "Tekshiruv";
  if (text.includes("S3")) return "Server 3";
  return text || "lokal";
}

function clock(ms) {
  if (ms == null) return "";
  if (ms < 1000) return ms + " ms";
  return (ms / 1000).toFixed(1) + "s";
}

const PLAN = {
  audio: ["Qabul", "Shovqin tozalash", "Nutqni matnga aylantirish", "Gapiruvchini ajratish", "Tarjima / tahlil moduli", "Tekshiruv moduli", "Bilim bazasi"],
  video: ["Qabul", "Audioni ajratish", "Shovqin tozalash", "Nutqni matnga aylantirish", "Gapiruvchini ajratish", "Tarjima / tahlil moduli", "Tekshiruv moduli", "Bilim bazasi"],
  image: ["Qabul", "Hujjatni o‘qish (OCR)", "Tarjima / tahlil moduli", "Tekshiruv moduli", "Bilim bazasi"],
  document: ["Qabul", "Matn ajratish", "Tarjima / tahlil moduli", "Tekshiruv moduli", "Bilim bazasi"],
};

export function plannedStages(kind) {
  const labels = PLAN[kind] || PLAN.document;
  return labels.map((label, index) => ({
    id: kind + "-" + index,
    label,
    target_server: label.includes("Tarjima") ? "Tarjima" : label.includes("Tekshiruv") ? "Tekshiruv" : label.includes("Gapiruvchi") || label.includes("OCR") ? "ixtiyoriy" : label.includes("Bilim") || label.includes("Shovqin") || label.includes("Nutq") ? "Server 3" : "lokal",
    status: "pending",
  }));
}

export function AIPipelineTrace({ stages, onRetry }) {
  const list = Array.isArray(stages) ? stages : [];
  return (
    <ol style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", gap: 6, flexWrap: "wrap" }}>
      {list.map((stage, index) => {
        const status = stage.status || "pending";
        const current = status === "running" || status === "waiting_server";
        const failed = status === "failed";
        return (
          <li key={stage.id || index} title={stage.error || stage.detail || stage.label} style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
            <span className={current ? "trace-now" : ""} style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              height: 28,
              padding: "0 8px",
              borderRadius: 6,
              border: "1px solid " + (failed ? "#FECACA" : current ? "#2563EB" : "#E2E8F0"),
              background: failed ? "#FEF2F2" : status === "done" ? "#F0FDF4" : "#FFFFFF",
              color: failed ? "#B91C1C" : status === "done" ? "#166534" : "#0F172A",
              fontSize: 12,
              fontWeight: 600,
              whiteSpace: "nowrap",
            }}>
              <span style={{ fontVariantNumeric: "tabular-nums", color: "#64748B" }}>{index + 1}</span>
              {status === "done" ? "✓" : failed ? "!" : current ? "●" : "○"}
              {stage.label}
              <span style={{ fontFamily: "'JetBrains Mono', monospace", fontWeight: 500, fontSize: 10, color: "#475467" }}>{serverBadge(stage.target_server)}</span>
              {status === "done" && stage.duration_ms != null ? <span style={{ fontVariantNumeric: "tabular-nums", color: "#166534" }}>{clock(stage.duration_ms)}</span> : null}
            </span>
            {failed && onRetry ? (
              <button type="button" className="ai-btn" onClick={onRetry} style={{ height: 28, padding: "0 8px", borderRadius: 6, border: "1px solid #FECACA", background: "#FFFFFF", color: "#B91C1C", font: "inherit", fontSize: 12, fontWeight: 600 }}>
                Qayta urinish
              </button>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

export function AiTraceSlot({ kind }) {
  const [stages, setStages] = useState(() => plannedStages(kind || "audio"));
  useEffect(() => {
    let stop = false;
    api.pipelineLive().then((data) => {
      if (stop) return;
      const job = (data.jobs || []).find((item) => item.file_type === (kind || "audio") && item.status !== "done");
      setStages(job ? job.stages : plannedStages(kind || "audio"));
    }).catch(() => {});
    return () => { stop = true; };
  }, [kind]);
  return <AIPipelineTrace stages={stages} />;
}
