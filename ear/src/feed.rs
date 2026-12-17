//! The real-time meter feed: raw f32 PCM frames on stdin (interleaved), one
//! JSON meter line per 400 ms window. The K-weighting filter state persists
//! across chunks, so a stream split at arbitrary frame boundaries meters
//! identically to the same stream read whole. Momentary is the window's
//! BS.1770-4 loudness, short-term the 3 s rolling mean of window powers, and
//! true peak runs the whole-file 4x FIR over each closed window. The window
//! also yields the 31-band third-octave spectrum, the stereo correlation
//! coefficient, the crest factor, and the frequency-masking pairs derived
//! from the spectrum. The window stores the raw samples: true peak, the
//! spectrum, correlation and crest are all unweighted measures by spec —
//! only the loudness path consumes K-weighted energy, and it only needs the
//! running sum.

use crate::loudness::{k_weight_pair, Biquad};
use crate::measures;
use crate::peak;
use crate::spectrum;

/// Meters a continuous stream. Deterministic: identical frame sequences
/// produce identical lines regardless of how stdin chunked them.
pub struct MeterFeed {
    sample_rate: f64,
    stages: Vec<[Biquad; 2]>,
    /// The open window's raw (unweighted) samples per channel.
    window: Vec<Vec<f64>>,
    /// K-weighted energy of the open window; loudness only needs the sum.
    power: f64,
    /// (power sum, frames) per window inside the 3 s short-term ring.
    ring: Vec<(f64, usize)>,
    ring_frames: usize,
    step: usize,
    t_s: f64,
    spectrum: spectrum::Analyzer,
}

impl MeterFeed {
    pub fn new(sample_rate: f64, channels: usize) -> Self {
        let step = (0.4 * sample_rate) as usize;
        Self {
            stages: (0..channels).map(|_| k_weight_pair()).collect(),
            sample_rate,
            window: vec![Vec::new(); channels],
            power: 0.0,
            ring: Vec::new(),
            ring_frames: 0,
            step,
            t_s: 0.0,
            spectrum: spectrum::Analyzer::new(step, sample_rate),
        }
    }

    /// Push one interleaved frame; returns the meter line when a window
    /// completes. Samples are normalized to f32 precision: the feed's input
    /// domain is f32 PCM (stdin and the tap both carry f32 LE frames), so
    /// callers presenting the same PCM must meter identically bit-for-bit.
    pub fn push_frame(&mut self, frame: &[f64]) -> Option<String> {
        for (ch, value) in frame.iter().enumerate().take(self.stages.len()) {
            let raw = *value as f32 as f64;
            // A non-finite sample would poison the recursive K-weighting filter for the rest of
            // the stream: the filter sees silence, and the window's power reads NaN (null).
            let mut v = if raw.is_finite() {
                raw
            } else {
                self.power = f64::NAN;
                0.0
            };
            for stage in self.stages[ch].iter_mut() {
                v = stage.run(v);
            }
            self.power += v * v;
            self.window[ch].push(raw);
        }
        if self.window[0].len() < self.step {
            return None;
        }
        let frames = self.window[0].len() as f64;
        let momentary = block_lufs(self.power, frames);
        self.ring.push((self.power, self.window[0].len()));
        self.ring_frames += self.window[0].len();
        // The short-term ring is exactly 3 s of audio, not 8 rounded windows.
        let ring_limit = (3.0 * self.sample_rate) as usize;
        while self.ring_frames > ring_limit {
            let (_, f) = self.ring.remove(0);
            self.ring_frames -= f;
        }
        let short_term = block_lufs(
            self.ring.iter().map(|(s, _)| *s).sum(),
            self.ring_frames.max(1) as f64,
        );
        let refs: Vec<&[f64]> = self.window.iter().map(Vec::as_slice).collect();
        // True peak on the raw window: BS.1770-4 measures the unweighted
        // signal, so the K-weighting shelf must not inflate it.
        let tp = peak::true_peak_dbtp(&self.window);
        let levels = self.spectrum.band_levels(&refs);
        let correlation = measures::stereo_correlation(&refs);
        let crest = measures::crest_db(&refs);
        let pairs = spectrum::masking_pairs(&levels);
        self.t_s += frames / self.sample_rate;
        self.power = 0.0;
        self.window.iter_mut().for_each(|w| w.clear());
        let tp = json_num(tp, 2);
        let momentary = json_num(momentary, 2);
        let short_term = json_num(short_term, 2);
        let spectrum_db: Vec<String> = levels
            .iter()
            .map(|l| l.map_or_else(|| "null".into(), |v| format!("{v:.2}")))
            .collect();
        let correlation = correlation.map_or_else(|| "null".into(), |v| format!("{v:.3}"));
        let crest = crest.map_or_else(|| "null".into(), |v| format!("{v:.2}"));
        let masking_pairs: Vec<String> = pairs
            .iter()
            .map(|p| {
                format!(
                    "{{\"masker_hz\":{},\"masked_hz\":{},\"depth_db\":{:.2}}}",
                    p.0, p.1, p.2
                )
            })
            .collect();
        Some(format!(
            "{{\"t_s\":{:.3},\"momentary_lufs\":{momentary},\"short_term_lufs\":{short_term},\"true_peak_dbtp\":{tp},\"spectrum_db\":[{}],\"stereo_correlation\":{correlation},\"crest_db\":{crest},\"masking_pairs\":[{}]}}",
            self.t_s,
            spectrum_db.join(","),
            masking_pairs.join(",")
        ))
    }
}

/// Loudness of a block's summed power; NaN when the power is NaN (`f64::max`
/// would swallow it and read the silence floor).
fn block_lufs(sum: f64, frames: f64) -> f64 {
    let power = sum / frames;
    if power.is_nan() {
        return f64::NAN;
    }
    -0.691 + 10.0 * power.max(f64::MIN_POSITIVE).log10()
}

/// A JSON number to `places` decimals, or `null` for NaN and infinity.
fn json_num(v: f64, places: usize) -> String {
    if v.is_finite() {
        format!("{v:.places$}")
    } else {
        "null".into()
    }
}

/// Splits raw f32 LE interleaved bytes into frames and hands each to `sink`.
/// `frame` is the caller's scratch, one entry per channel, so the audio-side
/// reader allocates nothing per read. A trailing partial frame stays in
/// `carry` until the next call completes it: a stream cut at any byte meters
/// like the same stream read whole.
pub fn drain_frames(
    carry: &mut Vec<u8>,
    bytes: &[u8],
    frame: &mut [f32],
    mut sink: impl FnMut(&[f32]),
) {
    let frame_bytes = frame.len() * 4;
    carry.extend_from_slice(bytes);
    let usable = carry.len() - carry.len() % frame_bytes;
    for chunk in carry[..usable].chunks_exact(frame_bytes) {
        for (v, s) in frame.iter_mut().zip(chunk.chunks_exact(4)) {
            *v = f32::from_le_bytes([s[0], s[1], s[2], s[3]]);
        }
        sink(frame);
    }
    carry.drain(..usable);
}

/// Pushes raw f32 LE interleaved bytes through the feed, carrying any
/// partial frame across calls exactly as the serve mode does.
pub fn push_bytes(
    feed: &mut MeterFeed,
    bytes: &[u8],
    carry: &mut Vec<u8>,
    channels: usize,
) -> Vec<String> {
    let mut lines = Vec::new();
    let mut wide = vec![0.0f64; channels];
    drain_frames(carry, bytes, &mut vec![0.0f32; channels], |frame| {
        for (w, v) in wide.iter_mut().zip(frame) {
            *w = *v as f64;
        }
        if let Some(line) = feed.push_frame(&wide) {
            lines.push(line);
        }
    });
    lines
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    /// A reference sine streamed one frame at a time meters at its designed
    /// loudness, and chunking the stream differently changes nothing.
    #[test]
    fn the_feed_is_chunk_independent_and_hits_the_reference() {
        let fs = 48_000.0;
        let amp = 10f64.powf(-23.0 / 20.0); // EBU Tech 3341 test 1: -23 dBFS peak per channel
        let n = fs as usize * 2;
        let frame = |i: usize| {
            let v = amp * (2.0 * PI * 1000.0 * i as f64 / fs).sin();
            vec![v, v]
        };
        let mut a = MeterFeed::new(fs, 2);
        let mut b = MeterFeed::new(fs, 2);
        let mut lines_a = Vec::new();
        let mut lines_b = Vec::new();
        let mut carry: Vec<u8> = Vec::new();
        let mut stream: Vec<u8> = Vec::new();
        for i in 0..n {
            if let Some(line) = a.push_frame(&frame(i)) {
                lines_a.push(line);
            }
            for v in frame(i) {
                stream.extend_from_slice(&(v as f32).to_le_bytes());
            }
        }
        // Arm b receives the same audio as raw f32 bytes in 7-byte pieces (misaligned against the
        // 8-byte stereo frame), through the same splitter serve mode uses.
        let bytes_emitted = stream.len();
        for piece in stream.chunks(7) {
            lines_b.extend(push_bytes(&mut b, piece, &mut carry, 2));
        }
        assert_eq!(bytes_emitted % 8, 0, "the stream ends frame-aligned");
        assert!(carry.is_empty(), "no partial frame may remain");
        assert_eq!(lines_b.len(), 5);
        assert_eq!(lines_a.len(), 5); // 2 s / 400 ms stepped from 0
                                      // Chunk-independence: identical lines, byte for byte.
        assert_eq!(lines_a, lines_b);
        // The designed loudness lands within the calibration tolerance.
        let value: f64 = lines_a[4]
            .split("\"momentary_lufs\":")
            .nth(1)
            .unwrap()
            .split(',')
            .next()
            .unwrap()
            .parse()
            .unwrap();
        assert!((value - (-23.0)).abs() < 0.15, "got {value}");
    }

    /// A stereo line carries the full B1.2 field set: the 31-band spectrum
    /// with the sine's band hot, the correlation at +1, the crest of a sine,
    /// and the masking pair a loud 1 kHz band makes over an audible 2 kHz.
    #[test]
    fn the_line_carries_spectrum_correlation_crest_and_masking() {
        let fs = 48_000.0;
        let amp = 10f64.powf(-10.0 / 20.0);
        let quiet = 10f64.powf(-40.0 / 20.0);
        let n = (0.4 * fs) as usize;
        let frame = |i: usize| {
            let v = amp * (2.0 * PI * 1000.0 * i as f64 / fs).sin()
                + quiet * (2.0 * PI * 2000.0 * i as f64 / fs).sin();
            vec![v, v]
        };
        let mut feed = MeterFeed::new(fs, 2);
        let mut lines: Vec<String> = (0..n * 2)
            .filter_map(|i| feed.push_frame(&frame(i)))
            .collect();
        assert_eq!(lines.len(), 2, "two 400 ms windows must close");
        let line = lines.remove(0);
        // Spectrum: 31 entries, the 1000 Hz band near the sine's RMS level.
        let spec: Vec<&str> = line
            .split("\"spectrum_db\":[")
            .nth(1)
            .unwrap()
            .split(']')
            .next()
            .unwrap()
            .split(',')
            .collect();
        assert_eq!(spec.len(), 31, "{line}");
        let band_1k = spectrum::BANDS_31
            .iter()
            .position(|c| *c == 1000.0)
            .unwrap();
        let band: f64 = spec[band_1k].parse().unwrap();
        assert!((band - (-13.01)).abs() < 0.3, "1 kHz band reads {band}");
        // Identical channels correlate at +1; a sine crests at ~3.01 dB.
        let corr: f64 = line
            .split("\"stereo_correlation\":")
            .nth(1)
            .unwrap()
            .split(',')
            .next()
            .unwrap()
            .parse()
            .unwrap();
        assert!((corr - 1.0).abs() < 0.001, "got {corr}");
        let crest: f64 = line
            .split("\"crest_db\":")
            .nth(1)
            .unwrap()
            .split(',')
            .next()
            .unwrap()
            .parse()
            .unwrap();
        assert!((crest - 3.01).abs() < 0.3, "got {crest}");
        // A -10 dBFS 1 kHz component buries the audible -40 dBFS 2 kHz
        // component: the pair names 1 kHz as the masker of 2 kHz.
        let pairs = line.split("\"masking_pairs\":[").nth(1).unwrap();
        assert!(
            pairs.contains("\"masker_hz\":1000,\"masked_hz\":2000"),
            "{pairs}"
        );
        // Window two reuses the analyzer's shared scratch: the spectrum of
        // the stationary input must be identical, not corrupted by the
        // previous transform's pad tail (the #28 review finding).
        let spec2: Vec<&str> = lines[0]
            .split("\"spectrum_db\":[")
            .nth(1)
            .unwrap()
            .split(']')
            .next()
            .unwrap()
            .split(',')
            .collect();
        assert_eq!(spec, spec2, "window 2 spectrum must match window 1");
    }

    /// True peak reads the unweighted signal: a 15 kHz sine at -6 dBFS sits
    /// inside the K-weighting shelf's lift (~+4 dB at 15 kHz), so a TP read
    /// on the filtered window would overshoot by that shelf. BS.1770-4
    /// measures the raw signal.
    #[test]
    fn true_peak_reads_the_unweighted_signal() {
        let fs = 48_000.0;
        let amp = 10f64.powf(-6.0 / 20.0);
        let n = (0.4 * fs) as usize;
        let frame = |i: usize| {
            let v = amp * (2.0 * PI * 15_000.0 * i as f64 / fs).sin();
            vec![v, v]
        };
        let mut feed = MeterFeed::new(fs, 2);
        let line = (0..n).find_map(|i| feed.push_frame(&frame(i))).unwrap();
        let tp: f64 = line
            .split("\"true_peak_dbtp\":")
            .nth(1)
            .unwrap()
            .split(',')
            .next()
            .unwrap()
            .parse()
            .unwrap();
        assert!(
            tp > -6.2 && tp < -5.3,
            "unweighted TP must read ~-6 dBTP, not the shelf-lifted ~+4: got {tp}"
        );
    }
}
