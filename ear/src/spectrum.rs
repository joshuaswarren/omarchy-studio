//! The 31-band third-octave spectrum and the frequency-masking pairs derived
//! from it. Dependency-free like the rest of the crate: the radix-2 FFT, the
//! Hann window and the band map are implemented here so the same input
//! renders the same output on every run and platform.
//!
//! Levels are dBFS RMS per band: each FFT bin's power is
//! `2|X[k]|^2 / (fft_n * sum(w^2))` (the standard window-corrected power
//! spectrum, so a sine of amplitude A reads `20*log10(A) - 3.01` in its band
//! regardless of scalloping), and each bin votes for its nearest band center
//! on the log scale within the 31-band range.
//!
//! Masking pairs: within one octave (three third-octave bands) a strong
//! component raises the audibility threshold of its neighbors. A pair is
//! reported where one band exceeds a neighbor within three positions by at
//! least 10 dB while the quieter band still carries audible energy — a
//! silent neighbor has nothing to mask.

use std::f64::consts::PI;

/// ISO third-octave band centers, 20 Hz to 20 kHz.
pub const BANDS_31: [f64; 31] = [
    20.0, 25.0, 31.5, 40.0, 50.0, 63.0, 80.0, 100.0, 125.0, 160.0, 200.0, 250.0, 315.0, 400.0,
    500.0, 630.0, 800.0, 1000.0, 1250.0, 1600.0, 2000.0, 2500.0, 3150.0, 4000.0, 5000.0, 6300.0,
    8000.0, 10000.0, 12500.0, 16000.0, 20000.0,
];

/// A buried band only counts when it carries audible energy; below this
/// floor there is nothing to mask. Same -70 threshold as the loudness
/// absolute gate.
const VICTIM_FLOOR_DB: f64 = -70.0;
/// And only when the level gap is wide enough to reach the skirt.
const MASK_DEPTH_DB: f64 = 10.0;
/// Bands further than one octave apart do not mask each other.
const MASK_BAND_SPAN: usize = 3;
/// The report carries the worst offenders only.
const MASK_MAX_PAIRS: usize = 8;

fn next_pow2(n: usize) -> usize {
    n.max(1).next_power_of_two()
}

/// Iterative radix-2 DIT FFT in place; `re`/`im` must share a power-of-two
/// length. Fixed iteration order over f64 keeps the transform deterministic.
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
        let wlen_re = ang.cos();
        let wlen_im = ang.sin();
        let half = len / 2;
        for i in (0..n).step_by(len) {
            let mut w_re = 1.0f64;
            let mut w_im = 0.0f64;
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

/// Windowed third-octave analyzer. `analysis_len` samples are Hann-windowed
/// and zero-padded to the next power of two, so a 400 ms meter window and a
/// whole-file Welch pass share one implementation.
pub struct Analyzer {
    analysis_len: usize,
    fft_n: usize,
    window: Vec<f64>,
    /// Band index per FFT bin, `fft_n/2 + 1` entries; `None` outside the
    /// 31-band range (below 17.8 Hz, above 22.4 kHz, DC and Nyquist).
    band_of_bin: Vec<Option<usize>>,
    s2: f64,
    re: Vec<f64>,
    im: Vec<f64>,
}

impl Analyzer {
    pub fn new(analysis_len: usize, sample_rate: f64) -> Self {
        let fft_n = next_pow2(analysis_len);
        let m = analysis_len as f64;
        let window: Vec<f64> = (0..analysis_len)
            .map(|i| 0.5 - 0.5 * (2.0 * PI * i as f64 / (m - 1.0)).cos())
            .collect();
        let s2: f64 = window.iter().map(|w| w * w).sum();
        let lo = BANDS_31[0] * 2f64.powf(-1.0 / 6.0);
        let hi = BANDS_31[30] * 2f64.powf(1.0 / 6.0);
        let band_of_bin: Vec<Option<usize>> = (0..=fft_n / 2)
            .map(|k| {
                let f = k as f64 * sample_rate / fft_n as f64;
                if k == 0 || f < lo || f >= hi {
                    return None;
                }
                let band = BANDS_31
                    .iter()
                    .enumerate()
                    .map(|(i, c)| (i, (f / c).ln().abs()))
                    .min_by(|a, b| a.1.partial_cmp(&b.1).unwrap())
                    .map(|(i, _)| i);
                band
            })
            .collect();
        Self {
            analysis_len,
            fft_n,
            window,
            band_of_bin,
            s2,
            re: vec![0.0; fft_n],
            im: vec![0.0; fft_n],
        }
    }

    /// Band powers for one channel of up to `analysis_len` samples (shorter
    /// input zero-pads). Mean-square energy per band.
    fn channel_band_powers(&mut self, x: &[f64]) -> [f64; 31] {
        let take = x.len().min(self.analysis_len);
        for (i, w) in self.window.iter().enumerate() {
            self.re[i] = if i < take { x[i] * w } else { 0.0 };
        }
        self.re[self.analysis_len..].fill(0.0);
        self.im.fill(0.0);
        fft_inplace(&mut self.re, &mut self.im);
        let mut powers = [0.0f64; 31];
        let scale = 2.0 / (self.fft_n as f64 * self.s2);
        for k in 1..=self.fft_n / 2 {
            if let Some(band) = self.band_of_bin[k] {
                powers[band] += scale * (self.re[k] * self.re[k] + self.im[k] * self.im[k]);
            }
        }
        powers
    }

    /// Band powers for two channels from ONE transform: the FFT of
    /// a + i·b splits back into A[k] = (X[k] + conj(X[N-k]))/2 and
    /// B[k] = (X[k] - conj(X[N-k]))/(2i), so a stereo window pays one
    /// transform where two would otherwise run. |A[k]|^2 and |B[k]|^2
    /// follow directly from the split terms.
    fn pair_band_powers(&mut self, a: &[f64], b: &[f64]) -> ([f64; 31], [f64; 31]) {
        let take = a.len().min(b.len()).min(self.analysis_len);
        for i in 0..self.analysis_len {
            self.re[i] = if i < take { a[i] * self.window[i] } else { 0.0 };
            self.im[i] = if i < take { b[i] * self.window[i] } else { 0.0 };
        }
        self.re[self.analysis_len..].fill(0.0);
        // The pad is shared scratch: a stale imaginary tail from the last
        // transform would corrupt the split below (#28 review: stereo serve
        // spectrum read -103.6 dB in band 0 on a reused analyzer).
        self.im[self.analysis_len..].fill(0.0);
        fft_inplace(&mut self.re, &mut self.im);
        let mut powers_a = [0.0f64; 31];
        let mut powers_b = [0.0f64; 31];
        let n = self.fft_n;
        let scale = 2.0 / (n as f64 * self.s2);
        for k in 1..=n / 2 {
            let Some(band) = self.band_of_bin[k] else {
                continue;
            };
            let (xr, xi) = (self.re[k], self.im[k]);
            let (xmr, xmi) = (self.re[n - k], self.im[n - k]);
            powers_a[band] += scale * ((xr + xmr) * (xr + xmr) + (xi - xmi) * (xi - xmi)) / 4.0;
            powers_b[band] += scale * ((xi + xmi) * (xi + xmi) + (xmr - xr) * (xmr - xr)) / 4.0;
        }
        (powers_a, powers_b)
    }

    /// Mean band levels across channels for one analysis window, dBFS RMS.
    /// A band with zero measured power reports `None` and renders `null`.
    pub fn band_levels(&mut self, channels: &[&[f64]]) -> [Option<f64>; 31] {
        let mut powers = [0.0f64; 31];
        let mut ci = 0;
        while ci + 1 < channels.len() {
            let (pa, pb) = self.pair_band_powers(channels[ci], channels[ci + 1]);
            for (band, v) in powers.iter_mut().zip(pa.iter().zip(&pb)) {
                *band += v.0 + v.1;
            }
            ci += 2;
        }
        if ci < channels.len() {
            let p = self.channel_band_powers(channels[ci]);
            for (band, v) in powers.iter_mut().zip(p) {
                *band += v;
            }
        }
        let n = channels.len().max(1) as f64;
        powers.map(|p| {
            let p = p / n;
            if p > 0.0 {
                Some(10.0 * p.log10())
            } else {
                None
            }
        })
    }

    /// Welch mean band levels over 50%-overlapped analysis windows across
    /// the whole channel slice — the file mode's whole-file spectrum. A
    /// trailing partial window counts only when no full window exists for
    /// that channel group: its band powers are normalized against the full
    /// window's w² sum, so a short tail under-reads and would drag the mean
    /// down. The test is per group (a pair, or the odd last channel), so a
    /// short input keeps every channel in the mean.
    pub fn band_levels_mean(&mut self, channels: &[&[f64]]) -> [Option<f64>; 31] {
        let hop = (self.analysis_len / 2).max(1);
        let mut powers = [0.0f64; 31];
        let mut windows = 0usize;
        let mut ci = 0;
        while ci + 1 < channels.len() {
            let (a, b) = (channels[ci], channels[ci + 1]);
            let mut start = 0usize;
            loop {
                if (a.len() - start).min(b.len() - start) < self.analysis_len && start > 0 {
                    break;
                }
                let (pa, pb) =
                    self.pair_band_powers(&a[start.min(a.len())..], &b[start.min(b.len())..]);
                for (band, v) in powers.iter_mut().zip(pa.iter().zip(&pb)) {
                    *band += v.0 + v.1;
                }
                windows += 2;
                if start + self.analysis_len >= a.len() || start + self.analysis_len >= b.len() {
                    break;
                }
                start += hop;
            }
            ci += 2;
        }
        if ci < channels.len() {
            let ch = channels[ci];
            let mut start = 0usize;
            loop {
                if ch.len() - start < self.analysis_len && start > 0 {
                    break;
                }
                let p = self.channel_band_powers(&ch[start.min(ch.len())..]);
                for (band, v) in powers.iter_mut().zip(p) {
                    *band += v;
                }
                windows += 1;
                if start + self.analysis_len >= ch.len() {
                    break;
                }
                start += hop;
            }
        }
        powers.map(|p| {
            let p = p / windows.max(1) as f64;
            if p > 0.0 {
                Some(10.0 * p.log10())
            } else {
                None
            }
        })
    }
}

/// Frequency-masking pairs `(masker_hz, masked_hz, depth_db)`, sorted by
/// depth then masker then victim, worst `MASK_MAX_PAIRS` only.
pub fn masking_pairs(levels: &[Option<f64>; 31]) -> Vec<(f64, f64, f64)> {
    let mut pairs: Vec<(f64, f64, f64)> = Vec::new();
    for (i, level) in levels.iter().enumerate() {
        let Some(masker) = level else { continue };
        let lo = i.saturating_sub(MASK_BAND_SPAN);
        let hi = (i + MASK_BAND_SPAN).min(30);
        for (j, victim) in levels.iter().enumerate().take(hi + 1).skip(lo) {
            if i == j {
                continue;
            }
            let Some(victim) = victim else { continue };
            if *victim < VICTIM_FLOOR_DB {
                continue;
            }
            let depth = masker - victim;
            if depth >= MASK_DEPTH_DB {
                pairs.push((BANDS_31[i], BANDS_31[j], depth));
            }
        }
    }
    pairs.sort_by(|a, b| {
        b.2.partial_cmp(&a.2)
            .unwrap()
            .then(a.0.partial_cmp(&b.0).unwrap())
            .then(a.1.partial_cmp(&b.1).unwrap())
    });
    pairs.truncate(MASK_MAX_PAIRS);
    pairs
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine(freq: f64, amp_db: f64, seconds: f64) -> Vec<f64> {
        let fs = 48_000.0;
        let amp = 10f64.powf(amp_db / 20.0);
        (0..(seconds * fs) as usize)
            .map(|i| amp * (2.0 * PI * freq * i as f64 / fs).sin())
            .collect()
    }

    /// A sine votes its energy into the band containing its frequency and
    /// reads its RMS level there: a -23 dBFS 1 kHz sine lands at
    /// 20*log10(10^(-23/20)) - 3.01 = -26.01 in the 1000 Hz band, with the
    /// neighbors at least 30 dB down (Hann sidelobes).
    #[test]
    fn a_sine_lands_in_its_third_octave_band_at_rms_level() {
        let fs = 48_000.0;
        let ch = sine(1000.0, -23.0, 0.4);
        let mut a = Analyzer::new(19_200, fs);
        let levels = a.band_levels(&[&ch]);
        let band_1k = BANDS_31.iter().position(|c| *c == 1000.0).unwrap();
        let level = levels[band_1k].expect("the 1 kHz band must read");
        assert!(
            (level - (-26.01)).abs() < 0.2,
            "1 kHz band reads {level}, expected ~-26.01 dBFS"
        );
        for (i, l) in levels.iter().enumerate() {
            if (i as i64 - band_1k as i64).abs() > 2 {
                let l = l.unwrap_or(f64::NEG_INFINITY);
                assert!(l < level - 30.0, "band {} leaks to {l}", BANDS_31[i]);
            }
        }
    }

    /// The same energy under a Welch average keeps its level: the mean of
    /// identical windows is that window.
    #[test]
    fn welch_mean_over_a_stationary_sine_keeps_its_level() {
        let fs = 48_000.0;
        let ch = sine(2000.0, -20.0, 2.0);
        let mut a = Analyzer::new(8_192, fs);
        let levels = a.band_levels_mean(&[&ch]);
        let band_2k = BANDS_31.iter().position(|c| *c == 2000.0).unwrap();
        let level = levels[band_2k].unwrap();
        assert!(
            (level - (-23.01)).abs() < 0.3,
            "2 kHz band reads {level}, expected ~-23.01 dBFS"
        );
    }

    /// A trailing partial window is dropped once a full window exists:
    /// a -20 dBFS 1 kHz sine 500 samples past the analysis length reads
    /// the same as the window-aligned one (it read ~1.2 dB low when the
    /// tail counted as a full window).
    #[test]
    fn a_trailing_partial_window_does_not_drag_the_welch_mean_down() {
        let fs = 48_000.0;
        let band_1k = BANDS_31.iter().position(|c| *c == 1000.0).unwrap();
        let aligned =
            Analyzer::new(8_192, fs).band_levels_mean(&[&sine(1000.0, -20.0, 8192.0 / fs)])
                [band_1k]
                .unwrap();
        let tailed =
            Analyzer::new(8_192, fs).band_levels_mean(&[&sine(1000.0, -20.0, 8692.0 / fs)])
                [band_1k]
                .unwrap();
        assert!(
            (tailed - aligned).abs() < 0.01,
            "mono tail drags the 1 kHz band to {tailed} vs {aligned} aligned"
        );
        let ch = sine(1000.0, -20.0, 8192.0 / fs);
        let aligned = Analyzer::new(8_192, fs).band_levels_mean(&[&ch, &ch])[band_1k].unwrap();
        let ch = sine(1000.0, -20.0, 8692.0 / fs);
        let tailed = Analyzer::new(8_192, fs).band_levels_mean(&[&ch, &ch])[band_1k].unwrap();
        assert!(
            (tailed - aligned).abs() < 0.01,
            "stereo tail drags the 1 kHz band to {tailed} vs {aligned} aligned"
        );
    }

    /// A loud 1 kHz component next to a quiet 2 kHz component reports the
    /// masking pair with its depth; a flat spectrum reports none.
    #[test]
    fn masking_pairs_report_a_loud_band_burying_a_quiet_neighbor() {
        let fs = 48_000.0;
        let loud = sine(1000.0, -10.0, 0.4);
        let quiet = sine(2000.0, -40.0, 0.4);
        let mix: Vec<f64> = loud.iter().zip(&quiet).map(|(a, b)| a + b).collect();
        let mut a = Analyzer::new(19_200, fs);
        let levels = a.band_levels(&[&mix]);
        let pairs = masking_pairs(&levels);
        assert!(
            pairs.iter().any(|p| p.0 == 1000.0 && p.1 == 2000.0),
            "expected 1000 -> 2000 masking pair in {pairs:?}"
        );
        let depth = pairs
            .iter()
            .find(|p| p.0 == 1000.0 && p.1 == 2000.0)
            .unwrap()
            .2;
        assert!(depth > 20.0, "depth {depth}");

        // Two equal-level sines an octave apart: neither buries the other.
        let a_ = sine(1000.0, -20.0, 0.4);
        let b_ = sine(2000.0, -20.0, 0.4);
        let flat: Vec<f64> = a_.iter().zip(&b_).map(|(x, y)| x + y).collect();
        let mut a2 = Analyzer::new(19_200, fs);
        let levels2 = a2.band_levels(&[&flat]);
        assert!(
            !masking_pairs(&levels2)
                .iter()
                .any(|p| (p.0 == 1000.0 && p.1 == 2000.0) || (p.0 == 2000.0 && p.1 == 1000.0)),
            "equal-level bands must not pair"
        );
    }

    /// A reused analyzer carries no state between calls: the second stereo
    /// transform of the same input must equal a fresh analyzer's first. This
    /// is the #28 review repro — the imaginary zero-pad tail of `re`/`im` is
    /// shared scratch, and a stale tail there lifted band 0 to -103.6 dB
    /// on the second window (vs -183.3 fresh). Fails without the
    /// `im[analysis_len..]` zeroing.
    #[test]
    fn a_reused_analyzer_zeros_both_pads_between_calls() {
        let fs = 48_000.0;
        let left = sine(1000.0, -23.0, 0.4);
        let right = sine(700.0, -23.0, 0.4);
        let mut fresh = Analyzer::new(19_200, fs);
        let reference = fresh.band_levels(&[&left, &right]);
        let mut reused = Analyzer::new(19_200, fs);
        // Dirty the shared buffers with a different signal first.
        let dirt_l = sine(300.0, -6.0, 0.4);
        let dirt_r = sine(9000.0, -6.0, 0.4);
        let _ = reused.band_levels(&[&dirt_l, &dirt_r]);
        let second = reused.band_levels(&[&left, &right]);
        assert_eq!(
            second, reference,
            "the second call on a reused analyzer must match a fresh one"
        );
    }

    /// Digital silence yields null bands and no pairs.
    #[test]
    fn silence_reads_null_not_nan() {
        let ch = vec![0.0f64; 19_200];
        let mut a = Analyzer::new(19_200, 48_000.0);
        let levels = a.band_levels(&[&ch]);
        assert!(levels.iter().all(|l| l.is_none()));
        assert!(masking_pairs(&levels).is_empty());
    }
}
