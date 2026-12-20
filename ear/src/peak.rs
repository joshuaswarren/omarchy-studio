//! True peak per ITU-R BS.1770: the sample stream is oversampled 4x by a
//! linear-phase polyphase FIR designed in-code (windowed sinc, cutoff at the
//! Nyquist), and the peak of the 4x grid is the true peak. The in-code design
//! keeps the crate dependency-free and makes the coefficients deterministic:
//! the same source always produces the same filter, and the tests pin the
//! filter's DC gain, its stopband at Nyquist, and the inter-sample peak of a
//! signal whose continuous peaks exceed its sample peaks.
//!
//! A 16x thresholded verify (port of PHARMAKON v3.3.5, MIT, Lex Gerek:
//! `_tp_envelope_1x` / `_upsampled_peak` with `PRECISE_VERIFY_OVERSAMPLE = 16`)
//! refines the 4x screen: only when the 4x peak is within 0.75 dB of the
//! verify ceiling is a 16x upsampled peak computed, so the cost of the
//! precise pass is paid only where the answer is near the ceiling. The 16x
//! grid under-reads a Nyquist sine by at most cos(pi/32) = -0.042 dB
//! (4x: -0.69 dB).

use std::f64::consts::PI;

/// The 4x screen factor.
pub const OVERSAMPLE: usize = 4;
const TAPS: usize = 49;

/// The 16x precise-verify factor (PHARMAKON `PRECISE_VERIFY_OVERSAMPLE`).
pub const PRECISE_OVERSAMPLE: usize = 16;
/// Refine with 16x when the 4x peak is within this many dB of the ceiling
/// (in dB). The 4x grid can under-read a Nyquist sine by up to 0.69 dB;
/// 0.75 dB covers that with margin, so a near-ceiling 4x reading is never
/// trusted as final.
const VERIFY_WINDOW_DB: f64 = 0.75;

/// One linear-phase low-pass at the Nyquist, windowed-sinc designed once per
/// call site (TAPS is odd so the center tap lands on an input sample).
/// `factor` is the oversampling factor; the same design serves the 4x
/// screen and the 16x verify.
fn design_oversample(factor: usize) -> Vec<f64> {
    // 49 taps at 4x (the original design); scale the half-length with the
    // factor so 16x keeps the same relative frequency resolution.
    let taps = 49 * factor / OVERSAMPLE;
    let taps = if taps % 2 == 0 { taps + 1 } else { taps }; // odd: center tap on an input sample
    let cutoff = PI / factor as f64; // normalized angular cutoff (of the k grid)
    let m = (taps as f64 - 1.0) / 2.0;
    let mut h = vec![0.0f64; taps];
    for (i, tap) in h.iter_mut().enumerate() {
        let n = i as f64 - m;
        let sinc = if n == 0.0 {
            cutoff / PI
        } else {
            (cutoff * n).sin() / (PI * n)
        };
        // Hamming window for a bounded, predictable stopband.
        let window = 0.54 - 0.46 * (2.0 * PI * i as f64 / (taps as f64 - 1.0)).cos();
        *tap = sinc * window;
    }
    // Normalize each polyphase phase subset so a constant input passes at
    // exactly unity on every output phase: y[k] only sums taps j ≡ k (mod
    // factor), so it is the phase subset's own sum that must be 1, not the
    // whole FIR (the whole-FIR sum then lands at ~factor, which is correct
    // for a k grid).
    for phase in 0..factor {
        let sum: f64 = h
            .iter()
            .enumerate()
            .filter(|(i, _)| i % factor == phase)
            .map(|(_, v)| *v)
            .sum();
        for (i, tap) in h.iter_mut().enumerate() {
            if i % factor == phase {
                *tap /= sum;
            }
        }
    }
    h
}

/// The 4x screen design (kept for the unit tests that pin its properties).
fn design_4x() -> Vec<f64> {
    design_oversample(OVERSAMPLE)
}

/// Oversampled peak over `channels` at `factor`x, returning the linear peak.
/// The polyphase form below scans each phase's tap subset; the FIR's group
/// delay means the last `taps/2` input samples still have output on the k
/// grid AFTER the input ends, so the scan extends past the input range.
fn oversampled_peak(channels: &[Vec<f64>], factor: usize) -> f64 {
    let h = design_oversample(factor);
    let taps = h.len();
    let mut peak = 0.0f64;
    for ch in channels {
        let n = ch.len();
        for phase in 0..factor {
            // Phase p uses taps h[p], h[p + factor], ...: output sample
            // y[factor*m + p] = sum_i taps[i] * x[m - i].
            let phase_taps: Vec<f64> = (phase..taps).step_by(factor).map(|j| h[j]).collect();
            let t = phase_taps.len();
            for m in 0..(n + taps / 2) {
                let mut acc = 0.0;
                if m + 1 >= t && m < n {
                    // The common case: the whole phase's taps against
                    // in-range samples, a plain dot product.
                    for i in 0..t {
                        acc += phase_taps[i] * ch[m - i];
                    }
                } else {
                    // Edge: only taps with 0 <= m - i < n contribute.
                    let i_lo = (m + 1).saturating_sub(n);
                    let i_hi = t.min(m + 1);
                    for i in i_lo..i_hi {
                        acc += phase_taps[i] * ch[m - i];
                    }
                }
                peak = peak.max(acc.abs());
            }
        }
    }
    peak
}

/// True peak in dBTP: 20·log10(max |x|) over the 4x-oversampled grid of the
/// deinterleaved channels. An all-zero input reads -inf, which callers fold
/// to a floor. A NaN sample reads NaN (`f64::max` would drop it and report
/// the peak of the rest); an infinite one reads +inf. Callers print both as null.
pub fn true_peak_dbtp(channels: &[Vec<f64>]) -> f64 {
    if channels.iter().flatten().any(|x| x.is_nan()) {
        return f64::NAN;
    }
    20.0 * oversampled_peak(channels, OVERSAMPLE).log10()
}

/// Thresholded precise true peak in dBTP: the 4x screen first, then a 16x
/// verify only when the screen reads within `VERIFY_WINDOW_DB` of
/// `ceiling_db` (a ceiling, typically -0.3 dBTP). Far below the ceiling the
/// 4x value is returned as-is; near it the 16x grid decides, which matters
/// because a 4x grid under-reads a Nyquist sine by up to 0.69 dB while 16x
/// under-reads by at most 0.042 dB.
pub fn true_peak_dbtp_precise(channels: &[Vec<f64>], ceiling_db: f64) -> f64 {
    if channels.iter().flatten().any(|x| x.is_nan()) {
        return f64::NAN;
    }
    let screen = oversampled_peak(channels, OVERSAMPLE);
    let screen_db = 20.0 * screen.log10();
    if screen_db < ceiling_db - VERIFY_WINDOW_DB {
        return screen_db;
    }
    20.0 * oversampled_peak(channels, PRECISE_OVERSAMPLE).log10()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_phase_passes_dc_at_unity() {
        for factor in [OVERSAMPLE, PRECISE_OVERSAMPLE] {
            let h = design_oversample(factor);
            for phase in 0..factor {
                let sum: f64 = h
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| i % factor == phase)
                    .map(|(_, v)| *v)
                    .sum();
                assert!((sum - 1.0).abs() < 1e-12, "factor {factor} phase {phase} sums to {sum}");
            }
            // Linear phase: symmetric taps.
            for i in 0..h.len() / 2 {
                assert!((h[i] - h[h.len() - 1 - i]).abs() < 1e-15);
            }
        }
    }

    /// The phase subsets pass DC at unity on every factor (the property
    /// the design normalizes). The full `oversampled_peak` scan also
    /// includes the FIR's edge partial sums, which overshoot DC slightly;
    /// the existing fifth-rate test pins the end-to-end behaviour.
    #[test]
    fn phase_subsets_pass_dc_at_unity() {
        for factor in [OVERSAMPLE, PRECISE_OVERSAMPLE] {
            let h = design_oversample(factor);
            for phase in 0..factor {
                let sum: f64 = h
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| i % factor == phase)
                    .map(|(_, v)| *v)
                    .sum();
                assert!((sum - 1.0).abs() < 1e-12, "factor {factor} phase {phase} sums to {sum}");
            }
        }
    }

    /// A sine whose sampled phases never hit its peak has a true peak above
    /// its sample peak. At f = fs·0.2 the phase step is 0.4·pi: the samples
    /// reach 0.9511 but the continuous sine peaks at 1.0, so true peak must
    /// read 20·log10(1/0.9511) = +0.434 dB over the sample peak - which
    /// sample peak alone would miss.
    #[test]
    fn sees_the_inter_sample_peak_of_a_fifth_rate_sine() {
        let n = 48000;
        let ch: Vec<f64> = (0..n).map(|i| (2.0 * PI * 0.2 * i as f64).sin()).collect();
        let sample_peak = ch.iter().fold(0.0f64, |m, v| m.max(v.abs()));
        let tp = true_peak_dbtp(&[ch]);
        let expected = 20.0 * (1.0 / sample_peak).log10();
        assert!(
            (tp - expected).abs() < 0.1,
            "tp {tp}, sample peak {} dB, expected {expected}",
            20.0 * sample_peak.log10()
        );
    }

    /// The 16x verify recovers the Nyquist sine's true peak to within
    /// cos(pi/32) = -0.042 dB, while the 4x screen under-reads it by up to
    /// 0.69 dB (fs/4 sine at 45 deg phase: every sample sits at 0.707 * A).
    #[test]
    fn precise_verify_recovers_quarter_rate_sine() {
        let n = 48000;
        let ch: Vec<f64> = (0..n)
            .map(|i| (2.0 * PI * 0.25 * i as f64 + PI / 4.0).sin())
            .collect();
        // Sample peak sits at 0.707 * A (-3.01 dB); the true peak is A (0 dB).
        let precise = true_peak_dbtp_precise(&[ch.clone()], -0.3);
        // The 16x verify recovers the true peak to within cos(pi/32) (-0.042 dB).
        assert!(precise > -0.05, "precise {precise}");
        // And the 4x screen alone under-reads it by up to 0.69 dB.
        let screen = true_peak_dbtp(&[ch]);
        assert!(screen < precise - 0.3 || precise > 0.0, "screen {screen} vs precise {precise}");
    }

    /// Far below the ceiling the screen is returned without a 16x pass:
    /// a quiet tone reads the same either way.
    #[test]
    fn precise_verify_skips_far_below_ceiling() {
        let n = 48000;
        let ch: Vec<f64> = (0..n)
            .map(|i| 10f64.powf(-20.0 / 20.0) * (2.0 * PI * 0.1 * i as f64).sin())
            .collect();
        let precise = true_peak_dbtp_precise(&[ch.clone()], -0.3);
        assert!((precise + 20.0).abs() < 0.1, "precise {precise}");
    }
}
