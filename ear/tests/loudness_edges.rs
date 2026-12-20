//! Integrated loudness at its edges: the shortest input, the gates, channel handling, and a bad
//! sample late in a file (which must not be silently gated away).

use omarchy_studio_ear::loudness::integrated_lufs;
use std::f64::consts::PI;

const FS: f64 = 48_000.0;
const BLOCK: usize = 19_200; // 400 ms

fn sine(frames: usize, dbfs: f64) -> Vec<f64> {
    sine_at(frames, dbfs, FS)
}

fn sine_at(frames: usize, dbfs: f64, fs: f64) -> Vec<f64> {
    let amp = 10f64.powf(dbfs / 20.0);
    (0..frames)
        .map(|n| amp * (2.0 * PI * 997.0 * n as f64 / fs).sin())
        .collect()
}

fn lufs(channels: &[Vec<f64>]) -> f64 {
    integrated_lufs(channels, FS).expect("this input is measurable")
}

#[test]
fn exactly_one_block_is_enough_and_one_frame_less_is_not() {
    let ok = integrated_lufs(&[sine(BLOCK, -20.0)], FS).expect("exactly one 400 ms block");
    assert!(ok.is_finite() && (-24.0..-22.0).contains(&ok), "{ok}");
    let err = integrated_lufs(&[sine(BLOCK - 1, -20.0)], FS).unwrap_err();
    assert_eq!(err, "input shorter than one 400 ms block");
}

#[test]
fn a_final_block_that_ends_exactly_at_the_end_is_counted() {
    // Blocks start every 4800 frames: 19200 + 4800 frames hold two blocks, the second ending at the
    // last frame. Loud tail only in that second block: dropping it would change the reading.
    let mut ch = sine(BLOCK + 4_800, -20.0);
    for s in ch.iter_mut().skip(BLOCK) {
        *s *= 10.0; // +20 dB on the last 4800 frames
    }
    let with_tail = lufs(&[ch.clone()]);
    let without = lufs(&[ch[..BLOCK + 4_799].to_vec()]);
    assert!(
        with_tail > without + 0.5,
        "the last block is dropped: {with_tail} vs {without}"
    );
}

#[test]
fn quiet_passages_are_gated_out_below_ten_lu_under_the_loud_ones() {
    // 6 s at -20 dBFS then 4 s at -45 dBFS: the quiet part sits 25 LU down and is not averaged in
    // (the few blocks that straddle the change keep it within a fraction of a LU).
    let mut ch = sine(6 * 48_000, -20.0);
    ch.extend(sine(4 * 48_000, -45.0));
    let gated = lufs(&[ch]);
    let loud_only = lufs(&[sine(6 * 48_000, -20.0)]);
    assert!((gated - loud_only).abs() < 0.3, "{gated} vs {loud_only}");
    // A quiet passage only 6 LU down is inside the relative gate and does pull the reading down.
    let mut ch = sine(6 * 48_000, -20.0);
    ch.extend(sine(4 * 48_000, -26.0));
    let mixed = lufs(&[ch]);
    assert!(
        mixed < loud_only - 0.5 && mixed > loud_only - 6.0,
        "{mixed} vs {loud_only}"
    );
}

#[test]
fn input_under_the_absolute_gate_is_an_error_and_does_not_count_when_mixed_in() {
    let err = integrated_lufs(&[sine(3 * 48_000, -90.0)], FS).unwrap_err();
    assert_eq!(err, "all blocks below the absolute gate");
    let err = integrated_lufs(&[vec![0.0; 3 * 48_000]], FS).unwrap_err();
    assert_eq!(err, "all blocks below the absolute gate");
    let mut ch = sine(4 * 48_000, -90.0);
    ch.extend(sine(4 * 48_000, -23.0));
    let mixed = lufs(&[ch]);
    let alone = lufs(&[sine(4 * 48_000, -23.0)]);
    assert!((mixed - alone).abs() < 0.3, "{mixed} vs {alone}");
}

#[test]
fn stereo_adds_power_and_the_arguments_are_checked() {
    let mono = lufs(&[sine(2 * 48_000, -23.0)]);
    let both = lufs(&[sine(2 * 48_000, -23.0), sine(2 * 48_000, -23.0)]);
    assert!((both - mono - 3.0103).abs() < 0.01, "{both} vs {mono}");
    // Silence on one channel leaves the other channel's power alone.
    let one_side = lufs(&[sine(2 * 48_000, -23.0), vec![0.0; 2 * 48_000]]);
    assert!((one_side - mono).abs() < 0.01, "{one_side} vs {mono}");
    assert_eq!(integrated_lufs(&[], FS).unwrap_err(), "no channels");
    let err = integrated_lufs(&[sine(BLOCK, -20.0), sine(BLOCK + 1, -20.0)], FS).unwrap_err();
    assert_eq!(err, "channel length mismatch");
    // 44.1 kHz is metered via the bilinear-transform K-weighting (not
    // refused): a -20 dBFS 997 Hz tone reads -20 dBFS RMS = -23.01 LUFS
    // within 0.1 (the 997 Hz cascade offset cancels against -0.691).
    let lufs = integrated_lufs(&[sine_at((2.0f64 * 44_100.0) as usize, -20.0, 44_100.0)], 44_100.0).unwrap();
    assert!((lufs + 23.01).abs() < 0.1, "{lufs}");
}

#[test]
fn a_bad_sample_late_in_the_file_is_an_error_not_a_gated_reading_of_the_clean_part() {
    // The K-weighting filter turns one NaN into NaN for every later block; those blocks read as
    // silence, fall under the absolute gate, and the clean first seconds would be reported alone.
    for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
        let clean = sine(3 * 48_000, -23.0);
        let mut ch = clean.clone();
        ch[2 * 48_000 + 500] = bad;
        let err = integrated_lufs(&[ch], FS).unwrap_err();
        assert!(err.contains("non-finite"), "{bad}: {err}");
        // In the second channel too.
        let mut right = clean.clone();
        right[100] = bad;
        let err = integrated_lufs(&[clean, right], FS).unwrap_err();
        assert!(err.contains("non-finite"), "{bad} (right): {err}");
    }
}
