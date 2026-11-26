function rms(samples) {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / Math.max(1, samples.length));
}

function flatness(samples) {
  const n = 32;
  let log = 0;
  let mean = 0;
  for (let k = 1; k < n / 2; k++) {
    let re = 0;
    let im = 0;
    for (let i = 0; i < n; i++) {
      const x = samples[Math.floor((i * samples.length) / n)] || 0;
      const ang = (2 * Math.PI * k * i) / n;
      re += x * Math.cos(ang);
      im -= x * Math.sin(ang);
    }
    const mag = Math.hypot(re, im) + 1e-8;
    log += Math.log(mag);
    mean += mag;
  }
  const bins = n / 2 - 1;
  const geo = Math.exp(log / bins);
  return geo / (mean / bins);
}

function concat(chunks) {
  let n = 0;
  chunks.forEach((c) => { n += c.length; });
  const out = new Float32Array(n);
  let o = 0;
  chunks.forEach((c) => { out.set(c, o); o += c.length; });
  return out;
}

function trimPreroll(chunks, rate, ms) {
  const keep = Math.floor((rate * ms) / 1000);
  const all = concat(chunks);
  if (all.length <= keep) return chunks;
  return [all.subarray(all.length - keep)];
}

export function createEndpointer({ endMs, minMs, maxMs }) {
  let preroll = [];
  let chunks = [];
  let speech = 0;
  let quiet = 0;
  let heard = false;
  let floor = 0.003;

  function reset() {
    preroll = [];
    chunks = [];
    speech = 0;
    quiet = 0;
    heard = false;
  }

  function push(samples, rate) {
    const ms = (samples.length / rate) * 1000;
    const level = rms(samples);
    const gate = Math.max(0.004, floor * 1.8);
    const voiced = level > gate;
    if (!voiced) floor = Math.min(floor * 0.96 + level * 0.04, level + 0.001);
    if (!heard) preroll = trimPreroll(preroll.concat([samples]), rate, 180);
    if (voiced) {
      if (!heard) chunks = preroll.slice();
      heard = true;
      speech += ms;
      quiet = 0;
      chunks.push(samples);
    } else if (heard) {
      quiet += ms;
      chunks.push(samples);
      if (quiet >= endMs) {
        const said = speech;
        const pcm = concat(chunks);
        reset();
        if (said >= minMs && said <= maxMs) return pcm;
        return null;
      }
    }
    if (speech > maxMs) {
      const pcm = concat(chunks);
      reset();
      return pcm;
    }
    return undefined;
  }

  return { push, reset, started: () => heard };
}
