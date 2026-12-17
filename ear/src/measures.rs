//! Whole-window stereo measures: the L/R correlation coefficient and the
//! crest factor. Both take deinterleaved raw channels (unweighted samples —
//! neither is a K-weighted measure) and both refuse silently on the inputs
//! where they carry no meaning: mono reports `null` correlation and digital
//! silence reports `null` crest.

/// Pearson product-moment correlation of the first two channels over the
/// whole window, means removed. +1 identical, -1 polarity-inverted, ~0
/// decorrelated. `None` for mono input or when either channel has no
/// energy left after the mean comes out.
pub fn stereo_correlation(channels: &[&[f64]]) -> Option<f64> {
    if channels.len() < 2 {
        return None;
    }
    let (l, r) = (channels[0], channels[1]);
    if l.len() != r.len() || l.is_empty() {
        return None;
    }
    let n = l.len() as f64;
    let mean_l: f64 = l.iter().sum::<f64>() / n;
    let mean_r: f64 = r.iter().sum::<f64>() / n;
    let mut cov = 0.0;
    let mut var_l = 0.0;
    let mut var_r = 0.0;
    for i in 0..l.len() {
        let dl = l[i] - mean_l;
        let dr = r[i] - mean_r;
        cov += dl * dr;
        var_l += dl * dl;
        var_r += dr * dr;
    }
    let denom = (var_l * var_r).sqrt();
    if denom == 0.0 || !denom.is_finite() {
        return None;
    }
    Some((cov / denom).clamp(-1.0, 1.0))
}

/// Crest factor in dB: 20·log10(peak/RMS) over all channels together —
/// the largest absolute sample against the energy of the whole window. A
/// sine reads ~3.01 dB. `None` on digital silence or a non-finite sample.
pub fn crest_db(channels: &[&[f64]]) -> Option<f64> {
    let mut peak = 0.0f64;
    let mut sum_sq = 0.0f64;
    let mut frames = 0usize;
    for ch in channels {
        frames = frames.max(ch.len());
        for v in *ch {
            peak = peak.max(v.abs());
            sum_sq += v * v;
        }
    }
    if sum_sq == 0.0 || !sum_sq.is_finite() || frames == 0 {
        return None;
    }
    let rms = (sum_sq / (channels.len() * frames) as f64).sqrt();
    Some(20.0 * (peak / rms).log10())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    fn sine(freq: f64, amp: f64, n: usize) -> Vec<f64> {
        (0..n)
            .map(|i| amp * (2.0 * PI * freq * i as f64 / 48_000.0).sin())
            .collect()
    }

    #[test]
    fn identical_channels_correlate_and_inverted_anticorrelate() {
        let ch = sine(440.0, 0.5, 4800);
        let inv: Vec<f64> = ch.iter().map(|v| -v).collect();
        let other = sine(331.0, 0.5, 4800);
        assert!((stereo_correlation(&[&ch, &ch]).unwrap() - 1.0).abs() < 1e-12);
        assert!((stereo_correlation(&[&ch, &inv]).unwrap() + 1.0).abs() < 1e-12);
        // Two unrelated sines sit near zero.
        let rho = stereo_correlation(&[&ch, &other]).unwrap();
        assert!(rho.abs() < 0.05, "got {rho}");
    }

    #[test]
    fn mono_and_silence_report_null_correlation() {
        let ch = sine(440.0, 0.5, 4800);
        let quiet = vec![0.0f64; 4800];
        assert!(stereo_correlation(&[&ch]).is_none());
        assert!(stereo_correlation(&[&quiet, &quiet]).is_none());
    }

    #[test]
    fn a_sine_crests_at_three_db_and_dc_at_zero() {
        let ch = sine(440.0, 0.5, 4800);
        let crest = crest_db(&[&ch]).unwrap();
        assert!((crest - 3.01).abs() < 0.05, "got {crest}");
        let dc = vec![0.25f64; 4800];
        assert!((crest_db(&[&dc]).unwrap()).abs() < 1e-9);
        let quiet = vec![0.0f64; 4800];
        assert!(crest_db(&[&quiet]).is_none());
    }
}
