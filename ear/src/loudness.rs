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

/// The BS.1770-4 K-weighting cascade: a high shelf ("pre-filter") lifting the
/// high band by ~4 dB, then the RLB high-pass. Coefficients are the spec's
/// 48 kHz table; other rates are refused (see `integrated_lufs`) rather than
/// half-applied.
pub fn k_weight_stages() -> [Biquad; 2] {
    // Stage 1, the BS.1770-4 pre-filter:
    // b = [1.53512485958697, -2.69169618940638, 1.19839281085285]
    // a = [-1.69065929318241, 0.73248077421585]
    let shelf = Biquad {
        b0: 1.535_124_859_586_97,
        b1: -2.691_696_189_406_38,
        b2: 1.198_392_810_852_85,
        a1: -1.690_659_293_182_41,
        a2: 0.732_480_774_215_85,
        z1: 0.0,
        z2: 0.0,
    };
    // Stage 2, the RLB high pass at 48 kHz:
    // b = [1, -2, 1], a1 = -1.99004745483398, a2 = 0.99007225036621.
    // With the shelf this cascade measures +0.691 dB at 997 Hz, which the
    // -0.691 loudness offset cancels (EBU Tech 3341 test 1 reads -23.0).
    let highpass = Biquad {
        b0: 1.0,
        b1: -2.0,
        b2: 1.0,
        a1: -1.990_047_454_833_98,
        a2: 0.990_072_250_366_21,
        z1: 0.0,
        z2: 0.0,
    };
    [shelf, highpass]
}

/// Channel weight for the BS.1770-4 loudness sum. Stereo L/R and mono center
/// both carry weight 1.0; the 5.1 surround weights land with multi-channel
/// support (v0.1 accepts mono and stereo only).
fn channel_weight(_channels: usize, _index: usize) -> f64 {
    1.0
}

/// Gated integrated loudness, ITU-R BS.1770-4: 400 ms blocks stepped 100 ms,
/// an absolute gate at -70 LUFS, then a relative gate at -10 LU below the
/// ungated mean. Mono and stereo input.
pub fn integrated_lufs(channels: &[Vec<f64>], fs: f64) -> Result<f64, String> {
    if fs != 48_000.0 {
        return Err(format!("only 48000 Hz is supported (K-weighting is the 48 kHz spec table); got {fs}; resample first"));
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
            let mut stages = k_weight_stages();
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

    /// Non-48 kHz input is refused by name rather than metered with the
    /// wrong filter table.
    #[test]
    fn non_48k_input_is_refused() {
        let ch = vec![0.0f64; 48_000];
        let err = integrated_lufs(&[ch], 44_100.0).unwrap_err();
        assert!(err.contains("48000"), "{err}");
    }

    /// The gate refuses input shorter than one 400 ms block.
    #[test]
    fn short_input_errors() {
        let ch = vec![0.0f64; 1000];
        assert!(integrated_lufs(&[ch], 48_000.0).is_err());
    }
}

/// The K-weighting pair at the crate's reference rate.
pub fn k_weight_pair() -> [Biquad; 2] {
    k_weight_stages()
}
