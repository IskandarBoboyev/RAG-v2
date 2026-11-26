const HOP = 160;
const FRAME = 400;

function rms(frame) {
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
  return Math.sqrt(sum / frame.length);
}

function zcr(frame) {
  let n = 0;
  for (let i = 1; i < frame.length; i++) {
    if ((frame[i - 1] < 0) !== (frame[i] < 0)) n++;
  }
  return n / frame.length;
}

function bands(frame, rate) {
  const n = 64;
  const mags = new Float64Array(n / 2);
  for (let k = 1; k < n / 2; k++) {
    let re = 0;
    let im = 0;
    for (let i = 0; i < n; i++) {
      const x = frame[Math.floor((i * frame.length) / n)];
      const w = 0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (n - 1));
      const ang = (2 * Math.PI * k * i) / n;
      re += x * w * Math.cos(ang);
      im -= x * w * Math.sin(ang);
    }
    mags[k] = Math.hypot(re, im) + 1e-8;
  }
  const hz = rate / n;
  let low = 0;
  let mid = 0;
  let high = 0;
  let air = 0;
  let num = 0;
  let den = 0;
  for (let k = 1; k < mags.length; k++) {
    const f = k * hz;
    const m = mags[k];
    den += m;
    num += f * m;
    if (f < 700) low += m;
    else if (f < 1700) mid += m;
    else if (f < 3400) high += m;
    else air += m;
  }
  const total = low + mid + high + air + 1e-8;
  return { centroid: den ? num / den : 0, hi: (high + air) / total, low: low / total };
}

function framesOf(samples, rate) {
  const out = [];
  for (let i = 0; i + FRAME < samples.length; i += HOP) {
    const frame = samples.subarray ? samples.subarray(i, i + FRAME) : samples.slice(i, i + FRAME);
    const spec = bands(frame, rate);
    out.push({ rms: rms(frame), zcr: zcr(frame), centroid: spec.centroid, hi: spec.hi, low: spec.low });
  }
  return out;
}

function regionOf(frames) {
  if (frames.length < 8) return null;
  const levels = frames.map((f) => f.rms).sort((a, b) => a - b);
  const floor = levels[Math.floor(levels.length * 0.35)] || 0;
  const gate = Math.max(0.012, floor * 2.4);
  let start = -1;
  let end = -1;
  for (let i = 0; i < frames.length; i++) {
    if (frames[i].rms >= gate) {
      if (start < 0) start = i;
      end = i;
    }
  }
  if (start < 0) return null;
  start = Math.max(0, start - 1);
  end = Math.min(frames.length, end + 2);
  return frames.slice(start, end);
}

function sliceMean(frames) {
  const acc = { rms: 0, zcr: 0, centroid: 0, hi: 0, low: 0 };
  frames.forEach((f) => {
    acc.rms += f.rms;
    acc.zcr += f.zcr;
    acc.centroid += f.centroid;
    acc.hi += f.hi;
    acc.low += f.low;
  });
  const n = frames.length || 1;
  acc.rms /= n;
  acc.zcr /= n;
  acc.centroid /= n;
  acc.hi /= n;
  acc.low /= n;
  return acc;
}

function five(frames) {
  const out = [];
  for (let i = 0; i < 5; i++) {
    const a = Math.floor((frames.length * i) / 5);
    const b = Math.max(a + 1, Math.floor((frames.length * (i + 1)) / 5));
    out.push(sliceMean(frames.slice(a, b)));
  }
  return out;
}

export function agentScore(samples, rate = 16000) {
  const region = regionOf(framesOf(samples, rate));
  if (!region) return 0;
  const dur = region.length * (HOP / rate) * 1000;
  if (dur < 260 || dur > 1150) return 0;
  const s = five(region);
  const z = s.map((x) => x.zcr);
  const c = s.map((x) => x.centroid);
  const hi = s.map((x) => x.hi);
  let peak = 1;
  if (z[2] > z[1]) peak = 2;
  let score = 0;
  if (z[peak] > z[0] * 1.15 && z[peak] > z[3] * 1.1) score += 0.34;
  if (c[3] + 60 < c[0] && c[3] < c[peak]) score += 0.18;
  if (hi[peak] > hi[0] && hi[peak] > hi[3]) score += 0.16;
  const voiced = [0, 2, 3].filter((i) => z[i] < 0.17).length;
  if (voiced >= 2) score += 0.12;
  if (s[4].rms < s[2].rms * 0.92 || hi[4] > hi[3] * 1.15) score += 0.08;
  return score;
}

export const AGENT_THRESHOLD = 0.58;

export function hearsAgent(samples, rate = 16000) {
  return agentScore(samples, rate) >= AGENT_THRESHOLD;
}
