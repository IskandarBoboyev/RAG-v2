import { useEffect, useRef, useState } from "react";


const PAD_L = 36;
const PAD_R = 10;
const PAD_T = 8;
const PAD_B = 18;

function hashRand(seed) {
  let h = 2166136261;
  const text = String(seed || "lingvo");
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return () => {
    h = Math.imul(h ^ (h >>> 16), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    return ((h >>> 0) % 100000) / 100000;
  };
}

function prototypePeaks(seed, count) {
  const rnd = hashRand(seed + ":" + count);
  const phase = rnd() * Math.PI * 2;
  const clean = [];
  const noise = [];
  for (let i = 0; i < count; i++) {
    const t = i / count;
    const voiced = String(seed).indexOf("trim") === 0;
    const syllable = voiced
      ? 0.42 + 0.58 * Math.pow(Math.max(0, Math.sin(t * Math.PI * 70 + phase)), 1.05)
      : Math.pow(Math.max(0, Math.sin(t * Math.PI * 9.5 + phase)), 1.35);
    const gate = voiced ? (0.78 + 0.22 * Math.sin(t * Math.PI * 5 + phase)) : (Math.sin(t * Math.PI * 5.2 + 0.6) > -0.18 ? 1 : 0.05);
    const wobble = 0.72 + 0.28 * Math.sin(t * 74 + phase);
    const speech = Math.min(1, syllable * gate * wobble * (voiced ? 0.75 + rnd() * 0.25 : 0.5 + rnd() * 0.5));
    const floor = 0.04 + rnd() * 0.14 + (gate < 1 ? 0.1 : 0);
    clean.push(speech);
    noise.push(Math.min(1, floor + speech * 0.1));
  }
  return { clean, noise };
}

function clock(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  return String(m).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
}

function mirror(ctx, peaks, x0, yMid, plotW, amp) {
  const n = peaks.length;
  if (n < 2) return;
  ctx.beginPath();
  for (let i = 0; i < n; i++) {
    const x = x0 + (i / (n - 1)) * plotW;
    const y = yMid - peaks[i] * amp;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  for (let i = n - 1; i >= 0; i--) {
    const x = x0 + (i / (n - 1)) * plotW;
    ctx.lineTo(x, yMid + peaks[i] * amp);
  }
  ctx.closePath();
}

function drawWave(canvas, model) {
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth;
  const cssH = canvas.clientHeight;
  if (cssW < 2 || cssH < 2) return;
  canvas.width = Math.round(cssW * dpr);
  canvas.height = Math.round(cssH * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);
  ctx.fillStyle = "#090D16";
  ctx.fillRect(0, 0, cssW, cssH);

  const plotW = Math.max(1, cssW - PAD_L - PAD_R);
  const plotH = Math.max(1, cssH - PAD_T - PAD_B);
  const yMid = PAD_T + plotH / 2;
  const amp = plotH / 2 - 2;
  const duration = model.duration > 0 ? model.duration : 1;
  const count = Math.max(300, Math.min(600, Math.floor(plotW)));
  const peaks = model.peaks || prototypePeaks(model.seed, count);
  const clean = resample(peaks.clean, count);
  const noise = resample(peaks.noise, count);

  ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
  ctx.fillStyle = "#64748B";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  [[1, "+1.0"], [0, "0"], [-1, "-1.0"]].forEach(([v, label]) => {
    ctx.fillText(label, PAD_L - 6, yMid - v * amp);
  });

  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  const ticks = 5;
  for (let i = 0; i < ticks; i++) {
    const x = PAD_L + (i / (ticks - 1)) * plotW;
    ctx.fillText(clock((i / (ticks - 1)) * duration), i === 0 ? x + 12 : i === ticks - 1 ? x - 14 : x, cssH - 14);
  }

  ctx.strokeStyle = "rgba(148, 163, 184, 0.10)";
  ctx.lineWidth = 1;
  [1, 0.5, -0.5, -1].forEach((v) => {
    const y = yMid - v * amp;
    ctx.beginPath();
    ctx.moveTo(PAD_L, y);
    ctx.lineTo(PAD_L + plotW, y);
    ctx.stroke();
  });
  for (let i = 0; i < ticks; i++) {
    const x = PAD_L + (i / (ticks - 1)) * plotW;
    ctx.beginPath();
    ctx.moveTo(x, PAD_T);
    ctx.lineTo(x, PAD_T + plotH);
    ctx.stroke();
  }
  ctx.strokeStyle = "rgba(148, 163, 184, 0.24)";
  ctx.beginPath();
  ctx.moveTo(PAD_L, yMid);
  ctx.lineTo(PAD_L + plotW, yMid);
  ctx.stroke();

  (model.cuts || []).forEach((cut) => {
    const a = PAD_L + (Math.max(0, cut.start) / duration) * plotW;
    const b = PAD_L + (Math.min(duration, cut.end) / duration) * plotW;
    ctx.fillStyle = "rgba(127, 29, 29, 0.28)";
    ctx.fillRect(a, PAD_T, Math.max(1, b - a), plotH);
  });

  const mode = model.mode || "hybrid";
  if (mode !== "clean") {
    ctx.save();
    mirror(ctx, noise, PAD_L, yMid, plotW, amp);
    ctx.fillStyle = "rgba(220, 38, 38, 0.34)";
    ctx.fill();
    ctx.strokeStyle = "rgba(239, 68, 68, 0.72)";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();
  }
  if (mode !== "noise") {
    const grad = ctx.createLinearGradient(0, yMid - amp, 0, yMid + amp);
    grad.addColorStop(0, "#38BDF8");
    grad.addColorStop(0.5, "#1D4ED8");
    grad.addColorStop(1, "#38BDF8");
    ctx.save();
    mirror(ctx, clean, PAD_L, yMid, plotW, amp);
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.restore();
  }

  const play = Math.max(0, Math.min(1, (model.current || 0) / duration));
  const playX = PAD_L + play * plotW;
  ctx.fillStyle = "rgba(9, 13, 22, 0.34)";
  ctx.fillRect(playX, PAD_T, PAD_L + plotW - playX, plotH);

  ctx.save();
  ctx.shadowColor = "rgba(255,255,255,0.6)";
  ctx.shadowBlur = 8;
  ctx.strokeStyle = "#FFFFFF";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(playX, PAD_T);
  ctx.lineTo(playX, PAD_T + plotH);
  ctx.stroke();
  ctx.restore();
}

function heat(t) {
  const x = Math.max(0, Math.min(1, t));
  const stops = [[0, 11, 17, 32], [0.38, 49, 46, 129], [0.7, 34, 211, 238], [1, 251, 191, 36]];
  let i = 0;
  while (i < stops.length - 2 && x > stops[i + 1][0]) i += 1;
  const a = stops[i];
  const b = stops[i + 1];
  const p = (x - a[0]) / Math.max(0.001, b[0] - a[0]);
  const mix = (k) => Math.round(a[k] + (b[k] - a[k]) * p);
  return [mix(1), mix(2), mix(3)];
}

function roundBar(ctx, x, y, w, h) {
  const height = Math.max(1, h);
  const radius = Math.min(2, w / 2, height / 2);
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") ctx.roundRect(x, y, w, height, radius);
  else ctx.rect(x, y, w, height);
  ctx.fill();
}

function coarseSpec(ch, sampleRate) {
  const cols = 96;
  const rows = 48;
  const hop = Math.max(1, Math.floor(ch.length / cols));
  const maxHz = Math.min(8000, sampleRate / 2);
  const spec = [];
  for (let c = 0; c < cols; c++) {
    const start = c * hop;
    const col = new Array(rows);
    let peak = 0;
    for (let r = 0; r < rows; r++) {
      const hz = 80 + (r / (rows - 1)) * Math.max(200, maxHz - 80);
      const lag = Math.max(1, Math.round(sampleRate / hz));
      let energy = 0;
      const n = Math.min(160, hop);
      for (let i = 0; i < n; i += 3) {
        const a = ch[start + i] || 0;
        energy += a * (ch[start + i + lag] || 0);
      }
      const value = Math.abs(energy);
      col[r] = value;
      if (value > peak) peak = value;
    }
    for (let r = 0; r < rows; r++) col[r] = peak ? col[r] / peak : 0;
    spec.push(col);
  }
  return spec;
}

function prototypeSpec(seed, cols, rows) {
  const rnd = hashRand(seed + ":spec");
  const spec = [];
  for (let c = 0; c < cols; c++) {
    const gate = Math.sin((c / cols) * Math.PI * 7.2) > -0.15 ? 1 : 0.12;
    const col = [];
    for (let r = 0; r < rows; r++) {
      const low = Math.exp(-Math.pow((r - 10) / 6, 2));
      const mid = 0.62 * Math.exp(-Math.pow((r - 22) / 5, 2));
      const air = 0.18 * Math.exp(-r / 16);
      col.push(Math.min(1, gate * (low + mid + air) * (0.5 + rnd() * 0.5)));
    }
    spec.push(col);
  }
  return spec;
}

function frame(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth;
  const cssH = canvas.clientHeight;
  if (cssW < 2 || cssH < 2) return null;
  canvas.width = Math.round(cssW * dpr);
  canvas.height = Math.round(cssH * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, cssW, cssH };
}

function playhead(ctx, x, top, height) {
  ctx.save();
  ctx.shadowColor = "rgba(103, 232, 249, 0.8)";
  ctx.shadowBlur = 8;
  ctx.strokeStyle = "#E0F2FE";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(x, top);
  ctx.lineTo(x, top + height);
  ctx.stroke();
  ctx.restore();
}

function drawBars(canvas, model) {
  const box = frame(canvas);
  if (!box) return;
  const { ctx, cssW, cssH } = box;
  ctx.fillStyle = "#0B1120";
  ctx.fillRect(0, 0, cssW, cssH);
  const plotW = Math.max(1, cssW - PAD_L - PAD_R);
  const plotH = Math.max(1, cssH - PAD_T - PAD_B);
  const yMid = PAD_T + plotH / 2;
  const duration = model.duration > 0 ? model.duration : 1;
  const gap = 4;
  const count = Math.max(80, Math.floor(plotW / gap));
  const peaks = model.peaks || prototypePeaks(model.seed, count);
  const clean = resample(peaks.clean, count);
  const noise = resample(peaks.noise, count);
  const mode = model.mode || "hybrid";
  const showNoise = mode !== "clean";
  const showClean = mode !== "noise";
  const bw = 2.5;
  const grad = ctx.createLinearGradient(0, PAD_T, 0, PAD_T + plotH);
  grad.addColorStop(0, "#38BDF8");
  grad.addColorStop(0.5, "#4F46E5");
  grad.addColorStop(1, "#38BDF8");

  ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
  ctx.fillStyle = "#64748B";
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (let i = 0; i < 5; i++) {
    const x = PAD_L + (i / 4) * plotW;
    ctx.fillText(clock((i / 4) * duration), i === 0 ? x + 12 : i === 4 ? x - 14 : x, cssH - 14);
  }

  for (let i = 0; i < count; i++) {
    const x = PAD_L + (i + 0.5) * (plotW / count) - bw / 2;
    if (showNoise) {
      const h = Math.max(2, noise[i] * (plotH * 0.92));
      ctx.fillStyle = mode === "orig" ? "rgba(244, 114, 182, 0.42)" : "rgba(251, 113, 133, 0.28)";
      roundBar(ctx, x - 0.5, yMid - h / 2, bw + 1, h);
    }
    if (showClean) {
      const h = Math.max(2, clean[i] * (plotH * 0.86));
      ctx.fillStyle = grad;
      ctx.globalAlpha = mode === "orig" ? 0.55 : 1;
      roundBar(ctx, x, yMid - h / 2, bw, h);
      ctx.globalAlpha = 1;
    }
  }
  const play = Math.max(0, Math.min(1, (model.current || 0) / duration));
  playhead(ctx, PAD_L + play * plotW, PAD_T, plotH);
}

function drawSpec(canvas, model) {
  const box = frame(canvas);
  if (!box) return;
  const { ctx, cssW, cssH } = box;
  const rows = 48;
  const duration = model.duration > 0 ? model.duration : 1;
  const plotW = Math.max(1, cssW - PAD_L - PAD_R);
  const plotH = Math.max(1, cssH - PAD_T - PAD_B);
  const cols = Math.max(64, Math.min(160, Math.floor(plotW)));
  const spec = model.spec && model.spec.length ? model.spec : prototypeSpec(model.seed, cols, rows);
  const fitted = spec.length === cols ? spec : spec.map((col) => col);
  const dpr = window.devicePixelRatio || 1;
  const data = ctx.createImageData(Math.max(1, Math.floor(plotW * dpr)), Math.max(1, Math.floor(plotH * dpr)));
  const mode = model.mode || "hybrid";
  for (let y = 0; y < data.height; y++) {
    const freq = 1 - y / Math.max(1, data.height - 1);
    const row = Math.min(rows - 1, Math.floor(freq * (rows - 1)));
    for (let x = 0; x < data.width; x++) {
      const colIndex = Math.min(fitted.length - 1, Math.floor((x / data.width) * fitted.length));
      let v = fitted[colIndex][row] || 0;
      if (mode === "clean") v *= freq < 0.72 ? 1 : 0.25;
      if (mode === "orig") v = Math.min(1, v + (freq > 0.55 ? 0.18 : 0));
      const [r, g, b] = heat(Math.pow(v, 0.85));
      const p = (y * data.width + x) * 4;
      data.data[p] = r;
      data.data[p + 1] = g;
      data.data[p + 2] = b;
      data.data[p + 3] = 255;
    }
  }
  ctx.fillStyle = "#0B1120";
  ctx.fillRect(0, 0, cssW, cssH);
  const plate = document.createElement("canvas");
  plate.width = data.width;
  plate.height = data.height;
  plate.getContext("2d").putImageData(data, 0, 0);
  ctx.drawImage(plate, PAD_L, PAD_T, plotW, plotH);
  ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
  ctx.fillStyle = "#94A3B8";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ["8 kHz", "4 kHz", "0"].forEach((label, i) => {
    ctx.fillText(label, PAD_L - 6, PAD_T + (i / 2) * plotH);
  });
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (let i = 0; i < 5; i++) {
    const x = PAD_L + (i / 4) * plotW;
    ctx.fillText(clock((i / 4) * duration), i === 0 ? x + 12 : i === 4 ? x - 14 : x, cssH - 14);
  }
  const play = Math.max(0, Math.min(1, (model.current || 0) / duration));
  playhead(ctx, PAD_L + play * plotW, PAD_T, plotH);
}

function resample(src, count) {
  if (!src || !src.length) return prototypePeaks("empty", count).clean;
  if (src.length === count) return src;
  const out = [];
  for (let i = 0; i < count; i++) {
    const p = (i / (count - 1)) * (src.length - 1);
    const a = Math.floor(p);
    const b = Math.min(src.length - 1, a + 1);
    out.push(src[a] * (1 - (p - a)) + src[b] * (p - a));
  }
  return out;
}

export function HybridWaveform({
  mode = "hybrid",
  onMode,
  showModes = false,
  chart = "",
  onChart,
  showCharts = false,
  noiseLabel = "Shovqin",
  height = 120,
  duration = 60,
  current = 0,
  seed = "lingvo",
  src = "",
  cuts = [],
  markers = [],
  onSeek,
  onMarker,
}) {
  const canvasRef = useRef(null);
  const boxRef = useRef(null);
  const [audioPeaks, setAudioPeaks] = useState(null);
  const [localMode, setLocalMode] = useState(mode || "hybrid");
  const [localChart, setLocalChart] = useState(chart || "fill");
  const view = mode || localMode;
  const chartView = chart || localChart;
  const drag = useRef(false);

  useEffect(() => { if (mode) setLocalMode(mode); }, [mode]);
  useEffect(() => { if (chart) setLocalChart(chart); }, [chart]);

  useEffect(() => {
    if (!src) { setAudioPeaks(null); return undefined; }
    let stop = false;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return undefined;
    const ctx = new Ctx();
    fetch(src)
      .then((res) => res.arrayBuffer())
      .then((buf) => ctx.decodeAudioData(buf))
      .then((audio) => {
        if (stop) return;
        const ch = audio.getChannelData(0);
        const n = 480;
        const step = Math.max(1, Math.floor(ch.length / n));
        const clean = [];
        const noise = [];
        for (let i = 0; i < n; i++) {
          let peak = 0;
          let rough = 0;
          let prev = 0;
          const base = i * step;
          const samples = Math.max(1, Math.floor(step / 4));
          for (let j = 0; j < step; j += 4) {
            const sample = ch[base + j] || 0;
            peak = Math.max(peak, Math.abs(sample));
            rough += Math.abs(sample - prev);
            prev = sample;
          }
          clean.push(Math.min(1, peak));
          noise.push(Math.min(1, rough / samples));
        }
        setAudioPeaks({ clean, noise, spec: coarseSpec(ch, audio.sampleRate) });
      })
      .catch(() => { if (!stop) setAudioPeaks(null); })
      .finally(() => { ctx.close().catch(() => {}); });
    return () => { stop = true; };
  }, [src]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const box = boxRef.current;
    if (!canvas || !box) return undefined;
    const paint = () => {
      const model = {
        mode: view, duration: Number(duration) || 0, current: Number(current) || 0,
        seed, peaks: audioPeaks, spec: audioPeaks && audioPeaks.spec, cuts,
      };
      if (chartView === "spec") drawSpec(canvas, model);
      else if (chartView === "bars") drawBars(canvas, model);
      else drawWave(canvas, model);
    };
    paint();
    const watch = new ResizeObserver(paint);
    watch.observe(box);
    return () => watch.disconnect();
  }, [view, chartView, duration, current, seed, audioPeaks, cuts]);

  function seekAt(event) {
    const canvas = canvasRef.current;
    if (!canvas || !onSeek) return;
    const rect = canvas.getBoundingClientRect();
    const plotW = Math.max(1, rect.width - PAD_L - PAD_R);
    const x = event.clientX - rect.left - PAD_L;
    const ratio = Math.max(0, Math.min(1, x / plotW));
    onSeek(ratio * (Number(duration) || 0));
  }

  function pickMode(next) {
    setLocalMode(next);
    if (onMode) onMode(next);
  }

  function pickChart(next) {
    setLocalChart(next);
    if (onChart) onChart(next);
  }

  const span = Number(duration) || 1;
  const modes = [["hybrid", "Gibrid"], ["clean", "Toza"], ["noise", noiseLabel || "Shovqin"]];
  return (
    <div style={{ background: "#090D16", border: "1px solid #1F2937", borderRadius: 10, overflow: "hidden" }}>
      {showCharts ? (
        <div style={{ display: "flex", justifyContent: "flex-end", padding: "8px 10px 0" }}>
          <div role="group" aria-label="Grafik turi" style={{ display: "flex", padding: 2, borderRadius: 8, background: "#111827", gap: 2 }}>
            {[["bars", "Toʻlqin"], ["spec", "Vadapad"]].map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={chartView === id}
                onClick={() => pickChart(id)}
                style={{
                  height: 26, padding: "0 10px", border: 0, borderRadius: 6, cursor: "pointer",
                  font: "600 12px Inter, sans-serif",
                  background: chartView === id ? "#FFFFFF" : "transparent",
                  color: chartView === id ? "#0F172A" : "#94A3B8",
                }}
              >{label}</button>
            ))}
          </div>
        </div>
      ) : null}
      {showModes ? (
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, padding: "8px 10px 0" }}>
          <div role="group" aria-label="Osillogramma rejimi" style={{ display: "flex", padding: 2, borderRadius: 6, background: "#111827", gap: 2 }}>
            {modes.map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={view === id}
                onClick={() => pickMode(id)}
                style={{
                  height: 26, padding: "0 10px", border: 0, borderRadius: 5, cursor: "pointer",
                  font: "600 12px Inter, sans-serif",
                  background: view === id ? "#FFFFFF" : "transparent",
                  color: view === id ? "#0F172A" : "#94A3B8",
                }}
              >{label}</button>
            ))}
          </div>
        </div>
      ) : null}
      <div ref={boxRef} style={{ position: "relative", height }}>
        <canvas
          ref={canvasRef}
          aria-label="Simmetrik osillogramma"
          style={{ width: "100%", height: "100%", display: "block", cursor: onSeek ? "pointer" : "default", touchAction: "none" }}
          onPointerDown={(event) => { drag.current = true; event.currentTarget.setPointerCapture(event.pointerId); seekAt(event); }}
          onPointerMove={(event) => { if (drag.current) seekAt(event); }}
          onPointerUp={() => { drag.current = false; }}
          onPointerCancel={() => { drag.current = false; }}
        />
        <div style={{ position: "absolute", left: PAD_L, right: PAD_R, top: 0, bottom: PAD_B, pointerEvents: "none" }}>
          {markers.map((marker) => {
            const left = Math.max(0, Math.min(1, (Number(marker.time) || 0) / span)) * 100;
            const comment = marker.kind === "comment";
            return (
              <button
                key={marker.id || marker.time}
                type="button"
                title={marker.label || ""}
                aria-label={marker.label || (comment ? "Izoh" : "Noaniq joy")}
                onClick={(event) => {
                  event.stopPropagation();
                  if (typeof marker.open === "function") marker.open();
                  else if (onMarker) onMarker(marker);
                }}
                style={{
                  position: "absolute", top: 2, left: left + "%", transform: "translateX(-50%)",
                  width: 14, height: 14, padding: 0, borderRadius: 7, cursor: "pointer", pointerEvents: "auto",
                  border: "2px solid #FFFFFF",
                  background: comment ? "#7C3AED" : "#F59E0B",
                }}
              />
            );
          })}
        </div>
      </div>
    </div>
  );
}
