// ITU-R BS.1770-4 loudness and true-peak meter for the procedural audio
// verification gate.
//
// Integrated loudness: K-weighting (high-shelf pre-filter + RLB high-pass,
// coefficients from the BS.1770-4 analog prototypes for any sample rate),
// 400 ms blocks with 100 ms hop, -70 LUFS absolute gate and -10 LU relative
// gate. Channel weights are 1.0 (mono/stereo layout used by the fallback).
//
// True peak: 4x oversampling with a windowed-sinc polyphase interpolator
// (16 taps per phase); the max |sample| of the oversampled signal is the
// inter-sample peak.

const SHELF = { f0: 1681.974450955533, G: 3.999843853973347, Q: 0.7071752369554196 };
const RLB = { f0: 38.13547087602444, Q: 0.5003270373238773 };

/** BS.1770-4 K-weighting biquad coefficients for a given sample rate. */
export function kWeightingCoefficients(sampleRate) {
  const K1 = Math.tan(Math.PI * SHELF.f0 / sampleRate);
  const Vh = Math.pow(10, SHELF.G / 20);
  const Vb = Math.pow(Vh, 0.4996667741545416);
  const a01 = 1 + K1 / SHELF.Q + K1 * K1;
  const shelf = {
    b0: (Vh + Vb * K1 / SHELF.Q + K1 * K1) / a01,
    b1: 2 * (K1 * K1 - Vh) / a01,
    b2: (Vh - Vb * K1 / SHELF.Q + K1 * K1) / a01,
    a1: 2 * (K1 * K1 - 1) / a01,
    a2: (1 - K1 / SHELF.Q + K1 * K1) / a01,
  };
  const K2 = Math.tan(Math.PI * RLB.f0 / sampleRate);
  const a02 = 1 + K2 / RLB.Q + K2 * K2;
  const hp = {
    b0: 1 / a02,
    b1: -2 / a02,
    b2: 1 / a02,
    a1: 2 * (K2 * K2 - 1) / a02,
    a2: (1 - K2 / RLB.Q + K2 * K2) / a02,
  };
  return { shelf, hp };
}

function biquad(input, c) {
  const out = new Float64Array(input.length);
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (let i = 0; i < input.length; i++) {
    const x0 = input[i];
    const y0 = c.b0 * x0 + c.b1 * x1 + c.b2 * x2 - c.a1 * y1 - c.a2 * y2;
    out[i] = y0;
    x2 = x1; x1 = x0; y2 = y1; y1 = y0;
  }
  return out;
}

export function kWeight(samples, sampleRate) {
  const { shelf, hp } = kWeightingCoefficients(sampleRate);
  return biquad(biquad(samples, shelf), hp);
}

/**
 * Integrated loudness in LUFS. Requires at least one full 400 ms block; a
 * shorter clip has no defined programme loudness, so it throws rather than
 * returning a misleading number.
 */
export function integratedLufs(channels, sampleRate) {
  const blockSize = Math.round(0.4 * sampleRate);
  const hop = Math.round(0.1 * sampleRate);
  const len = channels[0].length;
  if (len < blockSize) {
    throw new Error(`integrated loudness needs at least 400 ms of audio (${len} < ${blockSize} samples)`);
  }
  const weighted = channels.map((ch) => kWeight(ch, sampleRate));
  const blocks = [];
  for (let start = 0; start + blockSize <= len; start += hop) {
    let power = 0;
    for (const w of weighted) {
      let sum = 0;
      for (let i = start; i < start + blockSize; i++) sum += w[i] * w[i];
      power += sum / blockSize;
    }
    blocks.push({ power, lufs: power > 0 ? -0.691 + 10 * Math.log10(power) : -Infinity });
  }
  const absGated = blocks.filter((b) => b.lufs > -70);
  if (absGated.length === 0) {
    return { lufs: -Infinity, blocks: { total: blocks.length, absGated: 0, gated: 0 } };
  }
  const absPower = absGated.reduce((s, b) => s + b.power, 0) / absGated.length;
  const threshold = -0.691 + 10 * Math.log10(absPower) - 10;
  const gated = absGated.filter((b) => b.lufs > threshold);
  const power = gated.reduce((s, b) => s + b.power, 0) / gated.length;
  return {
    lufs: power > 0 ? -0.691 + 10 * Math.log10(power) : -Infinity,
    blocks: { total: blocks.length, absGated: absGated.length, gated: gated.length },
  };
}

const OVERSAMPLE = 4;
const TAPS_PER_PHASE = 17;
const HALF = (TAPS_PER_PHASE - 1) / 2;

// Phase p interpolates the signal at t = i + p / OVERSAMPLE:
//   y(i, p) = sum_k taps[p][k] * x[i + HALF - k],  taps[p][k] = sinc(k - HALF + p/OVERSAMPLE) * window(k)
function buildPolyphase() {
  const phases = [];
  for (let p = 0; p < OVERSAMPLE; p++) {
    const taps = new Float64Array(TAPS_PER_PHASE);
    let sum = 0;
    for (let k = 0; k < TAPS_PER_PHASE; k++) {
      const x = k - HALF + p / OVERSAMPLE;
      const sinc = Math.abs(x) < 1e-12 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x);
      // Blackman window symmetric about the centre tap keeps stop-band low.
      const w = 0.42 + 0.5 * Math.cos((Math.PI * (k - HALF)) / HALF)
        + 0.08 * Math.cos((2 * Math.PI * (k - HALF)) / HALF);
      taps[k] = sinc * w;
      sum += taps[k];
    }
    for (let k = 0; k < TAPS_PER_PHASE; k++) taps[k] /= sum;
    phases.push(taps);
  }
  return phases;
}

const POLYPHASE = buildPolyphase();

/** Max |y| of the 4x-oversampled signal for one channel. */
function oversampledPeak(samples) {
  const n = samples.length;
  let peak = 0;
  for (let i = 0; i < n; i++) {
    const a = Math.abs(samples[i]);
    if (a > peak) peak = a;
  }
  for (let p = 1; p < OVERSAMPLE; p++) {
    const taps = POLYPHASE[p];
    for (let i = 0; i < n; i++) {
      let acc = 0;
      for (let k = 0; k < TAPS_PER_PHASE; k++) {
        const j = i + HALF - k;
        if (j >= 0 && j < n) acc += taps[k] * samples[j];
      }
      const a = Math.abs(acc);
      if (a > peak) peak = a;
    }
  }
  return peak;
}

/**
 * True peak in dBTP (4x oversampled) alongside the plain sample peak.
 * A silent signal reports -Infinity.
 */
export function truePeak(channels, sampleRate) {
  let peak = 0;
  let samplePeak = 0;
  for (const ch of channels) {
    const p = oversampledPeak(ch);
    if (p > peak) peak = p;
    for (let i = 0; i < ch.length; i++) {
      const a = Math.abs(ch[i]);
      if (a > samplePeak) samplePeak = a;
    }
  }
  const db = (v) => (v > 0 ? 20 * Math.log10(v) : -Infinity);
  void sampleRate;
  return { dbtp: db(peak), linear: peak, samplePeakDbtp: db(samplePeak) };
}
