//! Edges of the stereo measures, the true-peak FIR, the byte-stream splitter and the tap's drop report.

use omarchy_studio_ear::feed::{drain_frames, push_bytes, MeterFeed};
use omarchy_studio_ear::measures::{crest_db, stereo_correlation};
use omarchy_studio_ear::peak::true_peak_dbtp;
use omarchy_studio_ear::tap::{meter_ring, stop_flag, Ring};
use std::sync::atomic::Ordering;

fn close(got: f64, want: f64, tol: f64, what: &str) {
    assert!((got - want).abs() <= tol, "{what}: got {got}, want {want}");
}

/// Pearson correlation removes each channel's mean: a DC offset on either channel changes nothing.
#[test]
fn correlation_ignores_dc_offset() {
    let l = [1.0, 0.0, -1.0, 0.0];
    let r = [1.0, 1.0, -1.0, -1.0];
    let want = 2.0 / 8f64.sqrt();
    close(
        stereo_correlation(&[&l, &r]).unwrap(),
        want,
        1e-12,
        "centred",
    );
    let ld: Vec<f64> = l.iter().map(|v| v + 7.0).collect();
    let rd: Vec<f64> = r.iter().map(|v| v - 300.0).collect();
    close(
        stereo_correlation(&[&ld, &rd]).unwrap(),
        want,
        1e-9,
        "offset",
    );
    // Channels that differ only by gain and offset are perfectly correlated.
    let a = [10.0, 11.0, 10.0, 11.0, 13.0];
    let b: Vec<f64> = a.iter().map(|v| 2.0 * v - 50.0).collect();
    close(
        stereo_correlation(&[&a, &b]).unwrap(),
        1.0,
        1e-12,
        "gain+offset",
    );
    let inv: Vec<f64> = a.iter().map(|v| -v).collect();
    close(
        stereo_correlation(&[&a, &inv]).unwrap(),
        -1.0,
        1e-12,
        "inverted",
    );
}

/// Correlation is undefined, and reads `None`, for mono, unequal lengths, empty channels, and a
/// channel with no variance. Channels past the second are ignored.
#[test]
fn correlation_refuses_inputs_it_cannot_measure() {
    let a = [1.0, 2.0, 3.0, 4.0];
    assert_eq!(stereo_correlation(&[&a]), None, "mono");
    assert_eq!(stereo_correlation(&[]), None, "no channels");
    assert_eq!(stereo_correlation(&[&a, &a[..3]]), None, "unequal");
    assert_eq!(
        stereo_correlation(&[&a[..3], &a]),
        None,
        "unequal, reversed"
    );
    assert_eq!(stereo_correlation(&[&[], &[]]), None, "empty");
    let flat = [5.0; 4];
    assert_eq!(stereo_correlation(&[&a, &flat]), None, "constant right");
    assert_eq!(stereo_correlation(&[&flat, &a]), None, "constant left");
    let third = [9.0, -9.0, 9.0, -9.0];
    close(
        stereo_correlation(&[&a, &a, &third]).unwrap(),
        1.0,
        1e-12,
        "third ignored",
    );
}

/// Crest factor reads the peak against the RMS of every channel together.
#[test]
fn crest_pools_all_channels() {
    // One loud channel, one silent: peak 1, RMS sqrt(1/4) over 2 channels x 2 frames -> 6.02 dB.
    close(
        crest_db(&[&[1.0, 0.0], &[0.0, 0.0]]).unwrap(),
        20.0 * 2f64.log10(),
        1e-12,
        "pooled",
    );
    assert_eq!(crest_db(&[&[0.0, 0.0]]), None, "silence");
    assert_eq!(crest_db(&[]), None, "no channels");
}

/// Values from an independent windowed-sinc design (polyphase 49 taps, each phase normalised to unity
/// DC gain), walked on the 4x grid sample by sample.
#[test]
fn true_peak_matches_an_independent_design() {
    let neg_dc = vec![vec![-0.5; 64]];
    close(
        true_peak_dbtp(&neg_dc),
        -4.9685004030025395,
        1e-9,
        "negative DC block",
    );
    // A negative-going signal's peak is its magnitude: only negative samples, so a peak search on
    // signed values would find nothing.
    let alt: Vec<f64> = (0..32)
        .map(|i| if i % 2 == 0 { 0.5 } else { -0.5 })
        .collect();
    close(
        true_peak_dbtp(&[alt]),
        -4.536667256762461,
        1e-9,
        "alternating",
    );
    close(true_peak_dbtp(&[vec![1.0]]), 0.0, 1e-12, "impulse");
    close(
        true_peak_dbtp(&[vec![-1.0]]),
        0.0,
        1e-12,
        "negative impulse",
    );
    let mut tail = vec![0.0; 10];
    tail.push(1.0);
    close(true_peak_dbtp(&[tail]), 0.0, 1e-12, "impulse after silence");
    assert_eq!(true_peak_dbtp(&[vec![0.0; 8]]), f64::NEG_INFINITY);
    assert_eq!(true_peak_dbtp(&[]), f64::NEG_INFINITY);
}

fn frames_bytes(frames: &[[f32; 2]]) -> Vec<u8> {
    frames
        .iter()
        .flat_map(|f| f.iter().flat_map(|v| v.to_le_bytes()))
        .collect()
}

/// Cutting a stream at any byte yields the same frames in the same order, and the unfinished frame
/// waits in the carry.
#[test]
fn drain_frames_survives_any_chunking() {
    let frames: Vec<[f32; 2]> = (0..40).map(|i| [i as f32 * 0.25, -(i as f32)]).collect();
    let bytes = frames_bytes(&frames);
    for chunk in 1..=19 {
        let mut carry = Vec::new();
        let mut got: Vec<[f32; 2]> = Vec::new();
        let mut scratch = [0.0f32; 2];
        for piece in bytes.chunks(chunk) {
            drain_frames(&mut carry, piece, &mut scratch, |f| got.push([f[0], f[1]]));
            assert!(
                carry.len() < 8,
                "chunk {chunk}: carry {} bytes",
                carry.len()
            );
        }
        assert_eq!(got, frames, "chunk {chunk}");
        assert!(carry.is_empty(), "chunk {chunk}");
    }
    // 11 bytes: one whole stereo frame, three bytes left over.
    let mut carry = Vec::new();
    let mut got = Vec::new();
    drain_frames(&mut carry, &bytes[..11], &mut [0.0f32; 2], |f| {
        got.push(f.to_vec())
    });
    assert_eq!(got, vec![vec![0.0f32, -0.0]]);
    assert_eq!(carry, bytes[8..11], "the partial frame stays in the carry");
    // Mono frames are four bytes.
    let mono: Vec<u8> = [1.5f32, -2.5, 3.5]
        .iter()
        .flat_map(|v| v.to_le_bytes())
        .collect();
    let mut carry = Vec::new();
    let mut got = Vec::new();
    drain_frames(&mut carry, &mono[..10], &mut [0.0f32; 1], |f| {
        got.push(f[0])
    });
    assert_eq!(got, vec![1.5, -2.5]);
    assert_eq!(carry.len(), 2);
}

/// A stream cut in awkward pieces meters like the same stream read whole, through the splitter the
/// serve mode uses.
#[test]
fn push_bytes_is_chunk_independent_across_partial_frames() {
    // 100 Hz: 40-frame windows, so a few windows close in a short stream.
    let frames: Vec<[f32; 2]> = (0..130)
        .map(|i| {
            let v = (0.4 * (i as f64 * 0.7).sin()) as f32;
            [v, v * 0.5]
        })
        .collect();
    let bytes = frames_bytes(&frames);
    let mut whole_feed = MeterFeed::new(100.0, 2);
    let whole = push_bytes(&mut whole_feed, &bytes, &mut Vec::new(), 2);
    assert_eq!(whole.len(), 3);
    for chunk in [1, 3, 7, 9, 13] {
        let mut feed = MeterFeed::new(100.0, 2);
        let mut carry = Vec::new();
        let mut lines = Vec::new();
        for piece in bytes.chunks(chunk) {
            lines.extend(push_bytes(&mut feed, piece, &mut carry, 2));
        }
        assert_eq!(lines, whole, "chunk {chunk}");
        assert_eq!(carry.len(), bytes.len() % 8);
    }
}

fn dropped_of(line: &str) -> Option<usize> {
    line.split("\"dropped_frames\":")
        .nth(1)
        .map(|t| t.trim_end_matches('}').parse().unwrap())
}

/// The tap reports how many frames the ring lost on the first line after the count moves, inside the
/// JSON object, and says nothing while the count is unchanged or zero.
#[test]
fn meter_ring_reports_drops_only_when_the_count_moves() {
    // 50 Hz: 20-frame windows. A 50-frame ring fed 55 frames keeps 50 and drops 5.
    let ring = Ring::new(1, 50);
    for i in 0..55 {
        ring.push_frame(&[(i as f32 * 0.1).sin() * 0.5]);
    }
    assert_eq!(ring.dropped(), 5);
    let stop = stop_flag();
    stop.store(true, Ordering::SeqCst);
    let mut feed = MeterFeed::new(50.0, 1);
    let mut out = Vec::new();
    let lines = meter_ring(&ring, &mut feed, &stop, &mut out).unwrap();
    let text = String::from_utf8(out).unwrap();
    let rows: Vec<&str> = text.lines().collect();
    assert_eq!(lines, 2);
    assert_eq!(rows.len(), 2, "{text}");
    assert_eq!(dropped_of(rows[0]), Some(5), "{}", rows[0]);
    assert!(
        rows[0].ends_with('}') && rows[0].matches('{').count() == 1,
        "{}",
        rows[0]
    );
    assert_eq!(dropped_of(rows[1]), None, "count unchanged: {}", rows[1]);

    // A ring that never drops never reports.
    let clean = Ring::new(1, 64);
    for i in 0..40 {
        clean.push_frame(&[(i as f32 * 0.1).sin() * 0.5]);
    }
    let mut feed = MeterFeed::new(50.0, 1);
    let mut out = Vec::new();
    assert_eq!(meter_ring(&clean, &mut feed, &stop, &mut out).unwrap(), 2);
    assert!(!String::from_utf8(out).unwrap().contains("dropped_frames"));
}

/// A consumer that closes its end stops the meter with a named error rather than a panic.
#[test]
fn meter_ring_stops_when_the_consumer_hangs_up() {
    struct Closed;
    impl std::io::Write for Closed {
        fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
            Err(std::io::ErrorKind::BrokenPipe.into())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
    let ring = Ring::new(1, 64);
    for _ in 0..40 {
        ring.push_frame(&[0.25]);
    }
    let stop = stop_flag();
    stop.store(true, Ordering::SeqCst);
    let mut feed = MeterFeed::new(50.0, 1);
    let err = meter_ring(&ring, &mut feed, &stop, &mut Closed).unwrap_err();
    assert!(err.contains("hung up"), "{err}");
}
