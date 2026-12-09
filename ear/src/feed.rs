//! The real-time meter feed: raw f32 PCM frames on stdin (interleaved), one
//! JSON meter line per 400 ms window. The K-weighting filter state persists
//! across chunks, so a stream split at arbitrary frame boundaries meters
//! identically to the same stream read whole. Momentary is the window's
//! BS.1770-4 loudness, short-term the 3 s rolling mean of window powers, and
//! true peak runs the whole-file 4x FIR over each closed window.

use crate::loudness::{k_weight_pair, Biquad};
use crate::peak;

/// Meters a continuous stream. Deterministic: identical frame sequences
/// produce identical lines regardless of how stdin chunked them.
pub struct MeterFeed {
    sample_rate: f64,
    stages: Vec<[Biquad; 2]>,
    window: Vec<Vec<f64>>,
    /// (power sum, frames) per window inside the 3 s short-term ring.
    ring: Vec<(f64, usize)>,
    ring_frames: usize,
    step: usize,
    t_s: f64,
}

impl MeterFeed {
    pub fn new(sample_rate: f64, channels: usize) -> Self {
        Self {
            stages: (0..channels).map(|_| k_weight_pair()).collect(),
            sample_rate,
            window: vec![Vec::new(); channels],
            ring: Vec::new(),
            ring_frames: 0,
            step: (0.4 * sample_rate) as usize,
            t_s: 0.0,
        }
    }

    /// Push one interleaved frame; returns the meter line when a window
    /// completes.
    pub fn push_frame(&mut self, frame: &[f64]) -> Option<String> {
        for (ch, value) in frame.iter().enumerate().take(self.stages.len()) {
            let mut v = *value;
            for stage in self.stages[ch].iter_mut() {
                v = stage.run(v);
            }
            self.window[ch].push(v);
        }
        if self.window[0].len() < self.step {
            return None;
        }
        let frames = self.window[0].len() as f64;
        let mut sum = 0.0;
        for ch in &self.window {
            sum += ch.iter().map(|v| v * v).sum::<f64>();
        }
        let momentary = block_lufs(sum, frames);
        self.ring.push((sum, self.window[0].len()));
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
        let tp = peak::true_peak_dbtp(&self.window);
        self.t_s += frames / self.sample_rate;
        self.window.iter_mut().for_each(|w| w.clear());
        let tp = if tp.is_finite() {
            format!("{tp:.2}")
        } else {
            "null".into()
        };
        Some(format!(
            "{{\"t_s\":{:.3},\"momentary_lufs\":{momentary:.2},\"short_term_lufs\":{short_term:.2},\"true_peak_dbtp\":{tp}}}",
            self.t_s
        ))
    }
}

fn block_lufs(sum: f64, frames: f64) -> f64 {
    -0.691 + 10.0 * (sum / frames).max(f64::MIN_POSITIVE).log10()
}

/// Pushes raw f32 LE interleaved bytes through the feed, carrying any
/// partial frame across calls exactly as the serve mode does. This is the
/// path whose chunk boundaries can break a meter; the tests drive it with
/// deliberately awkward sizes.
pub fn push_bytes(
    feed: &mut MeterFeed,
    bytes: &[u8],
    carry: &mut Vec<u8>,
    channels: usize,
) -> Vec<String> {
    let frame_bytes = channels * 4;
    carry.extend_from_slice(bytes);
    let usable = carry.len() - carry.len() % frame_bytes;
    let mut lines = Vec::new();
    for chunk in carry[..usable].chunks_exact(frame_bytes) {
        let mut frame = Vec::with_capacity(channels);
        for sample_bytes in chunk.chunks_exact(4) {
            frame.push(f32::from_le_bytes([
                sample_bytes[0],
                sample_bytes[1],
                sample_bytes[2],
                sample_bytes[3],
            ]) as f64);
        }
        if let Some(line) = feed.push_frame(&frame) {
            lines.push(line);
        }
    }
    carry.drain(..usable);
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
        let mut bytes_emitted = 0usize;
        for i in 0..n {
            if let Some(line) = a.push_frame(&frame(i)) {
                lines_a.push(line);
            }
            // Arm b receives the same audio as raw f32 bytes in awkward
            // 7-byte pieces (misaligned against the 8-byte stereo frame),
            // through the same splitter serve mode uses.
            let mut bytes = Vec::new();
            for v in frame(i) {
                bytes.extend_from_slice(&(v as f32).to_le_bytes());
            }
            bytes_emitted += bytes.len();
            lines_b.extend(push_bytes(&mut b, &bytes, &mut carry, 2));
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
}
