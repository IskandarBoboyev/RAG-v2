import { useEffect, useRef, useState } from "react";

export function StudioLive() {
  const videoRef = useRef(null);
  const urlRef = useRef("");
  const tickRef = useRef(0);
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [progress, setProgress] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => () => {
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
  }, []);

  const openFile = (file) => {
    if (!file) return;
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    const next = URL.createObjectURL(file);
    urlRef.current = next;
    setUrl(next);
    setName(file.name);
    setErr("");
    setProgress("Transkripsiya boshlanmoqda…");
    const logic = window.__studioLogic;
    if (logic?.setState) {
      logic.setState({
        liveLines: [],
        comments: [],
        fullTranscript: "",
        studioOut: "",
        tab: "tx",
        cur: 0,
        fileName: file.name,
        txNote: "Transkripsiya boshlanmoqda…",
        find: "",
      });
    }
    const form = new FormData();
    form.append("file", file, file.name);
    fetch("/api/v1/studio/transcribe-stream", { method: "POST", body: form }).then(async (res) => {
      if (!res.ok || !res.body) {
        setErr("Transkripsiya boshlanmadi");
        setProgress("");
        return;
      }
      const reader = res.body.getReader();
      const decode = new TextDecoder();
      let buf = "";
      while (true) {
        const step = await reader.read();
        if (step.done) break;
        buf += decode.decode(step.value, { stream: true });
        const blocks = buf.split("\n\n");
        buf = blocks.pop() || "";
        for (const block of blocks) {
          const line = block.split("\n").find((item) => item.startsWith("data:"));
          if (!line) continue;
          let msg;
          try { msg = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
          if (msg.type === "error") {
            setErr(msg.detail || "Transkripsiya xatosi");
            setProgress("");
          }
          if (msg.type === "warning") {
            setErr(msg.message || "Segment o‘tkazib yuborildi");
          }
          if (msg.type === "chunk") {
            const index = Number(msg.index) + 1;
            const total = Number(msg.total) || index;
            const note = "Transkripsiya: " + index + " / " + total + " bo‘lak...";
            setProgress(note);
            const page = window.__studioLogic;
            if (page?.setState) {
              const prev = Array.isArray(page.state.liveLines) ? page.state.liveLines : [];
              const row = {
                t: Number(msg.start_sec) || 0,
                end: Number(msg.end_sec) || 0,
                who: msg.speaker || "Spiker 1",
                tr: msg.text || "",
                uz: "",
              };
              const liveLines = prev.concat([row]);
              page.setState({
                liveLines,
                tab: "tx",
                txNote: note,
                mediaDur: row.end,
                fileName: file.name,
                fullTranscript: liveLines.map((item) => "[" + item.who + "]: " + item.tr).filter((item) => !item.endsWith(": ")).join("\n"),
              }, () => {
                const box = document.getElementById("studio-lines");
                if (box) box.scrollTop = box.scrollHeight;
              });
            }
          }
          if (msg.type === "done") {
            const full = String(msg.full_transcript || "");
            setProgress("Tayyor");
            const page = window.__studioLogic;
            if (page?.setState) page.setState({ fullTranscript: full, txNote: "Tayyor", studioErr: "", tab: "tx" });
          }
        }
      }
    }).catch((error) => {
      setErr(error?.message || "Transkripsiya uzildi");
      setProgress("");
    });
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
  }, []);

  const onDrop = (event) => {
    event.preventDefault();
    const file = event.dataTransfer?.files?.[0];
    if (file) openFile(file);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        onDragOver={(event) => event.preventDefault()}
        onDrop={onDrop}
        style={{ borderRadius: 10, overflow: "hidden", background: "#090D16", border: "1px solid #1F2937" }}
      >
        {url ? (
          <video
            ref={(node) => { videoRef.current = node; window.__studioVideo = node; }}
            src={url}
            controls
            playsInline
            onLoadedMetadata={(event) => {
              const page = window.__studioLogic;
              if (page?.setState) page.setState({ mediaDur: event.currentTarget.duration || 0 });
            }}
            onTimeUpdate={(event) => {
              const now = Date.now();
              if (now - tickRef.current < 400) return;
              tickRef.current = now;
              const page = window.__studioLogic;
              if (page?.setState) page.setState({ cur: event.currentTarget.currentTime || 0 });
            }}
            style={{ display: "block", width: "100%", maxHeight: 420, background: "#111827" }}
          />
        ) : (
          <div style={{ height: 220, display: "flex", alignItems: "center", justifyContent: "center", color: "#94A3B8", fontSize: 14 }}>Video yoki audioni tanlang</div>
        )}
        <div style={{ padding: "10px 14px", color: "#CBD5E1", fontSize: 13 }}>{name || "Fayl tanlanmagan"}{progress ? " · " + progress : ""}{err ? " · " + err : ""}</div>
      </div>
    </div>
  );
}
