//! Tonal regression for the ear meters, recorded to `tests/quality.snap`.
//! Pattern from SuperDuper DSP: fixed probes through the real meter path; a
//! change in any number is a change in how the ear hears, and the test fails
//! until the snapshot is re-recorded on purpose:
//!
//! ```text
//! OMARCHY_STUDIO_UPDATE_SNAPSHOTS=1 cargo test -p omarchy-studio-ear --test quality
//! ```
//!
//! A snapshot diff in review then reads as "this change made the 1 kHz band
//! 0.4 dB quieter and moved the inter-sample peak" — a decision, not an
//! accident.

use omarchy_studio_ear::loudness::integrated_lufs;
use omarchy_studio_ear::measures::{crest_db, stereo_correlation};
use omarchy_studio_ear::peak::true_peak_dbtp;
use omarchy_studio_ear::snapshot::Suite;
use omarchy_studio_ear::spectrum::{masking_pairs, Analyzer, BANDS_31};
use std::f64::consts::PI;

const FS: f64 = 48_000.0;

fn sine(freq: f64, db: f64, seconds: f64) -> Vec<f64> {
    let amp = 10f64.powf(db / 20.0);
    let n = (seconds * FS) as usize;
    (0..n)
        .map(|i| amp * (2.0 * PI * freq * i as f64 / FS).sin())
        .collect()
}

fn db(x: f64) -> f64 {
    20.0 * x.max(f64::MIN_POSITIVE).log10()
}

fn band_level(refs: &[&[f64]], hz: f64) -> f64 {
    let len = refs.iter().map(|c| c.len()).max().unwrap_or(0);
    let mut analyzer = Analyzer::new(len, FS);
    let levels = analyzer.band_levels_mean(refs);
    let idx = BANDS_31
        .iter()
        .position(|c| (*c - hz).abs() < 1e-9)
        .expect("probe hz is a band center");
    levels[idx].expect("probe band carries energy")
}

#[test]
fn tonal_quality_snapshot() {
    let mut s = Suite::new(
        "ear",
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/quality.snap"),
    )
    .default_tolerance(0.05);

    // EBU Tech 3341 test 1: 997 Hz stereo at -23 dBFS peak.
    let tone = sine(997.0, -23.0, 2.0);
    let both = [tone.clone(), tone];
    s.record("ebu_997_lufs_i", integrated_lufs(&both, FS).unwrap());
    // true_peak_dbtp is already in dB; db() below converts linear amplitudes.
    s.record("ebu_997_true_peak_db", true_peak_dbtp(&both));
    let refs: Vec<&[f64]> = both.iter().map(|c| c.as_slice()).collect();
    s.record("ebu_997_crest_db", crest_db(&refs).unwrap());
    s.record("ebu_997_correlation", stereo_correlation(&refs).unwrap());
    s.record("ebu_997_band_1000_db", band_level(&refs, 1000.0));
    s.record("ebu_997_band_8000_db", band_level(&refs, 8000.0));
    let mut analyzer = Analyzer::new(19_200, FS);
    let pairs = masking_pairs(&analyzer.band_levels(&refs));
    s.record("ebu_997_masking_pairs", pairs.len() as f64);

    // Inter-sample peak probe: 0.2·fs sine, sample peak 0.9511 (-0.434 dBFS).
    let ch: Vec<f64> = (0..48_000).map(|i| (2.0 * PI * 0.2 * i as f64).sin()).collect();
    let sample_peak = ch.iter().fold(0.0f64, |m, v| m.max(v.abs()));
    let tp = true_peak_dbtp(&[ch]);
    s.record("fifth_rate_true_peak_db", tp);
    s.record("fifth_rate_sample_peak_db", db(sample_peak));
    s.record("fifth_rate_intersample_delta", tp - db(sample_peak));

    // A planted masking pair: 1 kHz at -10 next to 2 kHz at -40.
    let a = sine(1000.0, -10.0, 0.4);
    let b = sine(2000.0, -40.0, 0.4);
    let mix: Vec<f64> = a.iter().zip(&b).map(|(x, y)| x + y).collect();
    let mut analyzer = Analyzer::new(mix.len(), FS);
    let pairs = masking_pairs(&analyzer.band_levels(&[&mix]));
    s.record(
        "masked_pair_depth_db",
        pairs
            .iter()
            .find(|(m, v, _)| *m == 1000.0 && *v == 2000.0)
            .map(|p| p.2)
            .unwrap_or(f64::NEG_INFINITY),
    );

    // Seeded noise probe: tonal balance bands, decorrelation, crest.
    let mut rng = 0x9e37_79b9u32;
    let noise: Vec<f64> = (0..19_200)
        .map(|_| {
            rng ^= rng << 13;
            rng ^= rng >> 17;
            rng ^= rng << 5;
            rng as f64 / 2147483648.0 - 1.0
        })
        .collect();
    let noise_r: Vec<f64> = noise.iter().rev().copied().collect();
    let refs: Vec<&[f64]> = vec![noise.as_slice(), noise_r.as_slice()];
    s.record("noise_correlation", stereo_correlation(&refs).unwrap());
    s.record("noise_crest_db", crest_db(&refs).unwrap());
    s.record("noise_band_100_db", band_level(&refs, 100.0));
    s.record("noise_band_1000_db", band_level(&refs, 1000.0));
    s.record("noise_band_8000_db", band_level(&refs, 8000.0));

    s.finish();
}
