//! The third-octave analyzer against an independent definition, plus the Welch and masking edges.
//!
//! `reference_powers` re-derives the band powers from the documented rule (Hann window, zero pad to
//! a power of two, `2|X|^2 / (N * sum(w^2))` per bin, each bin votes for the nearest band centre on
//! the log scale inside [20 Hz / 2^(1/6), 20 kHz * 2^(1/6)), DC excluded) with a plain DFT, so the
//! FFT, the window, the band map and its two range ends are all pinned by one comparison.

use omarchy_studio_ear::spectrum::{masking_pairs, Analyzer, BANDS_31};
use std::f64::consts::PI;

type Levels = [Option<f64>; 31];

fn reference_powers(x: &[f64], len: usize, fs: f64) -> ([f64; 31], [bool; 31]) {
    let n = len.next_power_of_two();
    let m = len as f64;
    let w: Vec<f64> = (0..len)
        .map(|i| 0.5 - 0.5 * (2.0 * PI * i as f64 / (m - 1.0)).cos())
        .collect();
    let s2: f64 = w.iter().map(|v| v * v).sum();
    let lo = 20.0 * 2f64.powf(-1.0 / 6.0);
    let hi = 20_000.0 * 2f64.powf(1.0 / 6.0);
    let mut powers = [0.0; 31];
    let mut voted = [false; 31];
    for k in 1..=n / 2 {
        let f = k as f64 * fs / n as f64;
        if f < lo || f >= hi {
            continue;
        }
        let band = (0..31)
            .min_by(|a, b| {
                (f / BANDS_31[*a])
                    .ln()
                    .abs()
                    .partial_cmp(&(f / BANDS_31[*b]).ln().abs())
                    .unwrap()
            })
            .unwrap();
        let (mut re, mut im) = (0.0, 0.0);
        for (i, v) in x.iter().take(len).enumerate() {
            let ang = -2.0 * PI * (k * i) as f64 / n as f64;
            re += v * w[i] * ang.cos();
            im += v * w[i] * ang.sin();
        }
        powers[band] += 2.0 * (re * re + im * im) / (n as f64 * s2);
        voted[band] = true;
    }
    (powers, voted)
}

fn to_power(l: Option<f64>) -> f64 {
    l.map_or(0.0, |db| 10f64.powf(db / 10.0))
}

fn assert_matches_reference(got: &Levels, powers: &[f64; 31], voted: &[bool; 31], what: &str) {
    let total: f64 = powers.iter().sum();
    assert!(total > 0.0, "{what}: the probe signal must carry energy");
    for b in 0..31 {
        if voted[b] {
            assert!(got[b].is_some(), "{what}: band {} must read", BANDS_31[b]);
        } else {
            assert!(got[b].is_none(), "{what}: band {} has no bins", BANDS_31[b]);
        }
        let err = (to_power(got[b]) - powers[b]).abs();
        assert!(
            err <= 1e-10 * total,
            "{what}: band {} reads {:?}, reference power {} (total {total})",
            BANDS_31[b],
            got[b],
            powers[b]
        );
    }
}

/// Deterministic noise in [-1, 1) so the probe fills every band.
fn noise(n: usize, seed: u64) -> Vec<f64> {
    let mut s = seed;
    (0..n)
        .map(|_| {
            s = s
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            ((s >> 11) as f64 / (1u64 << 53) as f64) * 2.0 - 1.0
        })
        .collect()
}

fn tone(freq: f64, amp: f64, fs: f64, n: usize) -> Vec<f64> {
    (0..n)
        .map(|i| amp * (2.0 * PI * freq * i as f64 / fs).sin())
        .collect()
}

fn mix(parts: &[Vec<f64>]) -> Vec<f64> {
    (0..parts[0].len())
        .map(|i| parts.iter().map(|p| p[i]).sum())
        .collect()
}

/// A 48 kHz window shorter than its FFT (1000 -> 1024) with energy above the 22.4 kHz band edge
/// and across the audio range: the band edges and the zero pad are both exercised.
#[test]
fn bands_match_the_reference_at_48k() {
    let (fs, len) = (48_000.0, 1000);
    let x = mix(&[
        noise(len, 7),
        tone(23_000.0, 0.8, fs, len),
        tone(21_000.0, 0.4, fs, len),
        tone(1_003.7, 0.5, fs, len),
    ]);
    let (powers, voted) = reference_powers(&x, len, fs);
    let got = Analyzer::new(len, fs).band_levels(&[&x]);
    assert_matches_reference(&got, &powers, &voted, "48 kHz");
}

/// An 8 kHz window with 3.9 Hz bins puts bins on both sides of the 17.8 Hz lower edge; a 14 Hz and a
/// 19 Hz tone leak into them.
#[test]
fn bands_match_the_reference_at_the_low_edge() {
    let (fs, len) = (8_000.0, 1500);
    let x = mix(&[
        noise(len, 11),
        tone(14.0, 0.9, fs, len),
        tone(19.0, 0.9, fs, len),
    ]);
    let (powers, voted) = reference_powers(&x, len, fs);
    let got = Analyzer::new(len, fs).band_levels(&[&x]);
    assert_matches_reference(&got, &powers, &voted, "8 kHz");
}

/// Two channels share one transform; each channel's powers must equal its own reference, and the
/// level is their mean. An odd count leaves the last channel on the single-channel path.
#[test]
fn stereo_and_three_channel_levels_are_the_mean_of_the_channels() {
    let (fs, len) = (8_000.0, 1500);
    let a = mix(&[noise(len, 3), tone(440.0, 0.7, fs, len)]);
    let b = mix(&[noise(len, 5), tone(1250.0, 0.3, fs, len)]);
    let c = noise(len, 9);
    let (pa, va) = reference_powers(&a, len, fs);
    let (pb, _) = reference_powers(&b, len, fs);
    let (pc, _) = reference_powers(&c, len, fs);
    let mut an = Analyzer::new(len, fs);
    for (set, name) in [
        (vec![&a[..], &b[..]], "stereo"),
        (vec![&a[..], &b[..], &c[..]], "three channels"),
    ] {
        let mut mean = [0.0; 31];
        for band in 0..31 {
            let chans = [&pa, &pb, &pc];
            mean[band] =
                chans.iter().take(set.len()).map(|p| p[band]).sum::<f64>() / set.len() as f64;
        }
        assert_matches_reference(&an.band_levels(&set), &mean, &va, name);
    }
}

/// Input shorter than the analysis window reads as the same input zero-padded to it, and input
/// longer than the window reads as its first `analysis_len` samples.
#[test]
fn short_input_pads_and_long_input_truncates() {
    let (fs, len) = (8_000.0, 1500);
    let full = mix(&[noise(2400, 21), tone(700.0, 0.6, fs, 2400)]);
    let short = &full[..400];
    let mut padded = short.to_vec();
    padded.resize(len, 0.0);
    let other = noise(900, 22);
    let mut other_padded = other[..400].to_vec();
    other_padded.resize(len, 0.0);
    let mut an = Analyzer::new(len, fs);
    assert_eq!(
        an.band_levels(&[short]),
        an.band_levels(&[&padded]),
        "mono short"
    );
    assert_eq!(
        an.band_levels(&[short, &other[..400]]),
        an.band_levels(&[&padded, &other_padded]),
        "stereo short"
    );
    // A stereo pair of unequal lengths reads both cut to the shorter.
    assert_eq!(
        an.band_levels(&[short, &other]),
        an.band_levels(&[short, &other[..400]]),
        "stereo unequal"
    );
    assert_eq!(
        an.band_levels(&[&full]),
        an.band_levels(&[&full[..len]]),
        "mono long"
    );
    assert_eq!(
        an.band_levels(&[&full, &full]),
        an.band_levels(&[&full[..len], &full[..len]]),
        "stereo long"
    );
}

fn mean_levels(windows: &[Levels]) -> Levels {
    let mut out = [None; 31];
    for b in 0..31 {
        let p: f64 = windows.iter().map(|w| to_power(w[b])).sum::<f64>() / windows.len() as f64;
        out[b] = if p > 0.0 {
            Some(10.0 * p.log10())
        } else {
            None
        };
    }
    out
}

fn assert_levels_close(a: &Levels, b: &Levels, what: &str) {
    for i in 0..31 {
        match (a[i], b[i]) {
            (None, None) => {}
            (Some(x), Some(y)) => assert!(
                (x - y).abs() < 1e-9,
                "{what}: band {} reads {x} vs {y}",
                BANDS_31[i]
            ),
            other => panic!("{what}: band {} differs: {other:?}", BANDS_31[i]),
        }
    }
}

/// Windows of 2 s analysis_len with a 1 s hop: the Welch mean is the power mean of the full windows
/// at hop spacing. A trailing partial window counts only when no full window exists.
#[test]
fn welch_mean_averages_full_windows_at_half_overlap() {
    let (fs, len) = (8_000.0, 400);
    let hop = len / 2;
    let mut an = Analyzer::new(len, fs);
    // Each hop-sized segment carries a different tone, so every window differs.
    let seg = |f: f64, amp: f64, i0: usize| -> Vec<f64> {
        (0..hop)
            .map(|i| amp * (2.0 * PI * f * (i0 + i) as f64 / fs).sin())
            .collect()
    };
    let x: Vec<f64> = [
        seg(300.0, 0.8, 0),
        seg(900.0, 0.5, hop),
        seg(2100.0, 0.3, 2 * hop),
        seg(500.0, 0.9, 3 * hop),
    ]
    .concat();
    let mut ref_an = Analyzer::new(len, fs);
    let mut windows = |count: usize| -> Vec<Levels> {
        (0..count)
            .map(|w| ref_an.band_levels(&[&x[w * hop..w * hop + len]]))
            .collect()
    };
    // 4 hops = 800 samples = three full windows at 0, 200, 400.
    let want3 = mean_levels(&windows(3));
    assert_levels_close(&an.band_levels_mean(&[&x]), &want3, "three full windows");
    // Exactly two windows: len + hop samples. The second window ends on the last sample.
    let two = &x[..len + hop];
    let want2 = mean_levels(&windows(2));
    assert_levels_close(
        &an.band_levels_mean(&[two]),
        &want2,
        "two windows, exact end",
    );
    // One full window plus a partial one: the partial window is dropped.
    let partial = &x[..len + hop / 2];
    let want1 = mean_levels(&windows(1));
    assert_levels_close(
        &an.band_levels_mean(&[partial]),
        &want1,
        "partial tail dropped",
    );
    // Exactly one window.
    assert_levels_close(&an.band_levels_mean(&[&x[..len]]), &want1, "one window");
    // Shorter than a window: the single partial window is all there is.
    let short = &x[..hop];
    assert_levels_close(
        &an.band_levels_mean(&[short]),
        &an.band_levels(&[short]),
        "short input",
    );
}

/// The two-channel and three-channel Welch paths use the same windows; stereo input with unequal
/// lengths reads as both channels cut to the shorter one.
#[test]
fn welch_mean_handles_stereo_odd_channels_and_unequal_lengths() {
    let (fs, len) = (8_000.0, 400);
    let hop = len / 2;
    let a = mix(&[noise(1000, 31), tone(600.0, 0.5, fs, 1000)]);
    let b = mix(&[noise(1000, 32), tone(1800.0, 0.4, fs, 1000)]);
    let c = noise(1000, 33);
    let mut an = Analyzer::new(len, fs);
    // Stereo equal length: windows at 0, 200, 400, 600 (the window at 600 ends on sample 1000).
    let stereo: Vec<Levels> = (0..4)
        .map(|w| an.band_levels(&[&a[w * hop..w * hop + len], &b[w * hop..w * hop + len]]))
        .collect();
    assert_levels_close(
        &an.band_levels_mean(&[&a, &b]),
        &mean_levels(&stereo),
        "stereo",
    );
    // Unequal: a is longer. Same result as truncating a to b's length.
    assert_levels_close(
        &an.band_levels_mean(&[&a, &b[..700]]),
        &an.band_levels_mean(&[&a[..700], &b[..700]]),
        "unequal, first longer",
    );
    assert_levels_close(
        &an.band_levels_mean(&[&a[..700], &b]),
        &an.band_levels_mean(&[&a[..700], &b[..700]]),
        "unequal, second longer",
    );
    // Unequal, with the shorter channel under one window: the same single partial window.
    assert_levels_close(
        &an.band_levels_mean(&[&a[..150], &b]),
        &an.band_levels_mean(&[&a[..150], &b[..150]]),
        "unequal, first shorter than a window",
    );
    assert_levels_close(
        &an.band_levels_mean(&[&a, &b[..150]]),
        &an.band_levels_mean(&[&a[..150], &b[..150]]),
        "unequal, second shorter than a window",
    );
    // Three channels: the pair's windows and the mono channel's windows share one divisor, so the
    // mean is the average over all three channels' per-window powers.
    let per_channel_mean: Vec<Levels> = [&a, &b, &c]
        .iter()
        .map(|ch| {
            let w: Vec<Levels> = (0..4)
                .map(|w| an.band_levels(&[&ch[w * hop..w * hop + len]]))
                .collect();
            mean_levels(&w)
        })
        .collect();
    assert_levels_close(
        &an.band_levels_mean(&[&a, &b, &c]),
        &mean_levels(&per_channel_mean),
        "three channels",
    );
    // Four channels, all shorter than a window: both pairs keep their one partial window.
    let d = noise(150, 34);
    assert_levels_close(
        &an.band_levels_mean(&[&a[..150], &b[..150], &c[..150], &d]),
        &an.band_levels(&[&a[..150], &b[..150], &c[..150], &d]),
        "short four channels",
    );
    // Odd mono tail with a short pair: windows exist even with zero full windows.
    let (sa, sb, sc) = (&a[..150], &b[..150], &c[..150]);
    assert_levels_close(
        &an.band_levels_mean(&[sa, sb, sc]),
        &an.band_levels(&[sa, sb, sc]),
        "short three channels",
    );
}

/// Welch on empty channels reads silence, not a panic.
#[test]
fn welch_mean_of_nothing_is_silent() {
    let mut an = Analyzer::new(400, 8_000.0);
    let none: [&[f64]; 0] = [];
    assert!(an.band_levels_mean(&none).iter().all(Option::is_none));
    assert!(an.band_levels_mean(&[&[], &[]]).iter().all(Option::is_none));
    assert!(an.band_levels(&[&[]]).iter().all(Option::is_none));
}

fn levels_with(entries: &[(usize, f64)]) -> Levels {
    let mut l = [None; 31];
    for (i, v) in entries {
        l[*i] = Some(*v);
    }
    l
}

/// A pair needs the masker at least 10 dB above the victim. Exactly 10 counts, a hair under does not.
#[test]
fn masking_depth_threshold_is_inclusive_at_ten_db() {
    let at = masking_pairs(&levels_with(&[(10, -40.0), (11, -50.0)]));
    assert_eq!(at, vec![(BANDS_31[10], BANDS_31[11], 10.0)]);
    let under = masking_pairs(&levels_with(&[(10, -40.0), (11, -49.99)]));
    assert!(under.is_empty(), "{under:?}");
}

/// A victim must carry audible energy: -70 dB counts, below it nothing is there to mask.
#[test]
fn masking_victim_floor_is_inclusive_at_minus_seventy() {
    let at = masking_pairs(&levels_with(&[(10, -20.0), (11, -70.0)]));
    assert_eq!(at, vec![(BANDS_31[10], BANDS_31[11], 50.0)]);
    let below = masking_pairs(&levels_with(&[(10, -20.0), (11, -70.01)]));
    assert!(below.is_empty(), "{below:?}");
}

/// Bands up to three positions away (one octave) mask each other; four away do not, at either end
/// of the range and in either direction.
#[test]
fn masking_reaches_three_bands_and_no_further() {
    for (masker, victim, reported) in [
        (10, 13, true),
        (10, 14, false),
        (13, 10, true),
        (14, 10, false),
        (0, 3, true),
        (0, 4, false),
        (30, 27, true),
        (30, 26, false),
        (2, 20, false),
        (20, 2, false),
    ] {
        let pairs = masking_pairs(&levels_with(&[(masker, -10.0), (victim, -40.0)]));
        let found = pairs
            .iter()
            .any(|p| p.0 == BANDS_31[masker] && p.1 == BANDS_31[victim]);
        assert_eq!(
            found, reported,
            "masker {masker} victim {victim}: {pairs:?}"
        );
    }
}

/// A silent band neither masks nor is masked, and a band never masks itself.
#[test]
fn masking_ignores_silent_bands_and_self() {
    assert!(masking_pairs(&[None; 31]).is_empty());
    assert!(masking_pairs(&levels_with(&[(10, -10.0)])).is_empty());
    let lone_quiet = masking_pairs(&levels_with(&[(10, -10.0), (11, -40.0), (12, -45.0)]));
    assert!(
        lone_quiet.iter().all(|p| p.0 == BANDS_31[10]),
        "{lone_quiet:?}"
    );
}

/// The report keeps the eight deepest pairs, deepest first, ties by masker then victim.
#[test]
fn masking_keeps_the_eight_deepest_in_order() {
    let mut entries = vec![(15, -5.0)];
    // Victims 12..=14 and 16..=18 at graded depths, plus two more maskers to overflow the cap.
    for (b, db) in [
        (12, -15.0),
        (13, -25.0),
        (14, -35.0),
        (16, -45.0),
        (17, -55.0),
        (18, -65.0),
    ] {
        entries.push((b, db));
    }
    let pairs = masking_pairs(&levels_with(&entries));
    assert_eq!(pairs.len(), 8, "{pairs:?}");
    for w in pairs.windows(2) {
        assert!(w[0].2 >= w[1].2, "deepest first: {pairs:?}");
    }
    assert_eq!(pairs[0], (BANDS_31[15], BANDS_31[18], 60.0));
    // Equal depth: the lower masker first, then the lower victim.
    let tie = masking_pairs(&levels_with(&[
        (10, -20.0),
        (11, -20.0),
        (12, -40.0),
        (9, -40.0),
    ]));
    let want: Vec<(f64, f64, f64)> = [(10, 9), (10, 12), (11, 9), (11, 12)]
        .iter()
        .map(|(m, v)| (BANDS_31[*m], BANDS_31[*v], 20.0))
        .collect();
    assert_eq!(tie, want);
}
