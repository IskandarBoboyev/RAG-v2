import { Mp3Encoder } from "@breezystack/lamejs";
import { encodeWav, resample } from "../voice/wav.js";

const DEMO = [5, 2, 9, 1, 6, 4, 11, 2, 7, 1, 8, 3, 6, 2, 10, 1, 5, 3, 9, 2, 7, 1, 6, 2];

export function timelinePieces(state) {
  const dur = Number(state.durSec) > 0 ? Number(state.durSec) : 760;
  if (Array.isArray(state.cutSegs) && state.cutSegs.length) {
    const speech = state.cutSegs
      .map((seg) => ({ start: Math.max(0, Number(seg.start) || 0), end: Math.max(0, Number(seg.end) || 0) }))
      .filter((seg) => seg.end > seg.start + 0.02)
      .sort((a, b) => a.start - b.start);
    const list = [];
    let cursor = 0;
    speech.forEach((seg) => {
      const start = Math.min(seg.start, dur);
      const end = Math.min(seg.end, dur);
      if (start > cursor + 0.05) list.push({ speech: false, start: cursor, end: start });
      if (end > start) list.push({ speech: true, start, end });
      cursor = Math.max(cursor, end);
    });
    if (dur - cursor > 0.05) list.push({ speech: false, start: cursor, end: dur });
    return { duration: dur, list };
  }
  const units = DEMO.reduce((sum, n) => sum + n, 0);
  let cursor = 0;
  const list = DEMO.map((d, i) => {
    const start = (cursor / units) * dur;
    cursor += d;
    return { speech: i % 2 === 0, start, end: (cursor / units) * dur };
  });
  return { duration: dur, list };
}

export function cutMap(pieces) {
  return {
    davomiylik: Number(pieces.duration.toFixed(2)),
    bolaklar: pieces.list.map((part) => ({
      tur: part.speech ? "nutq" : "pauza",
      boshlanish: Number(part.start.toFixed(2)),
      tugash: Number(part.end.toFixed(2)),
    })),
  };
}

function demoPieces(seconds) {
  const units = DEMO.reduce((sum, n) => sum + n, 0);
  let cursor = 0;
  const list = DEMO.map((d, i) => {
    const start = (cursor / units) * seconds;
    cursor += d;
    return { speech: i % 2 === 0, start, end: (cursor / units) * seconds };
  });
  return { duration: seconds, list };
}

export function synthDemo(rate, seconds, noisy) {
  const n = Math.floor(rate * seconds);
  const out = new Float32Array(n);
  const pieces = demoPieces(seconds);
  pieces.list.forEach((part) => {
    const a = Math.floor((part.start / seconds) * n);
    const b = Math.min(n, Math.floor((part.end / seconds) * n));
    for (let i = a; i < b; i++) {
      const t = i / rate;
      if (!part.speech) {
        out[i] = (Math.random() * 2 - 1) * (noisy ? 0.05 : 0.008);
      } else {
        const env = 0.45 + 0.55 * Math.abs(Math.sin(t * 14));
        const voice = Math.sin(2 * Math.PI * 170 * t) * 0.34 + Math.sin(2 * Math.PI * 340 * t) * 0.12;
        const hiss = (Math.random() * 2 - 1) * (noisy ? 0.16 : 0.02);
        out[i] = (voice * env + hiss) * 0.75;
      }
    }
  });
  return out;
}

export function applyCuts(channel, pieces, keepSec, sampleRate) {
  const total = channel.length;
  const dur = pieces.duration || 1;
  const keep = Math.max(0, Math.floor(keepSec * sampleRate));
  const chunks = [];
  let len = 0;
  pieces.list.forEach((part) => {
    if (!part.speech) return;
    const a = Math.max(0, Math.min(total, Math.floor((part.start / dur) * total)));
    const b = Math.max(a, Math.min(total, Math.floor((part.end / dur) * total)));
    chunks.push(channel.subarray(a, b));
    len += b - a;
    if (keep) {
      chunks.push(new Float32Array(keep));
      len += keep;
    }
  });
  const out = new Float32Array(Math.max(1, len));
  let offset = 0;
  chunks.forEach((chunk) => {
    out.set(chunk, offset);
    offset += chunk.length;
  });
  return out;
}

function pcm16(samples) {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i] || 0));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

function encodeMp3(samples, rate) {
  const encoder = new Mp3Encoder(1, rate, 192);
  const pcm = pcm16(samples);
  const parts = [];
  for (let i = 0; i < pcm.length; i += 1152) {
    const chunk = encoder.encodeBuffer(pcm.subarray(i, i + 1152));
    if (chunk && chunk.length) parts.push(chunk);
  }
  const end = encoder.flush();
  if (end && end.length) parts.push(end);
  return new Blob(parts, { type: "audio/mpeg" });
}

export function encodeTrack(samples, fromRate, rate, type) {
  const pcm = resample(samples, fromRate, rate);
  if (type === "mp3") {
    try {
      return { blob: encodeMp3(pcm, rate), ext: "mp3", note: "" };
    } catch (err) {
      return { blob: encodeWav(pcm, rate), ext: "wav", note: "MP3 kodlanmadi — WAV saqlandi" };
    }
  }
  if (type === "flac") {
    return { blob: encodeWav(pcm, rate), ext: "wav", note: "FLAC kodlovchi yoʻq — shu chastotadagi WAV saqlandi" };
  }
  return { blob: encodeWav(pcm, rate), ext: "wav", note: "" };
}

function crc32(data) {
  let c = ~0;
  for (let i = 0; i < data.length; i++) {
    c ^= data[i];
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1));
  }
  return ~c >>> 0;
}

export function zipStore(files) {
  const parts = [];
  const central = [];
  let offset = 0;
  files.forEach((file) => {
    const name = new TextEncoder().encode(file.name);
    const data = file.data;
    const crc = crc32(data);
    const local = new Uint8Array(30 + name.length);
    const view = new DataView(local.buffer);
    view.setUint32(0, 0x04034b50, true);
    view.setUint16(4, 20, true);
    view.setUint32(14, crc, true);
    view.setUint32(18, data.length, true);
    view.setUint32(22, data.length, true);
    view.setUint16(26, name.length, true);
    local.set(name, 30);
    parts.push(local, data);
    const cen = new Uint8Array(46 + name.length);
    const cv = new DataView(cen.buffer);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, data.length, true);
    cv.setUint32(24, data.length, true);
    cv.setUint16(28, name.length, true);
    cv.setUint32(42, offset, true);
    cen.set(name, 46);
    central.push(cen);
    offset += local.length + data.length;
  });
  const cenSize = central.reduce((sum, part) => sum + part.length, 0);
  const end = new Uint8Array(22);
  const ev = new DataView(end.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, files.length, true);
  ev.setUint16(10, files.length, true);
  ev.setUint32(12, cenSize, true);
  ev.setUint32(16, offset, true);
  return new Blob([...parts, ...central, end], { type: "application/zip" });
}

export async function trimPlaybackUrl(url, state) {
  const loaded = await loadChannel(url);
  const pieces = timelinePieces({ ...state, durSec: loaded.dur || state.durSec });
  const channel = applyCuts(loaded.ch, pieces, 0.2, loaded.rate);
  return {
    url: URL.createObjectURL(encodeWav(channel, loaded.rate)),
    duration: channel.length / Math.max(1, loaded.rate),
  };
}

export async function loadChannel(url) {
  const ctx = new AudioContext();
  const data = await (await fetch(url)).arrayBuffer();
  const audio = await ctx.decodeAudioData(data.slice(0));
  const ch = audio.getChannelData(0).slice();
  const rate = audio.sampleRate;
  const dur = audio.duration;
  await ctx.close();
  return { ch, rate, dur };
}

export function sourceSamples(kind, channel, sampleRate, pieces) {
  if (kind === "trim") return applyCuts(channel, pieces, 0.2, sampleRate);
  return channel;
}

export function demoSamples(kind) {
  const rate = 16000;
  const seconds = 16;
  const channel = synthDemo(rate, seconds, kind === "orig");
  const pieces = demoPieces(seconds);
  return {
    channel: kind === "trim" ? applyCuts(channel, pieces, 0.2, rate) : channel,
    rate,
    pieces,
  };
}
