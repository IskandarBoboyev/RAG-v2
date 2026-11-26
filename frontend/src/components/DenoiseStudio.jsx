import { useEffect, useRef, useState } from "react";
import "../styles/denoise-studio.css";

const BARS = 180;
const WAVE_H = 72;
const TONES = { orig: "#e06b6b", clean: "#3dba8b", vad: "#5b8def" };

function cssVar(name, fallback) {
  const value = getComputedStyle(document.querySelector(".dn-studio") || document.body).getPropertyValue(name).trim();
  return value || fallback;
}

async function decodePeaks(arrayBuffer) {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  try {
    const buf = await ctx.decodeAudioData(arrayBuffer.slice(0));
    const ch = buf.getChannelData(0);
    const block = Math.max(1, Math.floor(ch.length / BARS));
    const peaks = new Float32Array(BARS);
    for (let i = 0; i < BARS; i++) {
      let max = 0;
      const start = i * block;
      const end = Math.min(ch.length, start + block);
      for (let j = start; j < end; j++) max = Math.max(max, Math.abs(ch[j]));
      peaks[i] = max;
    }
    return peaks;
  } finally {
    await ctx.close().catch(() => {});
  }
}

function drawWave(canvas, peaks, progress, tone) {
  if (!canvas) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const cssW = Math.max(1, Math.floor(canvas.clientWidth || 600));
  canvas.style.width = "100%";
  canvas.style.height = WAVE_H + "px";
  const needW = Math.floor(cssW * dpr);
  const needH = Math.floor(WAVE_H * dpr);
  if (canvas.width !== needW || canvas.height !== needH) {
    canvas.width = needW;
    canvas.height = needH;
  }
  const g = canvas.getContext("2d");
  if (!g) return;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, cssW, WAVE_H);
  g.fillStyle = cssVar("--navy-900", "#0f172a");
  g.fillRect(0, 0, cssW, WAVE_H);
  if (!peaks || !peaks.length) {
    g.fillStyle = cssVar("--ink-dim", "#a8b4c4");
    g.font = "12px sans-serif";
    g.fillText("To‘lqin hali yo‘q", 12, WAVE_H / 2 + 4);
    return;
  }
  const mid = WAVE_H / 2;
  const barW = cssW / peaks.length;
  const prog = Math.max(0, Math.min(1, Number(progress) || 0));
  for (let i = 0; i < peaks.length; i++) {
    const amp = Math.max(2, peaks[i] * (WAVE_H * 0.42));
    const active = i / peaks.length <= prog;
    g.fillStyle = tone;
    g.globalAlpha = active ? 1 : 0.72;
    g.fillRect(i * barW + 0.5, mid - amp, Math.max(1, barW - 1), amp * 2);
    g.globalAlpha = 1;
  }
  g.strokeStyle = tone;
  g.beginPath();
  g.moveTo(prog * cssW, 0);
  g.lineTo(prog * cssW, WAVE_H);
  g.stroke();
}

function progressOf(el) {
  if (!el || !el.duration || Number.isNaN(el.duration) || el.duration <= 0) return 0;
  return Math.max(0, Math.min(1, el.currentTime / el.duration));
}

export function DenoiseStudio() {
  const [file, setFile] = useState(null);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState("Fayl yuklang, keyin «Boshlash» — denoise + VAD.");
  const [badge, setBadge] = useState("Sifat —");
  const [show, setShow] = useState(false);
  const [micOn, setMicOn] = useState(false);
  const [urls, setUrls] = useState({ orig: "", clean: "", vad: "" });
  const [peaks, setPeaks] = useState({ orig: null, clean: null, vad: null });
  const [tick, setTick] = useState(0);
  const fileRef = useRef(null);
  const recRef = useRef(null);
  const audioRef = useRef({});
  const canvasRef = useRef({});
  const urlsRef = useRef(urls);
  urlsRef.current = urls;

  const playing = (key) => {
    const el = audioRef.current[key];
    return !!(el && !el.paused && !el.ended);
  };

  const pauseExcept = (keep) => {
    for (const key of ["orig", "clean", "vad"]) {
      if (key === keep) continue;
      const el = audioRef.current[key];
      if (el && !el.paused) el.pause();
    }
  };

  const paint = () => {
    for (const key of ["orig", "clean", "vad"]) {
      drawWave(canvasRef.current[key], peaks[key], progressOf(audioRef.current[key]), TONES[key]);
    }
  };

  const paintRef = useRef(paint);
  paintRef.current = paint;

  useEffect(() => {
    paintRef.current();
  }, [peaks, urls, tick, show]);

  useEffect(() => {
    const onResize = () => paintRef.current();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    let frame = 0;
    const loop = () => {
      if (["orig", "clean", "vad"].some(playing)) setTick((n) => n + 1);
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(frame);
  }, []);

  const bindAudio = async (key, url) => {
    const el = audioRef.current[key];
    if (el) {
      el.pause();
      el.src = url;
      el.load();
    }
    try {
      const buf = await fetch(url).then((r) => r.arrayBuffer());
      const next = await decodePeaks(buf);
      setPeaks((prev) => ({ ...prev, [key]: next }));
    } catch (err) {
      setPeaks((prev) => ({ ...prev, [key]: null }));
    }
  };

  const loadFile = async (next) => {
    if (!next) return;
    const prev = urlsRef.current.orig;
    if (prev && prev.startsWith("blob:")) URL.revokeObjectURL(prev);
    const url = URL.createObjectURL(next);
    setFile(next);
    setShow(true);
    setBadge("Sifat —");
    setUrls({ orig: url, clean: "", vad: "" });
    setPeaks({ orig: null, clean: null, vad: null });
    setHint(next.name + " yuklandi. «Boshlash» — denoise + VAD.");
    const el = audioRef.current.orig;
    if (el) {
      el.pause();
      el.src = url;
      el.load();
    }
    for (const key of ["clean", "vad"]) {
      const node = audioRef.current[key];
      if (!node) continue;
      node.pause();
      node.removeAttribute("src");
      node.load();
    }
    try {
      const peaksOrig = await decodePeaks(await next.arrayBuffer());
      setPeaks({ orig: peaksOrig, clean: null, vad: null });
    } catch (err) {
      setHint("To‘lqin chizilmadi: " + (err.message || err));
    }
  };

  const run = async () => {
    if (!file || busy) return;
    setBusy(true);
    setHint("Denoise + VAD bajarilmoqda…");
    try {
      const fd = new FormData();
      fd.append("file", file, file.name || "audio.webm");
      const res = await fetch("/api/studio/denoise", { method: "POST", body: fd });
      if (!res.ok) {
        let detail = res.statusText;
        try { detail = (await res.json()).detail || detail; } catch (err) { /* matn */ }
        throw new Error(typeof detail === "string" ? detail : "Tozalanmadi");
      }
      const meta = await res.json();
      const stages = meta.stages || {};
      const origUrl = stages.original && stages.original.download;
      const cleanUrl = stages.denoised && stages.denoised.download;
      const vadUrl = stages.vad && stages.vad.download;
      if (urlsRef.current.orig && urlsRef.current.orig.startsWith("blob:")) URL.revokeObjectURL(urlsRef.current.orig);
      setUrls({ orig: origUrl || "", clean: cleanUrl || "", vad: vadUrl || "" });
      if (origUrl) await bindAudio("orig", origUrl);
      if (cleanUrl) await bindAudio("clean", cleanUrl);
      if (vadUrl) await bindAudio("vad", vadUrl);
      const info = (stages.vad && stages.vad.vad) || {};
      const removed = info.silence_removed_sec;
      const segs = info.speech_segments;
      setBadge(removed != null ? "VAD −" + removed + "s sukut · " + (segs || 0) + " bo‘lak" : "Denoise + VAD tayyor");
      setHint("Tayyor: 1) asl  2) shovqinsiz  3) VAD. Har birini eshitib yoki yuklab olishingiz mumkin.");
    } catch (err) {
      setHint("Tozalash xatosi: " + (err.message || err));
    } finally {
      setBusy(false);
    }
  };

  const toggleTrack = async (key) => {
    const el = audioRef.current[key];
    if (!el) return;
    if ((key === "clean" && !urls.clean) || (key === "vad" && !urls.vad)) return;
    if (!el.getAttribute("src") && !el.src) return;
    if (!el.paused && !el.ended) {
      el.pause();
      setTick((n) => n + 1);
      return;
    }
    pauseExcept(key);
    try { await el.play(); } catch (err) { setHint(err.message || "Ijro qilinmadi"); }
    setTick((n) => n + 1);
  };

  const toggleMic = async () => {
    const rec = recRef.current;
    if (rec && rec.state === "recording") {
      rec.stop();
      setMicOn(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const next = new MediaRecorder(stream);
      const chunks = [];
      next.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
      next.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks, { type: "audio/webm" });
        await loadFile(new File([blob], "mic-" + Date.now() + ".webm", { type: "audio/webm" }));
      };
      recRef.current = next;
      next.start();
      setMicOn(true);
    } catch (err) {
      setHint(err.message || "Mikrofon ochilmadi");
    }
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDrag(false);
    const next = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (next) loadFile(next);
  };

  return (
    <div className="dn-studio">
      <div className={"aws-panel" + (busy ? " is-busy" : "")} id="aws-panel-denoise">
        <div className="aws-busy-banner" id="aws-denoise-busy"><span className="aws-spinner" aria-hidden="true" /> Tozalash jarayoni ketmoqda…</div>
        <header className="aws-panel-head">
          <div>
            <p className="aws-kicker">Audio</p>
            <h2>Shovqindan tozalash</h2>
          </div>
          <div className="aws-metrics" id="aws-denoise-metrics">
            <span className="aws-badge" id="aws-snr-badge">{badge}</span>
          </div>
        </header>
        <div
          className={"aws-dropzone" + (drag ? " is-drag" : "") + (file ? " is-ready" : "")}
          id="aws-denoise-drop"
          tabIndex={0}
          onDragEnter={(e) => { e.preventDefault(); setDrag(true); }}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={onDrop}
        >
          <input
            type="file"
            id="aws-denoise-file"
            accept="audio/*,video/*,.wav,.mp3,.flac,.ogg,.opus,.webm,.m4a,.mp4,.aac,.wma,.mkv,.mov"
            hidden
            ref={fileRef}
            onChange={(e) => { e.stopPropagation(); const next = e.target.files && e.target.files[0]; if (next) loadFile(next); e.target.value = ""; }}
          />
          <strong>Audio yuklang yoki sudrab tashlang</strong>
          <span>WAV · MP3 · FLAC · OGG</span>
          <div className="aws-drop-actions">
            <button type="button" className="btn btn-primary" id="aws-denoise-pick" onClick={() => fileRef.current && fileRef.current.click()}>Fayl tanlash</button>
            <button type="button" className="btn" id="aws-denoise-mic" onClick={toggleMic}>{micOn ? "Stop" : "Mikrofon"}</button>
          </div>
        </div>
        <div className="aws-action-bar">
          <button type="button" className="btn btn-primary" id="aws-denoise-run" disabled={!file || busy} onClick={run}>Boshlash</button>
          <span className="aws-progress" id="aws-denoise-progress" hidden={!busy}><span className="aws-spinner" aria-hidden="true" /> Jarayon ketmoqda…</span>
        </div>
        <div className="aws-ab" id="aws-ab" hidden={!show}>
          <div className="aws-ab-grid aws-ab-grid-3">
            <WaveBlock
              title="1. Asl"
              waveId="aws-wave-orig"
              audioId="aws-audio-orig"
              playId="aws-play-orig"
              dlId="aws-dl-orig"
              name="01_original.wav"
              url={urls.orig}
              playing={playing("orig")}
              empty={false}
              onPlay={() => toggleTrack("orig")}
              audioRef={(node) => { audioRef.current.orig = node; }}
              canvasRef={(node) => { canvasRef.current.orig = node; }}
            />
            <WaveBlock
              title="2. Shovqinsiz"
              waveId="aws-wave-clean"
              audioId="aws-audio-clean"
              playId="aws-play-clean"
              dlId="aws-dl-clean"
              name="02_denoised.wav"
              url={urls.clean}
              playing={playing("clean")}
              empty={!urls.clean}
              hintId="aws-clean-hint"
              hint="Hali tozalanmagan."
              onPlay={() => toggleTrack("clean")}
              audioRef={(node) => { audioRef.current.clean = node; }}
              canvasRef={(node) => { canvasRef.current.clean = node; }}
            />
            <WaveBlock
              title="3. VAD (sukutsiz)"
              waveId="aws-wave-vad"
              audioId="aws-audio-vad"
              playId="aws-play-vad"
              dlId="aws-dl-vad"
              name="03_vad.wav"
              url={urls.vad}
              playing={playing("vad")}
              empty={!urls.vad}
              hintId="aws-vad-hint"
              hint="Sukut va bo‘sh bo‘laklar shu bosqichda kesiladi."
              onPlay={() => toggleTrack("vad")}
              audioRef={(node) => { audioRef.current.vad = node; }}
              canvasRef={(node) => { canvasRef.current.vad = node; }}
            />
          </div>
          <div className="aws-transport">
            <button type="button" className="btn" id="aws-send-transcribe" hidden>VAD → Transkripsiya</button>
            <span className="aws-hint" id="aws-ab-hint" style={{ margin: 0 }}>Har bosqichni eshitib, WAV yuklab olishingiz mumkin.</span>
          </div>
        </div>
        <p className="aws-hint" id="aws-denoise-hint">{hint}</p>
      </div>
    </div>
  );
}

function WaveBlock({ title, waveId, audioId, playId, dlId, name, url, playing, empty, hint, hintId, onPlay, audioRef, canvasRef }) {
  return (
    <div className={"aws-wave-block" + (empty ? " is-empty" : "") + (playing ? " is-playing" : "")}>
      <div className="aws-wave-head">
        <div className="aws-wave-label">{title}</div>
        <div className="aws-wave-actions">
          <button type="button" className="btn btn-tiny" id={playId} disabled={!url} onClick={onPlay}>{playing ? "Pauza" : "Eshitish"}</button>
          {url ? <a className="btn btn-tiny" id={dlId} href={url} download={name}>Yuklab olish</a> : <a className="btn btn-tiny" id={dlId} hidden>Yuklab olish</a>}
        </div>
      </div>
      <canvas className="aws-wave" id={waveId} width="600" height="72" ref={canvasRef} />
      <audio id={audioId} controls preload="metadata" ref={audioRef} src={url || undefined} />
      {hint ? <p className="aws-hint aws-clean-hint" id={hintId} hidden={!empty}>{hint}</p> : null}
    </div>
  );
}
