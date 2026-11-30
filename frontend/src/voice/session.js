import { api } from "../api.js";
import { createEndpointer } from "./endpointer.js";
import { ARM_MS, CLIPS, LABEL, SESSION_MS, SILENCE_MS } from "./phrases.js";
import { encodeWav, resample, wavUrl } from "./wav.js";

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function readMs(text) {
  return Math.min(4200, Math.max(1100, text.length * 46));
}

function onlyAgent(text) {
  const word = text.trim().toLowerCase().replace(/[.!?]+$/g, "").replace(/ʻ/g, "'");
  return word === "agent" || word === "eyjent" || word === "ejent";
}

export async function startVoiceSession(onChange) {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("mikrofon yoʻq");
  const ctx = new AudioContext();
  await ctx.resume();
  const micAudio = { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true };
  async function openMic() {
    const next = await navigator.mediaDevices.getUserMedia({ audio: micAudio, video: false });
    const track = next.getAudioTracks()[0];
    if (track?.muted) {
      await new Promise((resolve) => {
        const done = () => {
          track.removeEventListener("unmute", done);
          resolve();
        };
        track.addEventListener("unmute", done);
        setTimeout(done, 700);
      });
    }
    if (track) {
      track.enabled = false;
      await delay(50);
      track.enabled = true;
    }
    return next;
  }
  let stream;
  try {
    stream = await openMic();
  } catch (err) {
    ctx.close();
    if (err && (err.name === "NotAllowedError" || err.name === "SecurityError")) {
      throw new Error("Mikrofon ruxsati berilmadi. Brauzerda mikrofon tugmasini bosing.");
    }
    throw err;
  }
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 2048;
  const sink = ctx.createGain();
  sink.gain.value = 0.0001;
  sink.connect(ctx.destination);
  const bins = new Float32Array(analyser.fftSize);
  let source = null;
  function attach(next) {
    try { source?.disconnect(); } catch (err) { /* eski oqim uziladi */ }
    source = ctx.createMediaStreamSource(next);
    source.connect(analyser);
    source.connect(sink);
    stream = next;
  }
  function peak() {
    analyser.getFloatTimeDomainData(bins);
    let sum = 0;
    for (let i = 0; i < bins.length; i++) sum += bins[i] * bins[i];
    return Math.sqrt(sum / Math.max(1, bins.length));
  }
  attach(stream);
  let loud = 0;
  for (let i = 0; i < 6; i++) {
    await delay(60);
    loud = Math.max(loud, peak());
  }
  if (loud === 0) {
    stream.getTracks().forEach((track) => track.stop());
    stream = await openMic();
    attach(stream);
  }

  let stopped = false;
  let mode = "mute";
  let playToken = 0;
  let playerNode = null;
  let turnId = 0;
  let activeAbort = null;
  let again = 0;
  let listenSince = 0;
  const state = { on: true, phase: "idle", face: "idle", greeted: false, lastExchange: 0, silenceTries: 0, label: LABEL.idle, detail: "", audioElement: null, micStream: stream };
  const wake = createEndpointer({ endMs: 450, minMs: 280, maxMs: 1100 });
  const listen = createEndpointer({ endMs: 1500, minMs: 400, maxMs: 12000 });

  const emit = () => { if (!stopped) onChange({ ...state }); };

  function clipForWake() {
    const now = Date.now();
    const recent = state.greeted && now - state.lastExchange < SESSION_MS;
    state.greeted = true;
    state.lastExchange = now;
    if (!recent) return CLIPS.greet;
    const clip = CLIPS.again[again % CLIPS.again.length];
    again += 1;
    return clip;
  }

  function bytesOf(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }

  async function playBuffer(arrayBuffer, face) {
    if (ctx.state === "suspended") await ctx.resume();
    const audioBuf = await ctx.decodeAudioData(arrayBuffer.slice(0));
    const player = ctx.createAnalyser();
    player.fftSize = 512;
    player.smoothingTimeConstant = 0.35;
    await new Promise((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        state.playbackAnalyser = null;
        resolve();
      };
      const node = ctx.createBufferSource();
      playerNode = node;
      node.buffer = audioBuf;
      node.connect(player);
      player.connect(ctx.destination);
      node.onended = done;
      state.playbackAnalyser = player;
      state.phase = "speaking";
      state.face = face || "speaking";
      state.label = LABEL.speaking;
      emit();
      node.start();
      setTimeout(done, audioBuf.duration * 1000 + 300);
    });
  }

  function hushChatMic() {
    try { window.__lingvoChat?.stopMic?.(); } catch (err) { /* chat mikrofoni yopiq */ }
  }

  function cancelTurn() {
    turnId += 1;
    try { activeAbort?.abort(); } catch (err) { /* so‘rov allaqachon tugagan */ }
    activeAbort = null;
    playToken += 1;
    try { playerNode?.stop(); } catch (err) { /* ijro allaqachon to‘xtagan */ }
    playerNode = null;
  }

  async function speak(clip, face, ownerTurn) {
    hushChatMic();
    const token = ++playToken;
    const owner = ownerTurn || turnId;
    state.playbackAnalyser = null;
    state.phase = "searching";
    state.face = face === "retry" ? "retry" : "thinking";
    state.label = LABEL.searching;
    emit();
    try {
      let raw = null;
      if (clip.text) {
        const res = await api.speak(clip.text);
        if (token !== playToken || owner !== turnId) return;
        if (res?.audio_wav_base64) raw = bytesOf(res.audio_wav_base64);
      }
      if (!raw && clip.src) {
        const res = await fetch(clip.src);
        if (res.ok) raw = await res.arrayBuffer();
      }
      if (raw && token === playToken && owner === turnId) await playBuffer(raw, face || "speaking");
    } catch (err) {
      const blocked = err && (err.name === "NotAllowedError" || err.name === "SecurityError");
      state.phase = "idle";
      state.face = "retry";
      state.label = blocked ? "Ovoz chiqarish bloklandi. Sahifada ovoz tugmasini bosing." : "Ovoz ijro etilmadi";
      state.playbackAnalyser = null;
      emit();
    }
  }

  async function kickMic() {
    const track = stream?.getAudioTracks?.()[0];
    if (!track || track.readyState !== "live") {
      try {
        const next = await openMic();
        attach(next);
        state.micStream = next;
      } catch (err) {
        /* mikrofon qayta ochilmadi */
      }
      return;
    }
    track.enabled = false;
    await delay(40);
    track.enabled = true;
  }

  function beginIdle() {
    mode = "wake";
    wake.reset();
    listen.reset();
    state.phase = "idle";
    state.face = "idle";
    state.label = LABEL.idle;
    state.detail = "";
    emit();
  }

  const HEAR = 0.018;
  let rec = [];
  let heard = false;
  let quietMs = 0;
  let speechMs = 0;

  function concatRec(parts) {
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

  function beginListen() {
    mode = "listen";
    rec = [];
    heard = false;
    quietMs = 0;
    speechMs = 0;
    listen.reset();
    listenSince = performance.now();
    state.phase = "listening";
    state.face = "listening";
    state.label = LABEL.listening;
    state.detail = "";
    emit();
  }

  function blip() {
    try {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = 740;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.12, ctx.currentTime + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.16);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.18);
    } catch (err) {
      /* qisqa signal chiqmasa ham javob matni aytiladi */
    }
  }

  async function onWake() {
    if (stopped || mode !== "wake") return;
    mode = "mute";
    wake.reset();
    state.silenceTries = 0;
    if (ctx.state === "suspended") ctx.resume();
    blip();
    await speak(clipForWake());
    if (stopped) return;
    await kickMic();
    if (stopped) return;
    hotMs = 0;
    await delay(250);
    if (!stopped) beginListen();
  }

  async function onSilence() {
    if (stopped || mode !== "listen") return;
    mode = "mute";
    if (state.silenceTries < 1) {
      state.silenceTries = 1;
      await speak(CLIPS.silence1);
      if (stopped) return;
      await kickMic();
      if (!stopped) beginListen();
      return;
    }
    await speak(CLIPS.silence2, "retry");
    if (stopped) return;
    await kickMic();
    if (!stopped) beginIdle();
  }

  async function onUnclear(detail) {
    if (stopped) return;
    mode = "mute";
    state.detail = detail || "";
    await speak(CLIPS.unclear, "retry");
    if (stopped) return;
    await kickMic();
    if (!stopped) beginListen();
  }

  async function finish(pcm) {
    if (stopped || mode !== "listen") return;
    const mine = turnId;
    const ctrl = new AbortController();
    activeAbort = ctrl;
    mode = "mute";
    state.phase = "thinking";
    state.face = "thinking";
    state.label = LABEL.searching;
    state.detail = "";
    emit();
    const hook = window.__lingvoChat;
    const ctxInfo = hook?.context?.() || { scope: "all", files: [], pinnedFile: "", sessionId: "" };
    hushChatMic();
    const form = new FormData();
    form.append("file", encodeWav(pcm, 16000), "sorov.wav");
    form.append("scope", ctxInfo.scope || "all");
    form.append("files", (ctxInfo.files || []).join("|"));
    form.append("source_filter", ctxInfo.pinnedFile || "");
    form.append("session_id", ctxInfo.sessionId || "");
    let body;
    try {
      body = await api.voiceTurn(form, ctrl.signal);
    } catch (err) {
      if (err?.name === "AbortError" || mine !== turnId) return;
      await onUnclear("");
      return;
    }
    if (stopped || mine !== turnId) return;
    const query = String(body?.query || "").trim();
    if (!query || (body?.reason && body.reason !== "denoise_offline")) {
      const detail = body?.stages?.stt?.online === false ? (body.stages.stt.detail || "Nutq xizmati ulangan emas") : "";
      await onUnclear(detail);
      return;
    }
    if (onlyAgent(query)) {
      mode = "wake";
      await onWake();
      return;
    }
    const override = await Promise.resolve(hook?.accept?.(body));
    state.lastExchange = Date.now();
    state.silenceTries = 0;
    const spoken = (body.paragraphs || []).map((para) => (Array.isArray(para) ? para.filter((part) => typeof part === "string").join(" ") : "")).join(" ").replace(/^Javob bilim bazasidagi parchalar asosida yozildi\.?\s*/, "").trim();
    const commandLine = typeof override === "string" ? override.trim() : "";
    if (commandLine) {
      await speak({ text: commandLine }, "speaking", mine);
    } else if (body.audio_wav_base64) {
      const rest = Array.isArray(body.follow_up) ? body.follow_up.filter(Boolean) : [];
      const upcoming = rest.map((line) => api.speak(line));
      const url = wavUrl(body.audio_wav_base64);
      await speak({ src: url, text: "" });
      URL.revokeObjectURL(url);
      for (const job of upcoming) {
        if (stopped || mine !== turnId) break;
        const ready = await job;
        const clip = ready?.audio_wav_base64;
        if (!clip || mine !== turnId) continue;
        const nextUrl = wavUrl(clip);
        await speak({ src: nextUrl, text: "" }, "speaking", mine);
        URL.revokeObjectURL(nextUrl);
      }
    } else if (spoken) {
      await speak({ text: spoken }, "speaking", mine);
    }
    if (stopped) return;
    await kickMic();
    if (!stopped) beginListen();
  }

  let noise = 0.004;
  let hotMs = 0;
  const timer = setInterval(() => {
    if (stopped) return;
    if (ctx.state === "suspended") ctx.resume();
    analyser.getFloatTimeDomainData(bins);
    let sum = 0;
    for (let i = 0; i < bins.length; i++) sum += bins[i] * bins[i];
    const level = Math.sqrt(sum / Math.max(1, bins.length));
    const ms = (bins.length / ctx.sampleRate) * 1000;
    if (mode === "wake") {
      const gate = Math.max(0.012, noise * 2.5);
      if (level > gate) {
        hotMs += ms;
        if (hotMs >= 450) onWake();
      } else {
        hotMs = 0;
        noise = noise * 0.9 + level * 0.1;
      }
      return;
    }
    if (mode !== "listen") return;
    const chunk = new Float32Array(bins);
    const scaled = resample(chunk, ctx.sampleRate, 16000);
    const pcm = scaled === chunk ? new Float32Array(chunk) : scaled;
    rec.push(pcm);
    const frameMs = (pcm.length / 16000) * 1000;
    if (level >= HEAR) {
      heard = true;
      quietMs = 0;
      speechMs += frameMs;
    } else if (heard) {
      quietMs += frameMs;
      if (quietMs >= 1800 && speechMs >= 450) {
        finish(concatRec(rec));
      }
    } else if (performance.now() - listenSince >= SILENCE_MS) {
      onSilence();
    }
  }, 40);

  beginIdle();

  return {
    listenNow() {
      if (stopped) return;
      if (state.phase === "speaking" || state.phase === "searching" || state.phase === "thinking") {
        cancelTurn();
        mode = "mute";
        beginListen();
        return;
      }
      if (mode === "listen") {
        finish(concatRec(rec));
        return;
      }
      beginListen();
    },
    stop() {
      stopped = true;
      playToken += 1;
      mode = "mute";
      clearInterval(timer);
      try { source.disconnect(); analyser.disconnect(); sink.disconnect(); } catch (err) { /* allaqachon uzilgan */ }
      stream.getTracks().forEach((track) => track.stop());
      ctx.close();
      onChange({ on: false, phase: "off", label: "", detail: "" });
    },
  };
}
