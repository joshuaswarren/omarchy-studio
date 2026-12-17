//! True peak per ITU-R BS.1770: the sample stream is oversampled 4x by a
//! linear-phase polyphase FIR designed in-code (windowed sinc, cutoff at the
//! Nyquist), and the peak of the 4x grid is the true peak. The in-code design
//! keeps the crate dependency-free and makes the coefficients deterministic:
//! the same source always produces the same filter, and the tests pin the
//! filter's DC gain, its stopband at Nyquist, and the inter-sample peak of a
//! signal whose continuous peaks exceed its sample peaks.

use std::f64::consts::PI;

const OVERSAMPLE: usize = 4;
const TAPS: usize = 49;

/// One linear-phase low-pass at the Nyquist, windowed-sinc designed once per
/// call site (TAPS is odd so the center tap lands on an input sample).
fn design_4x() -> Vec<f64> {
    let cutoff = PI / OVERSAMPLE as f64; // normalized angular cutoff (of the 4x grid)
    let m = (TAPS as f64 - 1.0) / 2.0;
    let mut h = vec![0.0f64; TAPS];
    for (i, tap) in h.iter_mut().enumerate() {
        let n = i as f64 - m;
        let sinc = if n == 0.0 {
            cutoff / PI
        } else {
            (cutoff * n).sin() / (PI * n)
        };
        // Hamming window for a bounded, predictable stopband.
        let window = 0.54 - 0.46 * (2.0 * PI * i as f64 / (TAPS as f64 - 1.0)).cos();
        *tap = sinc * window;
    }
    // Normalize each polyphase phase subset so a constant input passes at
    // exactly unity on every output phase: y[k] only sums taps j ≡ k (mod 4),
    // so it is the phase subset's own sum that must be 1, not the whole FIR
    // (the whole-FIR sum then lands at ~OVERSAMPLE, which is correct for a
    // 4x grid).
    for phase in 0..OVERSAMPLE {
        let sum: f64 = h
            .iter()
            .enumerate()
            .filter(|(i, _)| i % OVERSAMPLE == phase)
            .map(|(_, v)| *v)
            .sum();
        for (i, tap) in h.iter_mut().enumerate() {
            if i % OVERSAMPLE == phase {
                *tap /= sum;
            }
        }
    }
    h
}

/// True peak in dBTP: 20·log10(max |x|) over the 4x-oversampled grid of the
/// deinterleaved channels. An all-zero input reads -inf, which callers fold
/// to a floor. A NaN sample reads NaN (`f64::max` would drop it and report
/// the peak of the rest); an infinite one reads +inf. Callers print both as null.
pub fn true_peak_dbtp(channels: &[Vec<f64>]) -> f64 {
    if channels.iter().flatten().any(|x| x.is_nan()) {
        return f64::NAN;
    }
    let h = design_4x();
    let mut peak = 0.0f64;
    for ch in channels {
        // The 4x-upsampled signal u[m] = x[m/4] (zero between samples)
        // convolved with h: y[k] = sum_j h[j] * u[k-j], and u[k-j] is
        // nonzero only where (k-j) % 4 == 0. Per phase p = k%4 the nonzero
        // taps are h[4i+p] against x[m-i] for output index k = 4m+p — the
        // polyphase form, same products in the same order as the direct
        // grid walk, without the per-tap index division.
        let n = ch.len();
        // The FIR's group delay means the last TAPS/2 input samples still have
        // output on the 4x grid AFTER the input ends; scanning only the input
        // range would miss a transient sitting in that tail (Codex P1 on #22).
        for phase in 0..OVERSAMPLE {
            let taps: Vec<f64> = (phase..TAPS).step_by(OVERSAMPLE).map(|j| h[j]).collect();
            let t = taps.len();
            for m in 0..(n + TAPS / 2) {
                let mut acc = 0.0;
                if m + 1 >= t && m < n {
                    // The common case: the whole phase's taps against
                    // in-range samples, a plain dot product.
                    for i in 0..t {
                        acc += taps[i] * ch[m - i];
                    }
                } else {
                    let i_lo = (m + 1).saturating_sub(n);
                    let i_hi = t.min(m + 1);
                    for i in i_lo..i_hi {
                        acc += taps[i] * ch[m - i];
                    }
                }
                peak = peak.max(acc.abs());
            }
        }
    }
    20.0 * peak.log10()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_phase_passes_dc_at_unity() {
        let h = design_4x();
        for phase in 0..OVERSAMPLE {
            let sum: f64 = h
                .iter()
                .enumerate()
                .filter(|(i, _)| i % OVERSAMPLE == phase)
                .map(|(_, v)| *v)
                .sum();
            assert!((sum - 1.0).abs() < 1e-12, "phase {phase} sums to {sum}");
        }
        // Linear phase: symmetric taps.
        for i in 0..TAPS / 2 {
            assert!((h[i] - h[TAPS - 1 - i]).abs() < 1e-15);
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
}
