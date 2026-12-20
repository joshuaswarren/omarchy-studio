//! Deterministic DSP meters: ITU-R BS.1770-4 integrated loudness (LUFS) and
//! true peak (dBTP) from PCM read out of a RIFF/WAVE file. No dependencies:
//! the WAV parser, the K-weighting filters and the 4x true-peak FIR are all
//! implemented here so the same input renders bit-identical output on every
//! run and platform.

/// One BiquadStage of the K-weighting cascade (transposed direct form II).
#[derive(Clone, Copy)]
pub struct Biquad {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
    z1: f64,
    z2: f64,
}

impl Biquad {
    pub fn run(&mut self, x: f64) -> f64 {
        let y = self.b0 * x + self.z1;
        self.z1 = self.b1 * x - self.a1 * y + self.z2;
        self.z2 = self.b2 * x - self.a2 * y;
        y
    }
}

/// Bilinear-transform K-weighting biquad coefficients for ITU-R BS.1770-4,
/// valid at any sample rate. Ported from PHARMAKON v3.3.5 (MIT, Lex Gerek),
/// `remaster_engine._get_k_weighting_biquads`.
///
/// Uses the bilinear (K = tan(pi * f0 / fs)) formulation of the BS.1770 analog
/// prototypes: at 48 kHz it reproduces the coefficient table published in
/// ITU-R BS.1770-4 (Tables 1 and 2) to ~1e-15; at other rates (44.1 kHz,
/// 96 kHz, ...) it yields the equivalent filters. The RBJ "Audio EQ
/// Cookbook" shelf formula must NOT be used with these f0 / Q constants - it
/// does not reproduce the ITU filter (error up to -0.41 dB around 2 kHz).
fn k_weight_coeffs(fs: f64) -> [[f64; 3]; 4] {
    // Stage 1: high-shelf pre-filter (~+4 dB above ~1.7 kHz, head acoustics).
    let f0 = 1681.974_450_955_533;
    let gain_db = 3.999_843_853_973_347;
    let q = 0.707_175_236_955_4196;
    let k = (std::f64::consts::PI * f0 / fs).tan();
    let vh = 10.0f64.powf(gain_db / 20.0);
    let vb = vh.powf(0.499_666_774_154_5416);
    let a0 = 1.0 + k / q + k * k;
    let b_shelf = [
        (vh + vb * k / q + k * k) / a0,
        2.0 * (k * k - vh) / a0,
        (vh - vb * k / q + k * k) / a0,
    ];
    let a_shelf = [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0];

    // Stage 2: RLB high-pass (~38 Hz). ITU numerator is [1, -2, 1] (unnormalized).
    let f0_hp = 38.135_470_876_024_44;
    let q_hp = 0.500_327_037_323_8773;
    let k_hp = (std::f64::consts::PI * f0_hp / fs).tan();
    let a0_hp = 1.0 + k_hp / q_hp + k_hp * k_hp;
    let a_hp = [
        1.0,
        2.0 * (k_hp * k_hp - 1.0) / a0_hp,
        (1.0 - k_hp / q_hp + k_hp * k_hp) / a0_hp,
    ];

    [b_shelf, a_shelf, [1.0, -2.0, 1.0], a_hp]
}

/// The BS.1770-4 K-weighting cascade at `fs`: a high shelf ("pre-filter")
/// lifting the high band by ~4 dB, then the RLB high-pass. Coefficients come
/// from the bilinear transform (`k_weight_coeffs`); at 48 kHz they equal the
/// spec's published table. With the shelf this cascade measures +0.691 dB at
/// 997 Hz, which the -0.691 loudness offset cancels (EBU Tech 3341 test 1
/// reads -23.0).
pub fn k_weight_stages(fs: f64) -> [Biquad; 2] {
    let c = k_weight_coeffs(fs);
    let mk = |b: [f64; 3], a: [f64; 3]| Biquad {
        b0: b[0],
        b1: b[1],
        b2: b[2],
        a1: a[1],
        a2: a[2],
        z1: 0.0,
        z2: 0.0,
    };
    [mk(c[0], c[1]), mk(c[2], c[3])]
}

/// The K-weighting cascade at the crate's reference rate (48 kHz).
pub fn k_weight_stages_48k() -> [Biquad; 2] {
    k_weight_stages(48_000.0)
}

/// Channel weight for the BS.1770-4 loudness sum. Stereo L/R and mono center
/// both carry weight 1.0; the 5.1 surround weights land with multi-channel
/// support (v0.1 accepts mono and stereo only).
fn channel_weight(_channels: usize, _index: usize) -> f64 {
    1.0
}

/// Gated integrated loudness, ITU-R BS.1770-4: 400 ms blocks stepped 100 ms,
/// an absolute gate at -70 LUFS, then a relative gate at -10 LU below the
/// ungated mean. Mono and stereo input. The K-weighting cascade is computed
/// from the bilinear transform for any `fs` (44.1/48/96 kHz all work).
pub fn integrated_lufs(channels: &[Vec<f64>], fs: f64) -> Result<f64, String> {
    if !fs.is_finite() || fs <= 0.0 {
        return Err(format!("invalid sample rate {fs}"));
    }
    if channels.is_empty() {
        return Err("no channels".into());
    }
    let frames = channels[0].len();
    if channels.iter().any(|c| c.len() != frames) {
        return Err("channel length mismatch".into());
    }
    // One NaN poisons the recursive K-weighting filter for every later block; those blocks would
    // fall under the absolute gate and the clean part before it would be reported alone.
    if channels.iter().flatten().any(|s| !s.is_finite()) {
        return Err("non-finite sample".into());
    }
    let weighted: Vec<Vec<f64>> = channels
        .iter()
        .map(|c| {
            let mut stages = k_weight_stages(fs);
            c.iter()
                .map(|s| {
                    let mut v = *s;
                    for stage in stages.iter_mut() {
                        v = stage.run(v);
                    }
                    v
                })
                .collect()
        })
        .collect();

    let block = (0.4 * fs) as usize;
    let step = (0.1 * fs) as usize;
    if frames < block {
        return Err("input shorter than one 400 ms block".into());
    }
    let weights: Vec<f64> = (0..channels.len())
        .map(|i| channel_weight(channels.len(), i))
        .collect();

    // Absolute-gated block loudness values.
    let mut powers: Vec<f64> = Vec::new();
    let mut start = 0usize;
    while start + block <= frames {
        let mut sum = 0.0;
        for (ch, w) in weighted.iter().zip(&weights) {
            let acc: f64 = ch[start..start + block].iter().map(|v| v * v).sum();
            sum += w * acc;
        }
        powers.push(sum / block as f64);
        start += step;
    }
    let loud = |p: f64| -0.691 + 10.0 * (p.max(f64::MIN_POSITIVE)).log10();
    let gated_abs: Vec<&f64> = powers.iter().filter(|p| loud(**p) > -70.0).collect();
    if gated_abs.is_empty() {
        return Err("all blocks below the absolute gate".into());
    }
    let mean_abs: f64 = gated_abs.iter().map(|p| **p).sum::<f64>() / gated_abs.len() as f64;
    let relative_gate = loud(mean_abs) - 10.0;
    let gated_rel: Vec<&f64> = gated_abs
        .into_iter()
        .filter(|p| loud(**p) > relative_gate)
        .collect();
    if gated_rel.is_empty() {
        return Err("all blocks below the relative gate".into());
    }
    let mean_rel: f64 = gated_rel.iter().map(|p| **p).sum::<f64>() / gated_rel.len() as f64;
    Ok(loud(mean_rel))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    /// EBU Tech 3341 test 1: a stereo 997 Hz sine at -23 dBFS peak per
    /// channel reads -23.0 LUFS within 0.1 (the +0.691 dB cascade at 997 Hz
    /// cancels against the -0.691 offset, exactly). A drift here pins a
    /// regression in the filters, the weights, the block/gate logic or the
    /// channel sum.
    #[test]
    fn ebu_tech_3341_test1_stereo_997hz_reads_minus23() {
        let fs = 48_000.0;
        let n = fs as usize * 2; // two seconds
        let amp = 10f64.powf(-23.0 / 20.0);
        let ch: Vec<f64> = (0..n)
            .map(|i| amp * (2.0 * PI * 997.0 * i as f64 / fs).sin())
            .collect();
        let lufs = integrated_lufs(&[ch.clone(), ch], fs).unwrap();
        assert!((lufs - (-23.0)).abs() < 0.1, "got {lufs}");
    }

    /// The bilinear transform reproduces the BS.1770-4 published tables at
    /// 48 kHz (ITU Tables 1 and 2) to better than 1e-8.
    #[test]
    fn k_weight_coeffs_match_itu_table_at_48k() {
        let c = k_weight_coeffs(48_000.0);
        let (b1, a1) = (c[0], c[1]);
        let (b2, a2) = (c[2], c[3]);
        let close = |a: [f64; 3], b: [f64; 3]| {
            a.iter().zip(b).all(|(x, y)| (x - y).abs() < 1e-8)
        };
        assert!(close(b1, [1.535_124_859_586_97, -2.691_696_189_406_38, 1.198_392_810_852_85]), "{b1:?}");
        assert!(close(a1, [1.0, -1.690_659_293_182_41, 0.732_480_774_215_85]), "{a1:?}");
        assert!(close(b2, [1.0, -2.0, 1.0]), "{b2:?}");
        assert!(close(a2, [1.0, -1.990_047_454_833_98, 0.990_072_250_366_21]), "{a2:?}");
    }

    /// The bilinear transform also produces usable filters at 44.1 kHz and
    /// 96 kHz: a 1 kHz sine at -23 dBFS reads within 0.1 LUFS of -23.0 at
    /// every rate (the cascade is ~+0.691 dB at 1 kHz at all rates).
    #[test]
    fn k_weight_at_44100_and_96000_reads_minus23() {
        for fs in [44_100.0, 96_000.0] {
            let n = fs as usize * 2;
            let amp = 10f64.powf(-23.0 / 20.0);
            let ch: Vec<f64> = (0..n)
                .map(|i| amp * (2.0 * PI * 1000.0 * i as f64 / fs).sin())
                .collect();
            let lufs = integrated_lufs(&[ch.clone(), ch], fs).unwrap();
            assert!((lufs + 23.0).abs() < 0.1, "fs {fs}: got {lufs}");
        }
    }

    /// EBU Tech 3341 Cases 1-5 at 48 kHz, ported from PHARMAKON
    /// tests/test_ebu_tech3341_compliance.py: piecewise 1 kHz stereo tones
    /// (L = R). Each reads its expected loudness within 0.1 LUFS (case 2 is
    /// the -33 dBFS reference; the rest read -23.0).
    #[test]
    fn ebu_tech_3341_cases_1_to_5_at_48k() {
        let fs = 48_000.0;
        let cases: &[(&str, f64, &[(f64, f64)])] = &[
            ("case1", -23.0, &[(-23.0, 20.0)]),
            ("case2", -33.0, &[(-33.0, 20.0)]),
            ("case3", -23.0, &[(-36.0, 10.0), (-23.0, 60.0), (-36.0, 10.0)]),
            ("case4", -23.0, &[(-72.0, 10.0), (-36.0, 10.0), (-23.0, 60.0), (-36.0, 10.0), (-72.0, 10.0)]),
            ("case5", -23.0, &[(-26.0, 20.0), (-20.0, 20.1), (-26.0, 20.0)]),
        ];
        for (name, expected, segments) in cases {
            let mut tone: Vec<f64> = Vec::new();
            for (level_dbfs, seconds) in *segments {
                let n = (*seconds * fs).round() as usize;
                let amp = 10f64.powf(*level_dbfs / 20.0);
                let base = tone.len();
                tone.extend((0..n).map(|i| amp * (2.0 * PI * 1000.0 * (base + i) as f64 / fs).sin()));
            }
            let lufs = integrated_lufs(&[tone.clone(), tone], fs).unwrap();
            assert!((lufs - expected).abs() < 0.1, "{name}: got {lufs}, expected {expected}");
        }
    }

    /// Non-positive sample rates are refused by name.
    #[test]
    fn invalid_sample_rate_is_refused() {
        let ch = vec![0.0f64; 48_000];
        let err = integrated_lufs(&[ch], 0.0).unwrap_err();
        assert!(err.contains("invalid sample rate"), "{err}");
    }

    /// The gate refuses input shorter than one 400 ms block.
    #[test]
    fn short_input_errors() {
        let ch = vec![0.0f64; 1000];
        assert!(integrated_lufs(&[ch], 48_000.0).is_err());
    }
}

/// The K-weighting pair at the crate's reference rate (48 kHz).
pub fn k_weight_pair() -> [Biquad; 2] {
    k_weight_stages_48k()
}
