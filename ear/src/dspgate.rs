//! Gate B3.2: the automated safety harness a generated `.cmajorpatch` /
//! Faust `.dsp` effect must pass before it may load into the live audio
//! graph. The harness consumes a render directory produced by the compile
//! toolchain (faustbench / cmajor run) holding five WAVs — `impulse`,
//! `silence`, `noise`, `stress6db`, `sweep` — plus `timing.txt`, one
//! process() duration in nanoseconds per 64-sample block. Fail closed:
//! a missing render or an unreadable timing file is a failed gate, never
//! a skipped one.

use crate::analyze::json_escape;
use crate::wav::{parse_wav, Wav};

/// Click/zipper bound for the parameter-sweep render: the largest
/// allowed sample-to-sample jump in full-scale units. A mid-level test
/// tone sweeps well under 0.1; a hard click is near 1.0.
pub const CLICK_MAX_STEP: f64 = 0.5;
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
/// 64 samples at 48 kHz, in nanoseconds.
const BLOCK_NS: f64 = 64.0 / 48000.0 * 1e9;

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

/// Run the full gate over a render directory and return the verdict doc
/// plus pass flag. `dir` is the render directory path (used only in the
/// emitted `render_dir` field); reads come from `read` so tests inject
/// files without touching disk.
pub fn evaluate(
    dir: &str,
    mut read: impl FnMut(&str) -> Result<Vec<u8>, String>,
    timing_text: &str,
    peak_limit: f64,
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
    // max_step alone drops NaN and skips an Inf'd pair.
    let sweep = match read("sweep.wav").and_then(|b| parse_wav(&b)) {
        Ok(w) => {
            let n = nan_inf_subnormal(&w);
            counts.push(format!("\"sweep\":{n}"));
            if n > 0 {
                bad.push(format!("sweep: {n} NaN/Inf/subnormal samples"));
            }
            max_step(&w)
        }
        Err(e) => {
            bad.push(format!("sweep: {e}"));
            counts.push("\"sweep\":null".into());
            f64::NAN
        }
    };
    if sweep.is_finite() && sweep > CLICK_MAX_STEP {
        bad.push(format!("sweep: click step {sweep:.3} > {CLICK_MAX_STEP}"));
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
            "{{\"render_dir\":\"{}\",\"nan_inf_subnormal\":{{{}}},\"dc_dbfs\":{},\"sweep_max_step\":{},\"stress_peak\":{},\"peak_limit\":{},\"cpu_mean_pct\":{},\"cpu_max_pct\":{},\"pass\":{},\"failures\":[{}]}}",
            json_escape(dir),
            counts.join(","),
            fmt_num(worst_dc),
            fmt_num(sweep),
            fmt_num(stress_peak),
            fmt_num(peak_limit),
            fmt_num(cpu_mean),
            fmt_num(cpu_max),
            pass,
            bad_json.join(",")
        ),
        pass,
    )
}
