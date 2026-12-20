// Standalone procedural SFX/bed fallback for motion templates.
//
// Nothing here touches a sampler, a video GPU or a network: the layers are
// synthesised sample by sample into Float32Arrays on the CPU (the Web Audio
// API renders the same arrays through OfflineAudioContext / AudioBuffer in a
// browser), so an audio bed never competes with on-device inference for GPU
// memory.
//
// Two contract points are measured, not assumed (see verifyProceduralAudio):
//   - every SFX transient starts exactly one frame after its cut:
//     onset sample = round((cutFrame + 1) * sampleRate / fps);
//   - the mastered mix hits the template's integrated loudness target (default
//     -14 LUFS) with true peak at or under the ceiling (default -1 dBTP).
import { mulberry32, seededRange } from "./random.mjs";
import { integratedLufs, truePeak } from "./loudness.mjs";
import { encodeWav16, sha256Hex } from "./wav.mjs";

const PAD_PARTIALS = [
  { hz: 110.0, weight: 0.42 },
  { hz: 164.81, weight: 0.3 },
  { hz: 220.0, weight: 0.26 },
  { hz: 329.63, weight: 0.18 },
  { hz: 440.0, weight: 0.1 },
];

/** Symmetric fade-in/fade-out window (pad). */
function fadeWindow(n, fadeSamples) {
  const w = new Float64Array(n).fill(1);
  const f = Math.min(fadeSamples, Math.floor(n / 2));
  for (let i = 0; i < f; i++) {
    const g = 0.5 - 0.5 * Math.cos((Math.PI * i) / f);
    w[i] = g;
    w[n - 1 - i] = g;
  }
  return w;
}

/** Tail-only fade so a cue's attack ramp stays sample-exact at its start. */
function tailFade(n, fadeSamples) {
  const w = new Float64Array(n).fill(1);
  const f = Math.min(fadeSamples, n);
  for (let i = 0; i < f; i++) {
    w[n - 1 - i] = 0.5 - 0.5 * Math.cos((Math.PI * i) / f);
  }
  return w;
}

/** Deterministic soft pad: five detuned partials with slow seeded LFOs. */
export function synthesizePad({ sampleRate, samples, seed = 1, gain = 1 }) {
  const rng = mulberry32(seed);
  const out = new Float32Array(samples);
  const partials = PAD_PARTIALS.map((p, i) => ({
    hz: p.hz,
    weight: p.weight,
    phase: seededRange(rng, 0, 2 * Math.PI),
    lfoPhase: seededRange(rng, 0, 2 * Math.PI),
    lfoHz: 0.05 + i * 0.013,
    depth: 0.25 + 0.05 * i,
  }));
  let peak = 0;
  for (let i = 0; i < samples; i++) {
    const t = i / sampleRate;
    let acc = 0;
    for (const p of partials) {
      const lfo = 1 - p.depth * (0.5 + 0.5 * Math.sin(2 * Math.PI * p.lfoHz * t + p.lfoPhase));
      acc += p.weight * lfo * Math.sin(2 * Math.PI * p.hz * t + p.phase);
    }
    out[i] = acc;
    const a = Math.abs(acc);
    if (a > peak) peak = a;
  }
  const fade = fadeWindow(samples, Math.round(0.25 * sampleRate));
  const norm = peak > 0 ? gain / peak : 0;
  for (let i = 0; i < samples; i++) out[i] = out[i] * norm * fade[i];
  return out;
}

/**
 * A single transient cue. Sample 0 is the onset and is non-zero by
 * construction (the attack ramps (k+1)/attack), so an onset detector finds the
 * cue's first sample exactly. The carrier's seeded phase is kept away from
 * zero crossings so sample 0 is never 0.
 */
export function synthesizeHit({ sampleRate, freqHz = 660, seed = 1, gain = 1 }) {
  const rng = mulberry32(seed);
  const attack = Math.max(1, Math.round(0.002 * sampleRate));
  const decayTau = 0.06; // seconds
  const length = Math.round(0.35 * sampleRate);
  const out = new Float32Array(length);
  const phase = seededRange(rng, 0.2 * Math.PI, 0.8 * Math.PI);
  const phase2 = seededRange(rng, 0.2 * Math.PI, 0.8 * Math.PI);
  const fade = tailFade(length, Math.round(0.02 * sampleRate));
  for (let k = 0; k < length; k++) {
    const env = k < attack
      ? (k + 1) / attack
      : Math.exp(-(k - (attack - 1)) / (decayTau * sampleRate));
    const carrier = 0.7 * Math.sin((2 * Math.PI * freqHz * k) / sampleRate + phase)
      + 0.3 * Math.sin((4 * Math.PI * freqHz * k) / sampleRate + phase2);
    out[k] = gain * env * carrier * fade[k];
  }
  return { samples: out, attackSamples: attack };
}

/** Frame -> sample helpers used by both the renderer and the verification. */
export function frameToSample(frame, fps, sampleRate) {
  return Math.round((frame * sampleRate) / fps);
}

/**
 * Render the template's procedural audio layers: pad bed across the clip plus
 * one transient per cut, the transient starting one frame after the cut.
 */
export function renderProceduralAudio(template, { sampleRate = template.audio.sampleRate } = {}) {
  const { fps, frames } = template;
  const audio = template.audio;
  if (!audio) throw new Error("template has no audio section");
  const totalSamples = Math.round((frames * sampleRate) / fps);

  const bed = audio.bed
    ? synthesizePad({ sampleRate, samples: totalSamples, seed: audio.bed.seed, gain: audio.bed.gain ?? 1 })
    : new Float32Array(totalSamples);

  const sfx = new Float32Array(totalSamples);
  const hits = [];
  for (const cutFrame of audio.cuts) {
    const onsetFrame = cutFrame + 1;
    const onsetSample = frameToSample(onsetFrame, fps, sampleRate);
    const hit = synthesizeHit({
      sampleRate,
      freqHz: audio.hit?.freqHz ?? 660,
      seed: audio.hit?.seed ?? 1,
      gain: audio.hit?.gain ?? 1,
    });
    const room = totalSamples - onsetSample;
    if (room <= 0) {
      throw new Error(`cut at frame ${cutFrame}: 1-frame-post-cut transient starts at sample ${onsetSample}, past the clip end (${totalSamples})`);
    }
    const n = Math.min(hit.samples.length, room);
    for (let k = 0; k < n; k++) sfx[onsetSample + k] += hit.samples[k];
    hits.push({ cutFrame, onsetFrame, onsetSample, samples: hit.samples, attackSamples: hit.attackSamples });
  }

  const mix = new Float32Array(totalSamples);
  for (let i = 0; i < totalSamples; i++) mix[i] = bed[i] + sfx[i];

  return {
    sampleRate,
    fps,
    frames,
    totalSamples,
    cuts: hits.map((h) => ({ cutFrame: h.cutFrame, onsetFrame: h.onsetFrame, onsetSample: h.onsetSample })),
    hits,
    bed,
    sfx,
    mix,
  };
}

/** Scale a mix so its integrated loudness hits the target; report the peak. */
export function masterProceduralAudio(plan, targets) {
  const stereo = [plan.mix, new Float32Array(plan.mix)];
  const raw = integratedLufs(stereo, plan.sampleRate);
  if (!Number.isFinite(raw.lufs)) {
    throw new Error("procedural mix is silent: integrated loudness is undefined");
  }
  const gainDb = targets.integratedLufs - raw.lufs;
  const gain = Math.pow(10, gainDb / 20);
  const channels = [new Float32Array(plan.totalSamples), new Float32Array(plan.totalSamples)];
  for (let i = 0; i < plan.totalSamples; i++) {
    const v = plan.mix[i] * gain;
    channels[0][i] = v;
    channels[1][i] = v;
  }
  const lufs = integratedLufs(channels, plan.sampleRate);
  const peak = truePeak(channels, plan.sampleRate);
  return {
    gainDb,
    gain,
    channels,
    lufs: lufs.lufs,
    lufsBlocks: lufs.blocks,
    dbtp: peak.dbtp,
    samplePeakDbtp: peak.samplePeakDbtp,
    rawLufs: raw.lufs,
  };
}

function detectOnsets(sfx, totalSamples) {
  const onsets = [];
  let prevZero = true;
  for (let i = 0; i < totalSamples; i++) {
    const zero = sfx[i] === 0;
    if (!zero && prevZero) onsets.push(i);
    prevZero = zero;
  }
  return onsets;
}

/**
 * Render, master and measure the template's procedural audio. Returns a
 * report; `ok` is true only when every contract check passes.
 */
export function verifyProceduralAudio(template) {
  const audio = template.audio;
  if (!audio) throw new Error("template has no audio section");
  const failures = [];
  const plan = renderProceduralAudio(template);
  const mastered = masterProceduralAudio(plan, audio.targets);

  // --- loudness target -----------------------------------------------------
  const lufsDelta = mastered.lufs - audio.targets.integratedLufs;
  const loudnessOk = Math.abs(lufsDelta) <= audio.targets.toleranceLu;
  if (!loudnessOk) {
    failures.push(`integrated loudness ${mastered.lufs.toFixed(3)} LUFS is outside ${audio.targets.integratedLufs} ± ${audio.targets.toleranceLu} LU`);
  }

  // --- true peak ceiling ---------------------------------------------------
  const truePeakOk = mastered.dbtp <= audio.targets.truePeakDbtp;
  if (!truePeakOk) {
    failures.push(`true peak ${mastered.dbtp.toFixed(3)} dBTP exceeds the ${audio.targets.truePeakDbtp} dBTP ceiling (gain ${mastered.gainDb.toFixed(2)} dB)`);
  }

  // --- 1-frame-post-cut transient alignment --------------------------------
  // Onsets are detected on the rendered SFX layer (the bed-subtracted signal),
  // not read from the cue table: the first non-zero sample of each isolated
  // transient is the onset.
  const expected = plan.cuts.map((c) => c.onsetSample);
  const detected = detectOnsets(plan.sfx, plan.totalSamples);
  const alignment = plan.cuts.map((c, idx) => {
    const hit = plan.hits[idx];
    let peakOffset = 0;
    let peakVal = -1;
    const stop = Math.min(plan.totalSamples, c.onsetSample + hit.samples.length);
    for (let i = c.onsetSample; i < stop; i++) {
      const a = Math.abs(plan.sfx[i]);
      if (a > peakVal) {
        peakVal = a;
        peakOffset = i - c.onsetSample;
      }
    }
    const detectedSample = detected[idx] ?? null;
    const ok = detectedSample === c.onsetSample && detected.length === expected.length;
    if (!ok) {
      failures.push(`cut frame ${c.cutFrame}: expected transient onset at sample ${c.onsetSample} (frame ${c.onsetFrame}), detected ${detectedSample}`);
    }
    return {
      cutFrame: c.cutFrame,
      expectedOnsetFrame: c.onsetFrame,
      offsetFrames: (c.onsetSample * plan.fps) / plan.sampleRate - c.cutFrame,
      expectedOnsetSample: c.onsetSample,
      detectedOnsetSample: detectedSample,
      peakOffsetSamples: peakOffset,
      peakOffsetFrames: (peakOffset * plan.fps) / plan.sampleRate,
      ok,
    };
  });
  const alignmentOk = alignment.every((a) => a.ok) && detected.length === expected.length;
  if (detected.length !== expected.length) {
    failures.push(`expected ${expected.length} transients, detected ${detected.length}`);
  }

  const wav = encodeWav16(mastered.channels, plan.sampleRate);
  return {
    ok: failures.length === 0,
    failures,
    checks: {
      loudness: {
        ok: loudnessOk,
        lufs: mastered.lufs,
        targetLufs: audio.targets.integratedLufs,
        toleranceLu: audio.targets.toleranceLu,
        delta: lufsDelta,
        blocks: mastered.lufsBlocks,
      },
      truePeak: {
        ok: truePeakOk,
        dbtp: mastered.dbtp,
        samplePeakDbtp: mastered.samplePeakDbtp,
        ceilingDbtp: audio.targets.truePeakDbtp,
      },
      transientAlignment: { ok: alignmentOk, cuts: alignment },
    },
    render: {
      sampleRate: plan.sampleRate,
      fps: plan.fps,
      frames: plan.frames,
      totalSamples: plan.totalSamples,
      gainDb: mastered.gainDb,
      wavBytes: wav.length,
      wavSha256: sha256Hex(wav),
    },
    wav,
  };
}

/**
 * Web Audio API playback: wrap the rendered channels in an AudioBuffer and
 * schedule them through the context's graph. `ctx` is an AudioContext or an
 * OfflineAudioContext (for OfflineAudioContext, await ctx.startRendering()).
 */
export function scheduleWebAudio(ctx, { sampleRate, channels, gain = 1, when = 0 }) {
  const buffer = ctx.createBuffer(channels.length, channels[0].length, sampleRate);
  channels.forEach((ch, i) => buffer.getChannelData(i).set(ch));
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  const g = ctx.createGain();
  g.gain.value = gain;
  source.connect(g);
  g.connect(ctx.destination);
  source.start(when);
  return { source, gain: g, buffer };
}
