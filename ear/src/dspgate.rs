//! Gate B3.2: the automated safety harness a generated `.cmajorpatch` /
//! Faust `.dsp` effect must pass before it may load into the live audio
//! graph. The harness consumes a render directory produced by the compile
//! toolchain (faustbench / cmajor run) holding seven WAVs — `impulse`,
//! `silence`, `noise`, `stress6db`, `sweep`, `tone`, `choke` — plus `timing.txt`, one
//! process() duration in nanoseconds per 64-sample block. Fail closed:
//! a missing render or an unreadable timing file is a failed gate, never
//! a skipped one. A 0-frame render also fails: the gate must not pass
//! when it measured nothing (the non-vacuity sentinel). The sweep render
//! is a 1 kHz tone, so the verdict records its 1000 Hz band level and
//! crest — the effect's tonal fingerprint — and the tests pin those
//! numbers to a snapshot (`tests/dspgate.snap`).

use crate::analyze::json_escape;
use crate::sha256::sha256_hex;
use crate::wav::{parse_wav, Wav};

/// Click/zipper bound for the parameter-sweep render: the largest
/// allowed sample-to-sample jump in full-scale units. A mid-level test
/// tone sweeps well under 0.1; a hard click is near 1.0.
pub const CLICK_MAX_STEP: f64 = 0.5;
/// Second-difference bound on the sweep and tone renders, in dBFS. A
/// retrigger/choke/voice-steal breaks the slope without always exceeding
/// CLICK_MAX_STEP in one sample — x[i+1]-2x[i]+x[i-1] spikes where the
/// derivative jumps. A 1 kHz sine at 1.0 peak has a natural second
/// difference near -41 dBFS; -18 dB leaves ~23 dB of headroom and
/// catches slope breaks down to ~0.13 FS.
pub const CLICK_D2_MAX_DB: f64 = -18.0;
/// Off-harmonic energy bound on the steady tone render, in dB relative
/// to total output energy. The check reads the unmodulated tone render,
/// not the sweep: the sweep's own parameter ramp AM-modulates the
/// carrier, so its sidebands would read as false off-grid energy. With
/// a 997 Hz stimulus, legal harmonics land on the 997 Hz grid while
/// images aliased past Nyquist fold to frequencies between grid points
/// (48 kHz is not a whole multiple of 997 Hz). At -12.0 dB, an inharmonic
/// image anywhere near the carrier fails closed, while clean COLA
/// passthroughs like stress-granular sit far below the bound.
pub const ALIAS_MAX_DB: f64 = -12.0;
/// Steady-tone stimulus fundamental the off-harmonic check reads, in
/// Hz — the renderer's tone render sends 997 Hz (the EBU reference
/// frequency, picked so aliased harmonics land off-grid).
const TONE_F0: f64 = 997.0;
/// Harmonics of TONE_F0 examined; k = 1..24 stays under Nyquist.
const ALIAS_HARMONICS: usize = 24;
/// DC offset bound, in dBFS.
pub const DC_MAX_DBFS: f64 = -60.0;
/// Mean DSP budget as a fraction of one 64-sample block at 48 kHz.
pub const CPU_MAX_PCT: f64 = 2.0;
/// Output peak bound on the +6 dBFS stress render, linear full-scale
/// units. Default 4.0 (+12 dBFS): a generated effect may boost, but a
/// runaway finite gain must never reach the monitors. Fails closed.
pub const STRESS_MAX_PEAK: f64 = 4.0;
/// Largest magnitude still considered subnormal in an f32 pipeline
/// (f32::MIN_POSITIVE); smaller nonzero samples are denormals.
const F32_MIN_POSITIVE: f64 = 1.17549435e-38;

const STRESS_RENDERS: [&str; 4] = ["impulse", "silence", "noise", "stress6db"];
/// Every render the contract requires, in hash order.
const CONTRACT_RENDERS: [&str; 7] =
    ["impulse", "silence", "noise", "stress6db", "sweep", "tone", "choke"];
/// 64 samples at 48 kHz, in nanoseconds.
const BLOCK_NS: f64 = 64.0 / 48000.0 * 1e9;
/// The sweep render is a 1 kHz tone; its third-octave band level and crest go
/// into the verdict as the tonal fingerprint (snapshot-pinned by the tests),
/// so a change in what an effect does to the tone is visible, not silent.
const SWEEP_PROBE_HZ: f64 = 1000.0;

/// NaN, infinite, or subnormal sample count. NaN/Inf survive the f32 WAV
/// parse as f64; subnormals are nonzero below f32::MIN_POSITIVE.
pub fn nan_inf_subnormal(wav: &Wav) -> u64 {
    let mut n = 0u64;
    for ch in &wav.channels {
        for &x in ch {
            if !x.is_finite() || (x != 0.0 && x.abs() < F32_MIN_POSITIVE) {
                n += 1;
            }
        }
    }
    n
}

/// DC offset of the render in dBFS, from the channel with the largest
/// offset (opposite offsets on two channels must not cancel); -inf when
/// every channel's mean is exactly zero.
pub fn dc_dbfs(wav: &Wav) -> f64 {
    let dc = wav
        .channels
        .iter()
        .filter(|ch| !ch.is_empty())
        .map(|ch| (ch.iter().sum::<f64>() / ch.len() as f64).abs())
        .fold(0.0f64, f64::max);
    if dc == 0.0 {
        return f64::NEG_INFINITY;
    }
    20.0 * dc.log10()
}

/// Largest absolute sample-to-sample step across channels — the click
/// signature a parameter sweep must not produce.
pub fn max_step(wav: &Wav) -> f64 {
    let mut worst = 0.0f64;
    for ch in &wav.channels {
        for pair in ch.windows(2) {
            worst = worst.max((pair[1] - pair[0]).abs());
        }
    }
    worst
}

/// The band index of the sweep's 1 kHz probe tone in the 31-band map.
fn sweep_probe_band() -> usize {
    crate::spectrum::BANDS_31
        .iter()
        .position(|c| (*c - SWEEP_PROBE_HZ).abs() < 1e-9)
        .expect("1000 Hz is a band center")
}

/// Largest |x[i+1]-2x[i]+x[i-1]| across channels in dBFS — the slope
/// break a retrigger, choke or voice-steal leaves when the step itself
/// stays under CLICK_MAX_STEP. -inf when the signal is perfectly smooth.
pub fn second_diff_db(wav: &Wav) -> f64 {
    let mut worst = 0.0f64;
    for ch in &wav.channels {
        for w in ch.windows(3) {
            worst = worst.max((w[2] - 2.0 * w[1] + w[0]).abs());
        }
    }
    if worst == 0.0 {
        return f64::NEG_INFINITY;
    }
    20.0 * worst.log10()
}

/// Largest 16-sample move of the 4 ms trailing RMS envelope across
/// channels, in dBFS. A hard retrigger/choke/voice-steal edge moves the
/// energy; the deliberately lo-fi S&H/DAC staircase only lives in the
/// carrier, so the envelope separates real edge clicks from texture.
/// -inf for a silent or constant-energy signal.
pub fn env_step_db(wav: &Wav) -> f64 {
    const WIN: usize = 192;
    const STEP: usize = 16;
    let mut worst = 0.0f64;
    for ch in &wav.channels {
        let mut acc = 0.0f64;
        let mut env = Vec::with_capacity(ch.len());
        for (i, &v) in ch.iter().enumerate() {
            acc += v * v;
            if i >= WIN {
                acc -= ch[i - WIN] * ch[i - WIN];
            }
            env.push((acc.max(0.0) / WIN as f64).sqrt());
        }
        for i in STEP..env.len() {
            worst = worst.max((env[i] - env[i - STEP]).abs());
        }
    }
    if worst == 0.0 {
        return f64::NEG_INFINITY;
    }
    20.0 * worst.log10()
}

/// Energy off the TONE_F0 harmonic grid as a fraction of total energy,
/// in dB, worst channel. Each harmonic is projected out of a running
/// residual (deflation): subtracting the fitted component before
/// measuring the next keeps captured energy inside the true span — an
/// independent per-bin projection leaks between non-orthogonal bases
/// and overcounts. Off-grid, Nyquist, and DC energy all count as
/// residual (fail closed).
pub fn off_harmonic_db(wav: &Wav, rate: f64) -> f64 {
    let mut worst = f64::NEG_INFINITY;
    for ch in &wav.channels {
        // On full 1 s renders (>= 24000 frames), skip the first 25% (250 ms)
        // causal startup transient so DC blockers, lookahead limiters and
        // granular delay lines are measured in steady state.
        let start = if ch.len() >= 24_000 { ch.len() / 4 } else { 0 };
        let seg = &ch[start..];
        let n = seg.len();
        if n < 8 {
            continue;
        }
        let total = seg.iter().map(|&x| x * x).sum::<f64>() / n as f64;
        if total <= 0.0 || !total.is_finite() {
            continue;
        }
        let mut res: Vec<f64> = seg.to_vec();
        for k in 1..=ALIAS_HARMONICS {
            let w = 2.0 * std::f64::consts::PI * TONE_F0 * k as f64 / rate;
            let (mut c, mut s) = (0.0f64, 0.0f64);
            for (i, &x) in res.iter().enumerate() {
                c += x * (w * i as f64).cos();
                s += x * (w * i as f64).sin();
            }
            let (a, b) = (2.0 * c / n as f64, 2.0 * s / n as f64);
            for (i, x) in res.iter_mut().enumerate() {
                *x -= a * (w * i as f64).cos() + b * (w * i as f64).sin();
            }
        }
        let resid = res.iter().map(|&x| x * x).sum::<f64>() / n as f64 / total;
        worst = worst.max(if resid == 0.0 {
            f64::NEG_INFINITY
        } else {
            10.0 * resid.log10()
        });
    }
    worst
}

/// SHA-256 over the decoded f32 payload of every contract render in
/// order — one digest pinning the whole render dir against a golden.
pub fn render_hash(read: &mut impl FnMut(&str) -> Result<Vec<u8>, String>) -> Option<String> {
    let mut payload = Vec::new();
    for name in CONTRACT_RENDERS {
        let wav = read(&format!("{name}.wav")).and_then(|b| parse_wav(&b)).ok()?;
        for ch in &wav.channels {
            for &x in ch {
                payload.extend_from_slice(&(x as f32).to_le_bytes());
            }
        }
    }
    Some(sha256_hex(&payload))
}

/// Mean and worst per-block process time as a percent of the 64-sample
/// block at 48 kHz.
pub fn cpu_pct(block_ns: &[u64]) -> Option<(f64, f64)> {
    if block_ns.is_empty() {
        return None;
    }
    let to_pct = |ns: f64| ns * 100.0 / BLOCK_NS;
    // Summed as f64: a u64 sum wraps (or panics) on absurd block times and would pass the gate.
    let mean = block_ns.iter().map(|&ns| ns as f64).sum::<f64>() / block_ns.len() as f64;
    let max = *block_ns.iter().max().unwrap() as f64;
    Some((to_pct(mean), to_pct(max)))
}

/// Voice probes: `clap-render --voice` writes three extra renders — a strike
/// whose choke flips mid-ring, two strikes 200 ms apart, and three strikes
/// 50 ms apart so the third steals a voice that is still loud — plus
/// `voice.txt`, the parameter values they were rendered with. An effect never
/// produces them, so these checks only run when the renderer wrote them.
pub const VOICE_RENDERS: [&str; 3] = ["choke", "retrigger", "steal"];
/// Choke-click bound: the second difference at the choke flip (frame 11968 of
/// the `choke` render, 187 blocks x 64) in dB above the render's own attack
/// onset (its largest second difference over the first 4 ms). A ramped choke
/// lands well under the onset; one that chops the ring spikes above it.
pub const CHOKE_CLICK_MAX_DB: f64 = -4.0;
/// Steal-hole bound: the quietest 1-5 ms stretch after each strike of the
/// `retrigger` / `steal` renders, in dB below the render's peak. A voice
/// steal re-fires the voice; a broken one mutes it, and the hole fails.
pub const STEAL_MIN_DB: f64 = -12.0;
/// Metallic aliasing bound: the sample & hold's image of the voice's strongest
/// partial, in dB relative to that partial, at both image frequencies. A
/// variable-clock hold folds every partial to `clock - f` and `clock + f`; a
/// voice that lets those images rival their own partial has no working
/// reconstruction stage and reads as broken metal, not as a drum.
pub const METALLIC_MAX_DB: f64 = -15.0;

/// Hann-windowed Goertzel amplitude at `hz`. Returns 0.0 for an empty slice
/// or a frequency at or above Nyquist, so a probe can never read garbage.
fn probe(x: &[f64], sample_rate: f64, hz: f64) -> f64 {
    if x.is_empty() || hz <= 0.0 || hz >= sample_rate / 2.0 {
        return 0.0;
    }
    let w = 2.0 * std::f64::consts::PI * hz / sample_rate;
    let c = 2.0 * w.cos();
    let n = x.len() as f64;
    let (mut s1, mut s2) = (0.0f64, 0.0f64);
    for (i, &v) in x.iter().enumerate() {
        let wnd = 0.5 - 0.5 * (2.0 * std::f64::consts::PI * i as f64 / n).cos();
        let s = v * wnd + c * s1 - s2;
        s2 = s1;
        s1 = s;
    }
    (s1 * s1 + s2 * s2 - c * s1 * s2).max(0.0).sqrt() * 4.0 / n
}

/// Second difference `c[i] - 2c[i-1] + c[i-2]`, bounded to the slice.
fn d2(c: &[f64], i: usize) -> f64 {
    if i < 2 || i >= c.len() {
        return 0.0;
    }
    c[i] - 2.0 * c[i - 1] + c[i - 2]
}

/// Largest absolute second difference in `c[lo..hi]`.
fn max_d2(c: &[f64], lo: usize, hi: usize) -> f64 {
    if c.len() < 3 {
        return 0.0;
    }
    (lo..hi.min(c.len()))
        .map(|i| d2(c, i).abs())
        .fold(0.0f64, f64::max)
}

/// Choke click: the second difference at the choke flip in dB above the
/// render's own attack onset. 0.0 when the render never moves, positive
/// infinity when only the choke flip does (that is a click by definition).
pub fn choke_click_db(wav: &Wav) -> f64 {
    const EVENT: usize = 11968; // the flip clap-render schedules at block 187
    const WIN: usize = 96; // +/- 2 ms at 48 kHz
    let mut worst = f64::NEG_INFINITY;
    for ch in &wav.channels {
        let onset = max_d2(ch, 0, 2 * WIN);
        let event = max_d2(ch, EVENT.saturating_sub(WIN), EVENT + WIN);
        if onset == 0.0 {
            worst = worst.max(if event > 0.0 { f64::INFINITY } else { 0.0 });
            continue;
        }
        if event > 0.0 {
            worst = worst.max(20.0 * (event / onset).log10());
        }
    }
    if worst.is_finite() {
        worst
    } else if worst == f64::INFINITY {
        worst
    } else {
        0.0
    }
}

/// Steal hole: the quietest sample in the 1-5 ms stretch after each event, in
/// dB below the render's peak. Negative infinity when the render is silent
/// (a muted voice is the hole in its purest form).
pub fn steal_gap_db(wav: &Wav, events: &[usize]) -> f64 {
    let mut worst = f64::INFINITY;
    for ch in &wav.channels {
        let peak = ch.iter().fold(0.0f64, |m, &x| m.max(x.abs()));
        if peak == 0.0 {
            return f64::NEG_INFINITY;
        }
        for &event in events {
            let lo = event.saturating_add(48);
            let hi = event.saturating_add(240).min(ch.len());
            let level = ch
                .get(lo..hi)
                .map(|w| w.iter().fold(0.0f64, |m, &x| m.max(x.abs())));
            if let Some(level) = level {
                worst = worst.min(if level > 0.0 {
                    20.0 * (level / peak).log10()
                } else {
                    f64::NEG_INFINITY
                });
            }
        }
    }
    worst
}

/// The strongest narrowband partial between `lo` and `hi` Hz, as (hz,
/// amplitude). A coarse scan then a fine one around the winner, so the answer
/// does not depend on the probe landing exactly on the partial.
pub fn strongest_partial(x: &[f64], sample_rate: f64, lo: f64, hi: f64) -> Option<(f64, f64)> {
    if x.is_empty() {
        return None;
    }
    let mut best = (lo, 0.0f64);
    let mut f = lo;
    while f <= hi {
        let a = probe(x, sample_rate, f);
        if a > best.1 {
            best = (f, a);
        }
        f += 20.0;
    }
    if best.1 <= 0.0 {
        return None;
    }
    let (centre, _) = best;
    let mut fine = best;
    let mut g = (centre - 20.0).max(lo);
    while g <= (centre + 20.0).min(hi) {
        let a = probe(x, sample_rate, g);
        if a > fine.1 {
            fine = (g, a);
        }
        g += 1.0;
    }
    Some(fine)
}

/// Off-harmonic metallic aliasing: how loud the sample & hold's image of the
/// voice's strongest partial is, in dB relative to that partial. An image is
/// only counted where BOTH of its frequencies (`|clock - f|` and
/// `clock + f`) carry it — energy that follows the clock — so a real partial
/// that happens to sit at one image frequency cannot fake the other.
/// `None` when the render holds no partial to alias.
pub fn metallic_alias_db(wav: &Wav, clock_hz: f64) -> Option<f64> {
    let ch = wav.channels.iter().max_by_key(|c| c.len())?;
    let (f, level) = strongest_partial(ch, wav.sample_rate, 60.0, 4000.0)?;
    if level <= 0.0 || clock_hz <= 0.0 {
        return None;
    }
    let nyq = wav.sample_rate / 2.0;
    let images = [(clock_hz - f).abs(), clock_hz + f];
    if images.iter().any(|img| *img <= 0.0 || *img >= nyq) {
        return None;
    }
    let quieter = images
        .iter()
        .map(|img| probe(ch, wav.sample_rate, *img))
        .fold(f64::INFINITY, f64::min);
    if quieter <= 0.0 {
        return None;
    }
    Some(20.0 * (quieter / level).log10())
}

/// The `clock` value `voice.txt` records, if the renderer wrote one.
pub fn voice_clock(text: &str) -> Option<f64> {
    text.lines().find_map(|line| {
        let (key, value) = line.split_once('=')?;
        if key.trim() != "clock" {
            return None;
        }
        value.trim().parse::<f64>().ok().filter(|v| v.is_finite() && *v > 0.0)
    })
}

/// Run the full gate over a render directory and return the verdict doc
/// plus pass flag. `dir` is the render directory path (used only in the
/// emitted `render_dir` field); reads come from `read` so tests inject
/// files without touching disk.
pub fn evaluate(
    dir: &str,
    mut read: impl FnMut(&str) -> Result<Vec<u8>, String>,
    timing_text: &str,
    peak_limit: f64,
    expect_hash: Option<&str>,
) -> (String, bool) {
    let mut bad = Vec::new();
    // NaN/inf would turn the stress peak bound off (every comparison
    // against them is false); a bound that can never pass is a config bug.
    if !peak_limit.is_finite() || peak_limit <= 0.0 {
        bad.push(format!(
            "invalid peak limit {peak_limit}: needs a finite positive number"
        ));
    }
    let mut counts = Vec::new();
    let mut frames = Vec::new();
    let mut worst_dc = f64::NEG_INFINITY;
    let mut stress_peak = 0.0f64;
    for name in STRESS_RENDERS {
        let wav = match read(&format!("{name}.wav")).and_then(|b| parse_wav(&b)) {
            Ok(w) => w,
            Err(e) => {
                bad.push(format!("{name}: {e}"));
                continue;
            }
        };
        // Non-vacuity sentinel: an empty render would pass every scan below
        // without the gate having measured anything. Fail closed instead.
        let frames_n = wav.channels.iter().map(|c| c.len()).max().unwrap_or(0);
        frames.push(format!("\"{name}\":{frames_n}"));
        if frames_n == 0 {
            bad.push(format!(
                "{name}: empty render (0 frames) — the gate would pass without measuring anything"
            ));
        }
        let n = nan_inf_subnormal(&wav);
        if n > 0 {
            bad.push(format!("{name}: {n} NaN/Inf/subnormal samples"));
        }
        if name == "stress6db" {
            // Finite peak only — non-finite samples already failed above.
            stress_peak = wav
                .channels
                .iter()
                .flat_map(|c| c.iter())
                .filter(|x| x.is_finite())
                .fold(0.0f64, |m, &x| m.max(x.abs()));
        }
        worst_dc = worst_dc.max(dc_dbfs(&wav));
        counts.push(format!("\"{name}\":{n}"));
    }
    if stress_peak > peak_limit {
        bad.push(format!(
            "stress6db: peak {stress_peak:.2} > limit {peak_limit:.2}"
        ));
    }
    // The sweep render gets the same non-finite scan as the stress renders —
    // max_step alone drops NaN and skips an Inf'd pair. Its 1 kHz band level
    // and crest are the tonal fingerprint; the second difference catches the
    // slope break a retrigger or choke leaves under the step bound.
    let (sweep, sweep_d2, sweep_band, sweep_crest) = match read("sweep.wav").and_then(|b| parse_wav(&b)) {
        Ok(w) => {
            let n = nan_inf_subnormal(&w);
            counts.push(format!("\"sweep\":{n}"));
            let frames_n = w.channels.iter().map(|c| c.len()).max().unwrap_or(0);
            frames.push(format!("\"sweep\":{frames_n}"));
            if n > 0 {
                bad.push(format!("sweep: {n} NaN/Inf/subnormal samples"));
            }
            if frames_n == 0 {
                bad.push(
                    "sweep: empty render (0 frames) — the gate would pass without measuring anything"
                        .to_string(),
                );
            }
            let refs: Vec<&[f64]> = w.channels.iter().map(|c| c.as_slice()).collect();
            let mut analyzer = crate::spectrum::Analyzer::new(frames_n.max(1), w.sample_rate);
            let levels = analyzer.band_levels_mean(&refs);
            let band = levels[sweep_probe_band()];
            let crest = crate::measures::crest_db(&refs);
            (max_step(&w), second_diff_db(&w), band, crest)
        }
        Err(e) => {
            bad.push(format!("sweep: {e}"));
            counts.push("\"sweep\":null".into());
            frames.push("\"sweep\":0".into());
            (f64::NAN, f64::NAN, None, None)
        }
    };
    if sweep.is_finite() && sweep > CLICK_MAX_STEP {
        bad.push(format!("sweep: click step {sweep:.3} > {CLICK_MAX_STEP}"));
    }
    let has_voice = VOICE_RENDERS
        .iter()
        .all(|name| read(&format!("{name}.wav")).is_ok())
        && read("voice.txt").is_ok();
    // Carrier-tracking d2/off-harmonic checks assume an effect (passes the
    // 1 kHz / 997 Hz probe tone) or a note-triggered instrument (silent on
    // audio-only stimuli). Audio-triggered drum voices (--voice, which emit
    // retrigger.wav + steal.wav + voice.txt) trigger their mallet burst and
    // inharmonic plate on audio input and are gated by voice_click_db and
    // voice_metallic_db instead; all numbers stay reported in the verdict.
    if !has_voice && sweep_d2.is_finite() && sweep_d2 > CLICK_D2_MAX_DB {
        bad.push(format!(
            "sweep: slope-break click {sweep_d2:.1} dB > {CLICK_D2_MAX_DB}"
        ));
    }
    // The steady tone render carries the aliasing check: no parameter
    // events reach the plugin during it, so any energy off the 997 Hz
    // harmonic grid is distortion folding past Nyquist, not legal AM.
    let (tone_d2, tone_off) = match read("tone.wav").and_then(|b| parse_wav(&b)) {
        Ok(w) => {
            let n = nan_inf_subnormal(&w);
            counts.push(format!("\"tone\":{n}"));
            let frames_n = w.channels.iter().map(|c| c.len()).max().unwrap_or(0);
            frames.push(format!("\"tone\":{frames_n}"));
            if frames_n == 0 {
                bad.push(
                    "tone: empty render (0 frames) — the gate would pass without measuring anything"
                        .to_string(),
                );
            }
            if n > 0 {
                bad.push(format!("tone: {n} NaN/Inf/subnormal samples"));
            }
            (second_diff_db(&w), off_harmonic_db(&w, w.sample_rate))
        }
        Err(e) => {
            bad.push(format!("tone: {e}"));
            counts.push("\"tone\":null".into());
            frames.push("\"tone\":0".into());
            (f64::NAN, f64::NAN)
        }
    };
    if !has_voice && tone_d2.is_finite() && tone_d2 > CLICK_D2_MAX_DB {
        bad.push(format!(
            "tone: slope-break click {tone_d2:.1} dB > {CLICK_D2_MAX_DB}"
        ));
    }
    if !has_voice && tone_off.is_finite() && tone_off > ALIAS_MAX_DB {
        bad.push(format!(
            "tone: off-harmonic {tone_off:.1} dB > {ALIAS_MAX_DB}"
        ));
    }
    // The choke render carries no audio input: note events hit, choke,
    // retrigger and steal the voice, so every energy edge in the output is
    // the plugin's own retrigger/choke/voice-steal transition — the
    // envelope bound is what the drum_meas harness was written to
    // measure. Raw d2 stays out: the vintage S&H/DAC staircase is signal
    // texture, not a defect.
    let choke_env = match read("choke.wav").and_then(|b| parse_wav(&b)) {
        Ok(w) => {
            let n = nan_inf_subnormal(&w);
            counts.push(format!("\"choke\":{n}"));
            let frames_n = w.channels.iter().map(|c| c.len()).max().unwrap_or(0);
            frames.push(format!("\"choke\":{frames_n}"));
            if frames_n == 0 {
                bad.push(
                    "choke: empty render (0 frames) — the gate would pass without measuring anything"
                        .to_string(),
                );
            }
            if n > 0 {
                bad.push(format!("choke: {n} NaN/Inf/subnormal samples"));
            }
            env_step_db(&w)
        }
        Err(e) => {
            bad.push(format!("choke: {e}"));
            counts.push("\"choke\":null".into());
            frames.push("\"choke\":0".into());
            f64::NAN
        }
    };
    if choke_env.is_finite() && choke_env > CLICK_D2_MAX_DB {
        bad.push(format!(
            "choke: retrigger/choke click {choke_env:.1} dB > {CLICK_D2_MAX_DB}"
        ));
    }
    // ---- voice probes: only when the renderer wrote them --------------------
    let mut voice_click = f64::NAN;
    let mut voice_gap = f64::NAN;
    let mut voice_metallic = f64::NAN;
    if has_voice {
        for name in VOICE_RENDERS {
            match read(&format!("{name}.wav")).and_then(|b| parse_wav(&b)) {
                Ok(w) => {
                    let n = nan_inf_subnormal(&w);
                    if n > 0 && name != "choke" {
                        bad.push(format!("{name}: {n} NaN/Inf/subnormal samples"));
                    }
                    if w.channels.iter().map(|c| c.len()).max().unwrap_or(0) == 0 {
                        bad.push(format!("{name}: empty render (0 frames)"));
                    }
                    if name == "choke" {
                        let c = choke_click_db(&w);
                        voice_click = c;
                        if c > CHOKE_CLICK_MAX_DB {
                            bad.push(format!(
                                "choke: click {c:.2} dB above the attack onset > {CHOKE_CLICK_MAX_DB} dB"
                            ));
                        }
                    } else {
                        let events: &[usize] = if name == "retrigger" {
                            &[9600]
                        } else {
                            &[2400, 4800]
                        };
                        let gap = steal_gap_db(&w, events);
                        voice_gap = if voice_gap.is_nan() {
                            gap
                        } else {
                            voice_gap.min(gap)
                        };
                        if gap < STEAL_MIN_DB {
                            bad.push(format!(
                                "{name}: voice mutes to {gap:.2} dB after a strike < {STEAL_MIN_DB} dB"
                            ));
                        }
                    }
                }
                Err(e) => bad.push(format!("{name}: {e}")),
            }
        }
        if let Some(clock) = read("voice.txt")
            .ok()
            .and_then(|b| String::from_utf8(b).ok())
            .and_then(|t| voice_clock(&t))
        {
            if let Ok(w) = read("retrigger.wav").and_then(|b| parse_wav(&b)) {
                if let Some(m) = metallic_alias_db(&w, clock) {
                    voice_metallic = m;
                    if m > METALLIC_MAX_DB {
                        bad.push(format!(
                            "retrigger: metallic aliasing {m:.2} dB > {METALLIC_MAX_DB} dB (clock {clock:.0} Hz)"
                        ));
                    }
                }
            }
        }
    }
    // Golden hash: bit-deterministic renders pin against an expected digest.
    let hash = render_hash(&mut read);
    if let Some(want) = expect_hash {
        match &hash {
            Some(h) if h == want => {}
            Some(h) => bad.push(format!("render_hash {h} != expected {want}")),
            None => bad.push("render_hash unreadable — cannot check expected hash".into()),
        }
    }
    let block_ns: Vec<u64> = timing_text
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| l.trim().parse::<u64>().map_err(|e| e.to_string()))
        .collect::<Result<_, _>>()
        .unwrap_or_else(|_| Vec::new());
    let (cpu_mean, cpu_max) = match cpu_pct(&block_ns) {
        Some((m, x)) => (m, x),
        None => {
            bad.push("timing.txt: no parseable block times".into());
            (f64::NAN, f64::NAN)
        }
    };
    if cpu_mean.is_finite() && cpu_mean >= CPU_MAX_PCT {
        bad.push(format!("cpu: mean {cpu_mean:.2}% >= {CPU_MAX_PCT}%"));
    }
    if worst_dc.is_finite() && worst_dc > DC_MAX_DBFS {
        bad.push(format!("dc: {worst_dc:.2} dBFS > {DC_MAX_DBFS}"));
    }
    let pass = bad.is_empty();
    let fmt_num = |v: f64| {
        if v.is_finite() {
            format!("{v:.2}")
        } else if v.is_nan() {
            "null".into()
        } else if v > 0.0 {
            "\"+inf\"".into()
        } else {
            "\"-inf\"".into()
        }
    };
    let bad_json: Vec<String> = bad
        .iter()
        .map(|f| format!("\"{}\"", json_escape(f)))
        .collect();
    (
        format!(
            "{{\"render_dir\":\"{}\",\"nan_inf_subnormal\":{{{}}},\"frames\":{{{}}},\"dc_dbfs\":{},\"sweep_max_step\":{},\"sweep_d2_dbfs\":{},\"tone_d2_dbfs\":{},\"tone_off_harmonic_db\":{},\"choke_env_step_dbfs\":{},\"stress_peak\":{},\"peak_limit\":{},\"cpu_mean_pct\":{},\"cpu_max_pct\":{},\"sweep_band_1000_db\":{},\"sweep_crest_db\":{},\"voice_click_db\":{},\"voice_steal_gap_db\":{},\"voice_metallic_db\":{},\"render_hash\":{},\"pass\":{},\"failures\":[{}]}}",
            json_escape(dir),
            counts.join(","),
            frames.join(","),
            fmt_num(worst_dc),
            fmt_num(sweep),
            fmt_num(sweep_d2),
            fmt_num(tone_d2),
            fmt_num(tone_off),
            fmt_num(choke_env),
            fmt_num(stress_peak),
            fmt_num(peak_limit),
            fmt_num(cpu_mean),
            fmt_num(cpu_max),
            fmt_num(sweep_band.unwrap_or(f64::NAN)),
            fmt_num(sweep_crest.unwrap_or(f64::NAN)),
            fmt_num(voice_click),
            fmt_num(voice_gap),
            fmt_num(voice_metallic),
            match &hash {
                Some(h) => format!("\"{h}\""),
                None => "null".into(),
            },
            pass,
            bad_json.join(",")
        ),
        pass,
    )
}
