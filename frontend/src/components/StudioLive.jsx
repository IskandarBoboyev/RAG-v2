import { useEffect, useRef, useState } from "react";

const STAGE = { wait: "kutilmoqda", run: "ketmoqda", done: "tayyor", skip: "o‘tkazildi", error: "xato" };

function clock(sec) {
  const value = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(value / 60);
  const s = value % 60;
  return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
}

function publish(fileName, job) {
  const page = window.__studioLogic;
  if (!page?.setState) return;
  const lines = (job.segments || []).map((row) => ({
    t: Number(row.start_sec) || 0,
    end: Number(row.end_sec) || 0,
    who: "Matn",
    tr: row.text || "",
    uz: "",
  }));
  const points = Array.isArray(job.key_points) ? job.key_points.filter(Boolean) : [];
  const summary = [job.title_uz, job.summary_uz, points.length ? points.map((item) => "• " + item).join("\n") : ""].filter(Boolean).join("\n\n");
  page.setState({
    liveLines: lines,
    fullTranscript: job.transcript || "",
    translatedText: job.translated_text || "",
    titleUz: job.title_uz || "",
    summaryUz: job.summary_uz || "",
    countryCode: job.country || "ALL",
    studioOut: summary,
    fileName: fileName || "",
    tab: "tx",
    txNote: job.status === "done" ? "Tayyor" : (job.error || ""),
    studioErr: job.error || "",
    mediaDur: lines.length ? lines[lines.length - 1].end : 0,
  });
}

async function copyText(value, setNote) {
  const text = String(value || "").trim();
  if (!text) {
    setNote("Nusxa uchun matn yo‘q");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    setNote("Nusxalandi");
  } catch (err) {
    setNote("Nusxa olinmadi");
  }
}

export function StudioLive() {
  const videoRef = useRef(null);
  const urlRef = useRef("");
  const pollRef = useRef(0);
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState("");
  const [denoise, setDenoise] = useState(true);
  const [job, setJob] = useState(null);
  const [note, setNote] = useState("");

  useEffect(() => () => {
    window.clearTimeout(pollRef.current);
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
  }, []);

  const poll = (id) => {
    window.clearTimeout(pollRef.current);
    const tick = async () => {
      try {
        const res = await fetch("/api/v1/studio/jobs/" + id);
        const body = await res.json();
        if (!res.ok) throw new Error(body.detail || "Holat o‘qilmadi");
        setJob(body);
        publish(body.filename, body);
        if (body.status === "running") pollRef.current = window.setTimeout(tick, 1000);
      } catch (err) {
        setJob((prev) => ({ ...(prev || {}), status: "error", error: err.message || "Aloqa uzildi" }));
      }
    };
    tick();
  };

  const openFile = async (file) => {
    if (!file) return;
    window.clearTimeout(pollRef.current);
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    const next = URL.createObjectURL(file);
    urlRef.current = next;
    setUrl(next);
    setName(file.name);
    setKind(file.type || "");
    setNote("");
    setJob({ status: "running", stage: "upload", stages: [{ id: "upload", label: "Yuklash", state: "run" }], error: "", warning: "" });
    const style = document.getElementById("studio-style")?.value || "short";
    const language = document.getElementById("studio-lang")?.value || "uz";
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("denoise", denoise ? "1" : "0");
    form.append("style", style);
    form.append("language", language);
    try {
      const res = await fetch("/api/v1/studio/jobs", { method: "POST", body: form });
      const body = await res.json();
      if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Yuklash bo‘lmadi");
      setJob(body);
      poll(body.job_id);
    } catch (err) {
      setJob({ status: "error", stage: "upload", stages: [], error: err.message || "Yuklash uzildi", warning: "" });
    }
  };

  useEffect(() => {
    const onFile = (event) => openFile(event.detail);
    window.addEventListener("studio-file", onFile);
    const input = document.getElementById("studio-file");
    const onChange = () => {
      const file = input.files && input.files[0];
      if (file) openFile(file);
      input.value = "";
    };
    if (input) input.addEventListener("change", onChange);
    return () => {
      window.removeEventListener("studio-file", onFile);
      if (input) input.removeEventListener("change", onChange);
    };
  }, [denoise]);

  const retry = async () => {
    if (!job?.job_id) return;
    setNote("");
    const res = await fetch("/api/v1/studio/jobs/" + job.job_id + "/retry", { method: "POST" });
    const body = await res.json();
    if (!res.ok) {
      setNote(body.detail || "Qayta urinish bo‘lmadi");
      return;
    }
    setJob(body);
    poll(body.job_id);
  };

  const download = () => {
    const page = window.__studioLogic?.state || {};
    const body = ["# " + (page.titleUz || name || "AI Studio"), "", "## Xulosa", page.summaryUz || page.studioOut || "", "", "## Tarjima", page.translatedText || "", "", "## Transkripsiya", page.fullTranscript || ""].join("\n");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([body], { type: "text/markdown;charset=utf-8" }));
    link.download = "ai-studio.md";
    link.click();
    URL.revokeObjectURL(link.href);
  };

  const seek = (sec) => {
    const node = videoRef.current || window.__studioVideo;
    if (!node) return;
    node.currentTime = Number(sec) || 0;
    node.play?.().catch(() => {});
  };

  const media = kind.startsWith("audio") ? "audio" : kind.startsWith("image") ? "image" : "video";
  const segments = job?.segments || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => { event.preventDefault(); const file = event.dataTransfer?.files?.[0]; if (file) openFile(file); }}
        className="studio-dropzone"
      >
        {url && media === "video" ? <video ref={(node) => { videoRef.current = node; window.__studioVideo = node; }} src={url} controls playsInline style={{ display: "block", width: "100%", maxHeight: 320, background: "var(--bg-app)" }} /> : null}
        {url && media === "audio" ? <audio ref={(node) => { videoRef.current = node; window.__studioVideo = node; }} src={url} controls style={{ width: "100%" }} /> : null}
        {url && media === "image" ? <img alt={name} src={url} style={{ display: "block", width: "100%", maxHeight: 320, objectFit: "contain", background: "var(--bg-app)" }} /> : null}
        {!url ? <div style={{ height: 160, display: "flex", alignItems: "center", justifyContent: "center", color: "var(--text-secondary)", fontSize: 14 }}>Video, audio, rasm yoki PDF ni shu yerga tashlang</div> : null}
        <div className="studio-dropzone-bar">
          <span>{name || "Fayl tanlanmagan"}</span>
          <label style={{ display: "inline-flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={denoise} onChange={(event) => setDenoise(event.target.checked)} />Shovqin tozalash</label>
          <button type="button" onClick={() => document.getElementById("studio-file")?.click()} style={{ marginLeft: "auto", height: 30, border: 0, borderRadius: 6, background: "var(--text-primary)", color: "var(--bg-surface)", font: "inherit", fontSize: 12 }}>Yangi fayl</button>
        </div>
      </div>
      {job?.stages?.length ? (
        <ol style={{ display: "flex", flexWrap: "wrap", gap: 8, margin: 0, padding: 0, listStyle: "none" }}>
          {job.stages.map((row, index) => (
            <li key={row.id} className="studio-chip" style={{ color: row.state === "error" ? "#991B1B" : undefined }}>
              {index + 1}. {row.label}: {STAGE[row.state] || row.state}
            </li>
          ))}
        </ol>
      ) : null}
      {job?.warning ? <p style={{ margin: 0, color: "#92400E", fontSize: 13 }}>{job.warning}</p> : null}
      {job?.error ? (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <p role="alert" style={{ margin: 0, color: "#991B1B", fontSize: 13 }}>{job.error}</p>
          <button type="button" onClick={retry} style={{ height: 32, borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)", font: "inherit" }}>Qayta urinish</button>
        </div>
      ) : null}
      {job?.status === "done" ? (
        <div style={{ display: "grid", gap: 12 }}>
          <section className="studio-panel">
            <header style={{ display: "flex", justifyContent: "space-between" }}><b>Asl transkripsiya</b><button type="button" onClick={() => copyText(job.transcript, setNote)}>Nusxalash</button></header>
            {(segments.length ? segments : [{ text: job.transcript, start_sec: 0 }]).map((row, index) => (
              <p key={index} style={{ margin: "8px 0 0" }}>
                {media !== "image" ? <button type="button" onClick={() => seek(row.start_sec)} style={{ marginRight: 8, border: 0, background: "color-mix(in srgb, var(--bg-surface) 70%, var(--text-primary) 30%)", borderRadius: 6, fontFamily: "monospace", color: "var(--text-primary)" }}>{clock(row.start_sec)}</button> : null}
                {row.text}
              </p>
            ))}
          </section>
          <section className="studio-panel">
            <header style={{ display: "flex", justifyContent: "space-between" }}><b>O‘zbekcha tarjima</b><button type="button" onClick={() => copyText(job.translated_text, setNote)}>Nusxalash</button></header>
            <p style={{ margin: "8px 0 0", whiteSpace: "pre-wrap" }}>{job.translated_text || "Tarjima yo‘q"}</p>
          </section>
          <section className="studio-panel">
            <b>AI xulosa</b>
            <p style={{ margin: "8px 0 0" }}>{job.title_uz}</p>
            <p style={{ margin: "8px 0 0" }}>{job.summary_uz}</p>
            <ul>{(job.key_points || []).map((item) => <li key={item}>{item}</li>)}</ul>
          </section>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            <button type="button" onClick={() => window.__studioLogic?.saveKb?.()}>Hujjatlar bazasiga saqlash</button>
            <button type="button" onClick={download}>Matnni yuklab olish (.md)</button>
            <button type="button" onClick={() => document.getElementById("studio-file")?.click()}>Yangi fayl yuklash</button>
          </div>
        </div>
      ) : null}
      {note ? <p role="status" style={{ margin: 0, color: "#15803D", fontSize: 13 }}>{note}</p> : null}
    </div>
  );
}
