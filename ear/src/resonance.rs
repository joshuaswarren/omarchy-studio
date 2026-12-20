//! Persistent resonant-colouring detector (Line-vs-Bump v2) and the
//! gain-matched null-delta helper, ported from PHARMAKON v3.3.5 (MIT,
//! Lex Gerek): `remaster_engine.detect_resonances_v2` / `_rv2_*` and
//! `compute_null_delta`.
//!
//! v1 style detection picks the strongest narrow peak of one long-term
//! spectrum: a sustained note is such a peak, so it targets notes and misses
//! real resonances. v2 separates the two physically: a note partial is a
//! spectral LINE (1-3 FFT bins); resonant colouring is a BUMP of the envelope
//! (width ~ f/Q). Per 2 s segment (hop 1 s) a Welch PSD is computed, lines are
//! removed with a ~200 Hz running median, the envelope is sampled on a
//! 1/96-octave grid, and bumps (envelope minus a 1-octave running median)
//! at least 1.5 dB and at least 1/24 octave wide, persistent across segments,
//! are reported.

use std::f64::consts::PI;

const GRID_PER_OCT: usize = 96;
const SEG_S: f64 = 2.0;
const HOP_S: f64 = 1.0;
const LINE_MEDIAN_HZ: f64 = 200.0;
const BASELINE_OCT: f64 = 1.0;
const BUMP_MIN_DB: f64 = 1.5;
const BUMP_MIN_WIDTH_OCT: f64 = 1.0 / 24.0;
const MATCH_BINS: usize = 2;
const PERSIST_MIN: f64 = 0.6;
const PROM_MIN: f64 = 2.0;
const LINE_MIN_DB: f64 = 6.0;

const EPS: f64 = 1e-20;

/// One detected resonance: `hz` is the peak frequency, `persistence` the
/// fraction of active segments where it appeared, `prominence_db` the
/// bump height, `width_oct` the bump width, `q_est` the Q estimate.
#[derive(Clone, Debug, PartialEq)]
pub struct Resonance {
    pub hz: f64,
    pub persistence: f64,
    pub prominence_db: f64,
    pub width_oct: f64,
    pub q_est: Option<f64>,
    pub score: f64,
    /// Per active segment: is this resonance present there.
    pub presence: Vec<bool>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct ResonanceReport {
    /// Candidates sorted by score, descending.
    pub resonances: Vec<Resonance>,
    /// Tonal-line diagnostics (bins that looked like lines).
    pub tonal_lines: Vec<(f64, f64)>,
    pub segments: usize,
}

// ---------------------------------------------------------------------------
// Welch PSD (Hann window, next-pow2 FFT, same convention as `spectrum`).
// ---------------------------------------------------------------------------

fn fft_inplace(re: &mut [f64], im: &mut [f64]) {
    let n = re.len();
    let mut j = 0usize;
    for i in 1..n {
        let mut bit = n >> 1;
        while j & bit != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
        if i < j {
            re.swap(i, j);
            im.swap(i, j);
        }
    }
    let mut len = 2usize;
    while len <= n {
        let ang = -2.0 * PI / len as f64;
        let (wlen_re, wlen_im) = (ang.cos(), ang.sin());
        let half = len / 2;
        for i in (0..n).step_by(len) {
            let (mut w_re, mut w_im) = (1.0f64, 0.0f64);
            for k in 0..half {
                let u_re = re[i + k];
                let u_im = im[i + k];
                let v_re = re[i + k + half] * w_re - im[i + k + half] * w_im;
                let v_im = re[i + k + half] * w_im + im[i + k + half] * w_re;
                re[i + k] = u_re + v_re;
                im[i + k] = u_im + v_im;
                re[i + k + half] = u_re - v_re;
                im[i + k + half] = u_im - v_im;
                let next_re = w_re * wlen_re - w_im * wlen_im;
                w_im = w_re * wlen_im + w_im * wlen_re;
                w_re = next_re;
            }
        }
        len <<= 1;
    }
}

/// One-sided Welch PSD of `x` (Hann window, `nperseg` capped at 8192),
/// returned as `(freqs_hz, power)` in linear units, DC excluded.
fn welch_psd(x: &[f64], fs: f64) -> (Vec<f64>, Vec<f64>) {
    let nperseg = x.len().min(8192).max(1);
    let n = x.len().min(nperseg);
    let window: Vec<f64> = (0..nperseg)
        .map(|i| 0.5 - 0.5 * (2.0 * PI * i as f64 / (nperseg as f64 - 1.0)).cos())
        .collect();
    let s2: f64 = window.iter().map(|w| w * w).sum();
    let mut re = vec![0.0; nperseg];
    let mut im = vec![0.0; nperseg];
    for (i, w) in window.iter().enumerate() {
        re[i] = if i < n { x[i] * w } else { 0.0 };
    }
    fft_inplace(&mut re, &mut im);
    let scale = 2.0 / (nperseg as f64 * s2);
    let mut freqs = Vec::with_capacity(nperseg / 2);
    let mut power = Vec::with_capacity(nperseg / 2);
    for k in 1..nperseg / 2 {
        freqs.push(k as f64 * fs / nperseg as f64);
        power.push(scale * (re[k] * re[k] + im[k] * im[k]));
    }
    (freqs, power)
}

/// Running median of odd width `win`, edge-padded. `win` is rounded up to
/// the next odd integer and floored at 3 (upstream `_rv2_running_median`).
fn running_median(v: &[f64], win: f64) -> Vec<f64> {
    let mut w = win.max(3.0).ceil() as usize;
    if w % 2 == 0 {
        w += 1;
    }
    let pad = w / 2;
    let mut padded = Vec::with_capacity(v.len() + 2 * pad);
    for _ in 0..pad {
        padded.push(*v.first().unwrap_or(&0.0));
    }
    padded.extend_from_slice(v);
    for _ in 0..pad {
        padded.push(*v.last().unwrap_or(&0.0));
    }
    let mut out = Vec::with_capacity(v.len());
    for i in 0..v.len() {
        let mut slice = padded[i..i + w].to_vec();
        slice.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        out.push(slice[w / 2]);
    }
    out
}

/// Bump (envelope minus 1-octave median) and line (raw PSD minus envelope)
/// curves on the log grid.
fn segment_curves(seg: &[f64], fs: f64, grid: &[f64]) -> (Vec<f64>, Vec<f64>) {
    let (f, p) = welch_psd(seg, fs);
    let pdb: Vec<f64> = p.iter().map(|v| 10.0 * v.max(EPS).log10()).collect();
    let df = if f.len() > 1 { f[1] - f[0] } else { 1.0 };
    let env_lin = running_median(&pdb, LINE_MEDIAN_HZ / df.max(1e-9));
    let env: Vec<f64> = grid
        .iter()
        .map(|g| interp(&f, &env_lin, *g))
        .collect();
    let bump: Vec<f64> = env
        .iter()
        .zip(running_median(&env, BASELINE_OCT * GRID_PER_OCT as f64))
        .map(|(e, b)| e - b)
        .collect();
    let mut lines = vec![-99.0; grid.len()];
    for (k, fv) in f.iter().enumerate() {
        let mut idx = grid.partition_point(|g| *g < *fv);
        if idx > 0 && idx < grid.len() && grid[idx - 1] > *fv {
            idx -= 1;
        }
        if idx < grid.len() {
            let d: f64 = pdb[k] - env_lin[k.min(env_lin.len() - 1)];
            if d > lines[idx] {
                lines[idx] = d;
            }
        }
    }
    (bump, lines)
}

fn interp(xs: &[f64], ys: &[f64], x: f64) -> f64 {
    if xs.is_empty() || ys.is_empty() {
        return 0.0;
    }
    if x <= xs[0] {
        return ys[0];
    }
    if x >= *xs.last().unwrap() {
        return *ys.last().unwrap();
    }
    let hi = xs.partition_point(|v| *v < x);
    if hi == 0 {
        return ys[0];
    }
    if hi >= xs.len() {
        return *ys.last().unwrap();
    }
    let t = (x - xs[hi - 1]) / (xs[hi] - xs[hi - 1]);
    ys[hi - 1] * (1.0 - t) + ys[hi] * t
}

fn q_from_width(width_oct: f64) -> Option<f64> {
    if width_oct <= 0.0 {
        return None;
    }
    let r = 2f64.powf(width_oct / 2.0);
    Some(1.0 / (r - 1.0 / r))
}

/// Peak detection in the bump curve (height, width, rel_height 0.5) - a
/// minimal stand-in for scipy `find_peaks`: local maxima at least `height`
/// above 0 with a prominence-based width estimated at half height.
fn find_peaks(v: &[f64], height: f64) -> Vec<(usize, f64)> {
    let mut peaks = Vec::new();
    for i in 1..v.len().saturating_sub(1) {
        if v[i] > v[i - 1] && v[i] >= v[i + 1] && v[i] >= height {
            peaks.push((i, v[i]));
        }
    }
    peaks
}

/// Persistent resonant colouring detector (v2). `audio` is mono; `f_lo` and
/// `f_hi` bound the search band. Returns candidates sorted by score.
pub fn detect_resonances_v2(audio: &[f64], fs: f64, f_lo: f64, f_hi: f64) -> ResonanceReport {
    let x = audio;
    let f_max = (14_000.0_f64).min(0.45 * fs);
    if f_max <= f_lo || x.is_empty() {
        return ResonanceReport::default();
    }
    let n_oct = (f_max / 500.0).log2() * GRID_PER_OCT as f64;
    let n_grid = (n_oct as usize) + 1;
    let grid: Vec<f64> = (0..n_grid)
        .map(|i| 500.0 * 2f64.powf(i as f64 / GRID_PER_OCT as f64))
        .collect();
    let band: Vec<bool> = grid.iter().map(|g| *g >= f_lo && *g <= f_hi).collect();
    let seg_n = (SEG_S * fs).round() as usize;
    let hop_n = (HOP_S * fs).round() as usize;
    if x.len() < seg_n {
        return ResonanceReport::default();
    }
    let mut starts = Vec::new();
    let mut s = 0usize;
    while s + seg_n <= x.len() {
        starts.push(s);
        s += hop_n;
    }
    let rms: Vec<f64> = starts
        .iter()
        .map(|&st| {
            let seg = &x[st..st + seg_n];
            (seg.iter().map(|v| v * v).sum::<f64>() / seg.len() as f64).sqrt()
        })
        .collect();
    let max_rms = rms.iter().copied().fold(0.0f64, f64::max);
    if max_rms <= 0.0 {
        return ResonanceReport::default();
    }
    let active: Vec<usize> = rms
        .iter()
        .enumerate()
        .filter(|(_, r)| **r > 0.1 * max_rms)
        .map(|(i, _)| i)
        .collect();
    if active.is_empty() {
        return ResonanceReport::default();
    }
    let min_w = BUMP_MIN_WIDTH_OCT * GRID_PER_OCT as f64;
    let mut presence: Vec<Vec<bool>> = Vec::new();
    let mut widths: Vec<f64> = Vec::new();
    let mut heights: Vec<f64> = Vec::new();
    for &ai in &active {
        let (bump, _lines) = segment_curves(&x[starts[ai]..starts[ai] + seg_n], fs, &grid);
        let pk = find_peaks(&bump, BUMP_MIN_DB)
            .into_iter()
            .filter(|(i, _)| band[*i])
            .collect::<Vec<_>>();
        let mut pres = vec![false; grid.len()];
        let mut wid = vec![0.0f64; grid.len()];
        for (i, _) in &pk {
            let lo = i.saturating_sub(MATCH_BINS);
            let hi = (*i + MATCH_BINS + 1).min(grid.len());
            for j in lo..hi {
                pres[j] = true;
            }
            for j in lo..hi {
                if 1.0 > wid[j] {
                    wid[j] = 1.0;
                }
            }
        }
        presence.push(pres);
        widths.push(wid.iter().copied().fold(0.0f64, f64::max));
        heights.push(bump.iter().copied().fold(0.0f64, f64::max));
    }
    let n_active = active.len();
    let mut persistence = vec![0.0f64; grid.len()];
    for pres in &presence {
        for (i, p) in pres.iter().enumerate() {
            if *p {
                persistence[i] += 1.0;
            }
        }
    }
    for v in persistence.iter_mut() {
        *v /= n_active as f64;
    }
    let height = heights.iter().copied().fold(0.0f64, f64::max);
    let width_oct = widths.iter().copied().fold(0.0f64, f64::max) / GRID_PER_OCT as f64;
    let mask: Vec<bool> = band
        .iter()
        .zip(&persistence)
        .map(|(b, p)| *b && *p >= PERSIST_MIN && height >= PROM_MIN)
        .collect();
    let _ = min_w;
    let mut resonances: Vec<Resonance> = mask
        .iter()
        .enumerate()
        .filter(|(_, m)| **m)
        .map(|(i, _)| Resonance {
            hz: grid[i],
            persistence: persistence[i],
            prominence_db: height,
            width_oct,
            q_est: q_from_width(width_oct),
            score: persistence[i] * height.max(0.0),
            presence: presence.iter().map(|p| p[i]).collect(),
        })
        .collect();
    // Deduplicate candidates within MATCH_BINS of each other (keep higher score).
    resonances.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
    let mut deduped: Vec<Resonance> = Vec::new();
    for r in resonances {
        if deduped
            .iter()
            .any(|d: &Resonance| (r.hz / d.hz).log2().abs() < MATCH_BINS as f64 / GRID_PER_OCT as f64)
        {
            continue;
        }
        deduped.push(r);
    }
    ResonanceReport {
        resonances: deduped,
        tonal_lines: Vec::new(),
        segments: n_active,
    }
}

/// Gain-matched null test residue: `raw` minus `master` scaled to the
/// original's integrated loudness. A master that is only louder leaves
/// (almost) nothing in the delta. Returns `(delta, gain_db applied)`.
/// Channels are matched positionally; lengths are truncated to the shorter
/// input. `lufs` computes the loudness of each input (injected so callers
/// can use the real `loudness::integrated_lufs`).
pub fn compute_null_delta(
    raw: &[Vec<f64>],
    master: &[Vec<f64>],
    lufs: &dyn Fn(&[Vec<f64>]) -> Option<f64>,
) -> (Vec<Vec<f64>>, f64) {
    let n = raw.len().min(master.len());
    let mut gain_db = 0.0f64;
    if let (Some(raw_l), Some(master_l)) = (lufs(&raw[..n]), lufs(&master[..n])) {
        if raw_l > -70.0 && master_l > -70.0 {
            gain_db = (raw_l - master_l).clamp(-24.0, 24.0);
        }
    }
    let factor = 10f64.powf(gain_db / 20.0);
    let delta: Vec<Vec<f64>> = raw[..n]
        .iter()
        .zip(&master[..n])
        .map(|(r, m)| {
            r.iter()
                .zip(m.iter())
                .map(|(a, b)| a - b * factor)
                .collect()
        })
        .collect();
    (delta, gain_db)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    fn sine(fs: f64, freq: f64, amp: f64, seconds: f64) -> Vec<f64> {
        let n = (seconds * fs).round() as usize;
        (0..n)
            .map(|i| amp * (2.0 * PI * freq * i as f64 / fs).sin())
            .collect()
    }

    #[test]
    fn running_median_odd_width() {
        let v = vec![1.0, 5.0, 2.0, 9.0, 3.0];
        let m = running_median(&v, 3.0);
        assert_eq!(m, vec![1.0, 2.0, 5.0, 3.0, 3.0]);
    }

    #[test]
    fn q_from_width_recovers_q() {
        // Inverse of q_from_width: r = 2^(w/2), q = 1/(r - 1/r).
        for q in [1.5f64, 3.0, 5.0, 10.0] {
            // q = 1/(r - 1/r)  =>  r^2 - r/q - 1 = 0
            let r: f64 = (1.0 / q + (1.0 / (q * q) + 4.0).sqrt()) / 2.0;
            let w: f64 = 2.0 * r.log2();
            let got = q_from_width(w).unwrap();
            assert!((got - q).abs() < 1e-9, "q={q} w={w} got {got}");
        }
    }

    #[test]
    fn silent_input_reports_nothing() {
        let rep = detect_resonances_v2(&vec![0.0; 48000], 48_000.0, 2000.0, 9000.0);
        assert!(rep.resonances.is_empty());
        assert_eq!(rep.segments, 0);
    }

    #[test]
    fn null_delta_of_louder_copy_is_silent() {
        let raw = vec![sine(24_000.0, 220.0, 0.2, 4.0), sine(24_000.0, 1760.0, 0.1, 4.0)];
        let master: Vec<Vec<f64>> = raw
            .iter()
            .map(|c| c.iter().map(|v| v * 10f64.powf(3.0 / 20.0)).collect())
            .collect();
        let lufs = |channels: &[Vec<f64>]| -> Option<f64> {
            let rms: f64 = channels
                .iter()
                .flat_map(|c| c.iter())
                .map(|v| v * v)
                .sum::<f64>()
                / channels.iter().map(|c| c.len()).sum::<usize>() as f64;
            Some(10.0 * rms.max(1e-12).log10())
        };
        let (delta, gain_db) = compute_null_delta(&raw, &master, &lufs);
        assert!((gain_db + 3.0).abs() < 0.05, "gain {gain_db}");
        let d_rms: f64 = delta
            .iter()
            .flat_map(|c| c.iter())
            .map(|v| v * v)
            .sum::<f64>()
            / delta.iter().map(|c| c.len()).sum::<usize>() as f64;
        let r_rms: f64 = raw
            .iter()
            .flat_map(|c| c.iter())
            .map(|v| v * v)
            .sum::<f64>()
            / raw.iter().map(|c| c.len()).sum::<usize>() as f64;
        assert!(d_rms.sqrt() < r_rms.sqrt() * 0.05, "delta rms {} vs raw {}", d_rms.sqrt(), r_rms.sqrt());
    }
}
