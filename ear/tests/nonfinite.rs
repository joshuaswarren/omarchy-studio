//! A NaN or infinite sample (a plugin that blew up, a corrupt float file) must read as "no
//! measurement": `null` in the JSON, never `NaN` (not valid JSON), never a finite-looking number, and
//! one bad sample in a live feed must not leave the meter reading silence for the rest of the stream.

use omarchy_studio_ear::feed::MeterFeed;
use omarchy_studio_ear::{measures, peak};
use std::process::Command;

const BIN: &str = env!("CARGO_BIN_EXE_omarchy-studio-ear");
const BAD: [f64; 3] = [f64::NAN, f64::INFINITY, f64::NEG_INFINITY];
const WINDOW: usize = 19_200; // 0.4 s at 48 kHz

fn sine(frames: usize, amp: f64) -> Vec<f64> {
    (0..frames)
        .map(|n| amp * (2.0 * std::f64::consts::PI * 1000.0 * n as f64 / 48_000.0).sin())
        .collect()
}

#[test]
fn crest_and_correlation_read_none_when_a_sample_is_not_finite() {
    for bad in BAD {
        let mut l = sine(4800, 0.1);
        let r = sine(4800, 0.1);
        l[10] = bad;
        assert_eq!(measures::crest_db(&[&l, &r]), None, "crest with {bad}");
        assert_eq!(
            measures::stereo_correlation(&[&l, &r]),
            None,
            "correlation with {bad}"
        );
        assert_eq!(
            measures::stereo_correlation(&[&r, &l]),
            None,
            "correlation with {bad} in the right channel"
        );
    }
    let l = sine(4800, 0.1);
    assert!(measures::crest_db(&[&l]).unwrap().is_finite());
}

#[test]
fn true_peak_is_not_a_finite_number_when_a_sample_is_not_finite() {
    for bad in BAD {
        let mut ch = sine(4800, 0.1);
        ch[100] = bad;
        let tp = peak::true_peak_dbtp(&[ch]);
        assert!(!tp.is_finite(), "true peak with {bad} read {tp}");
    }
    let tp = peak::true_peak_dbtp(&[sine(4800, 0.1)]);
    assert!((tp + 20.0).abs() < 0.1, "a clean 0.1 sine reads {tp} dBTP");
}

fn field<'a>(line: &'a str, key: &str) -> &'a str {
    let at = line
        .find(&format!("\"{key}\":"))
        .unwrap_or_else(|| panic!("no {key} in {line}"))
        + key.len()
        + 3;
    let rest = &line[at..];
    &rest[..rest.find(',').unwrap()]
}

fn run_feed(bad: f64, clean_windows: usize) -> Vec<String> {
    let mut feed = MeterFeed::new(48_000.0, 1);
    let mut samples = sine(WINDOW, 0.1);
    samples[100] = bad;
    samples.extend(sine(WINDOW * clean_windows, 0.1));
    samples
        .iter()
        .filter_map(|s| feed.push_frame(&[*s]))
        .collect()
}

#[test]
fn a_live_window_with_a_bad_sample_reports_null_not_a_floor_or_nan() {
    for bad in BAD {
        let lines = run_feed(bad, 1);
        let first = &lines[0];
        for key in [
            "momentary_lufs",
            "short_term_lufs",
            "true_peak_dbtp",
            "crest_db",
        ] {
            assert_eq!(field(first, key), "null", "{key} with {bad}: {first}");
        }
        assert!(!first.contains("NaN") && !first.contains("inf"), "{first}");
    }
}

#[test]
fn one_bad_sample_does_not_leave_the_meter_reading_silence() {
    for bad in BAD {
        let lines = run_feed(bad, 9);
        let momentary: f64 = field(&lines[1], "momentary_lufs")
            .parse()
            .unwrap_or_else(|_| panic!("{}", lines[1]));
        assert!(
            (-25.0..-22.0).contains(&momentary),
            "the next clean window reads {momentary} LUFS ({bad})"
        );
        // The bad window stays in the 3 s short-term ring for 7 windows, then leaves it.
        assert_eq!(field(&lines[2], "short_term_lufs"), "null");
        let last = lines.last().unwrap();
        let short_term: f64 = field(last, "short_term_lufs")
            .parse()
            .unwrap_or_else(|_| panic!("{last}"));
        assert!(
            (-25.0..-22.0).contains(&short_term),
            "short-term recovers to {short_term} ({bad})"
        );
        for key in ["momentary_lufs", "short_term_lufs", "true_peak_dbtp"] {
            let decimals = field(last, key).split('.').nth(1).map(str::len);
            assert_eq!(decimals, Some(2), "{key} keeps two decimals: {last}");
        }
        assert_ne!(field(last, "true_peak_dbtp"), "null");
        assert_ne!(field(last, "crest_db"), "null");
    }
}

#[test]
fn the_file_report_has_no_nan_token_for_a_float_file_with_a_bad_sample() {
    let dir = std::env::temp_dir().join(format!("ear-bad-sample-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    for (name, bad) in [("a", f32::NAN), ("b", f32::INFINITY)] {
        let mut samples: Vec<f32> = Vec::new();
        for (n, s) in sine(48_000, 0.1).into_iter().enumerate() {
            let s = s as f32;
            samples.extend([s, if n == 1000 { bad } else { s }]);
        }
        let data: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
        let mut wav = b"RIFF".to_vec();
        wav.extend_from_slice(&(36 + data.len() as u32).to_le_bytes());
        wav.extend_from_slice(b"WAVEfmt ");
        wav.extend_from_slice(&16u32.to_le_bytes());
        for v in [3u16, 2] {
            wav.extend_from_slice(&v.to_le_bytes());
        }
        wav.extend_from_slice(&48_000u32.to_le_bytes());
        wav.extend_from_slice(&(48_000u32 * 8).to_le_bytes());
        wav.extend_from_slice(&8u16.to_le_bytes());
        wav.extend_from_slice(&32u16.to_le_bytes());
        wav.extend_from_slice(b"data");
        wav.extend_from_slice(&(data.len() as u32).to_le_bytes());
        wav.extend_from_slice(&data);
        let path = dir.join(format!("{name}.wav"));
        std::fs::write(&path, wav).unwrap();
        let out = Command::new(BIN).arg(&path).output().unwrap();
        assert!(
            out.status.success(),
            "{name}: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        let json = String::from_utf8(out.stdout).unwrap();
        assert!(
            !json.contains("NaN") && !json.contains("inf"),
            "{name}: {json}"
        );
        for key in ["lufs_i", "true_peak_dbtp", "stereo_correlation", "crest_db"] {
            assert_eq!(field(&json, key), "null", "{name} {key}: {json}");
        }
    }
    let _ = std::fs::remove_dir_all(&dir);
}
