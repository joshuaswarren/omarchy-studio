//! Pins the known-answer calibration list (`omarchy-studio-ear controls`):
//! one test per control, the list order itself, the judges-go-red meta test,
//! and a green table run. Pattern from SuperDuper DSP's sdsp-bus
//! tests/controls.rs.

use omarchy_studio_ear::controls::{self, judge_gate_fails, judge_gate_pass, judge_masking_pair, judge_near, judge_no_masking_pair, judge_none};
use omarchy_studio_ear::dspgate::{evaluate, STRESS_MAX_PEAK};
use std::collections::BTreeMap;

/// Pinned ids, in the order the table prints them.
const PINNED: &[&str] = &[
    "loudness-ebu-997",
    "loudness-silence-null",
    "loudness-channel-sum",
    "peak-inter-sample",
    "peak-unity",
    "peak-silence-null",
    "band-1k",
    "band-silence-null",
    "masking-planted",
    "masking-null",
    "corr-in-phase",
    "corr-inverted",
    "corr-null-mono",
    "crest-sine",
    "crest-dc",
    "feed-window-lufs",
    "gate-clean",
    "gate-planted-nonfinite",
    "gate-planted-dc",
    "gate-planted-click",
    "gate-planted-cpu",
    "gate-planted-stress",
    "gate-missing-render",
    "gate-empty-timing",
    "gate-invalid-limit",
    "gate-empty-render",
];

fn pass(id: &str) {
    match controls::check(id) {
        Ok(measured) => println!("{id}: {measured}"),
        Err(e) => panic!("{id}: {e}"),
    }
}

#[test]
fn loudness_ebu_997() {
    pass("loudness-ebu-997")
}

#[test]
fn loudness_silence_null() {
    pass("loudness-silence-null")
}

#[test]
fn loudness_channel_sum() {
    pass("loudness-channel-sum")
}

#[test]
fn peak_inter_sample() {
    pass("peak-inter-sample")
}

#[test]
fn peak_unity() {
    pass("peak-unity")
}

#[test]
fn peak_silence_null() {
    pass("peak-silence-null")
}

#[test]
fn band_1k() {
    pass("band-1k")
}

#[test]
fn band_silence_null() {
    pass("band-silence-null")
}

#[test]
fn masking_planted() {
    pass("masking-planted")
}

#[test]
fn masking_null() {
    pass("masking-null")
}

#[test]
fn corr_in_phase() {
    pass("corr-in-phase")
}

#[test]
fn corr_inverted() {
    pass("corr-inverted")
}

#[test]
fn corr_null_mono() {
    pass("corr-null-mono")
}

#[test]
fn crest_sine() {
    pass("crest-sine")
}

#[test]
fn crest_dc() {
    pass("crest-dc")
}

#[test]
fn feed_window_lufs() {
    pass("feed-window-lufs")
}

#[test]
fn gate_clean() {
    pass("gate-clean")
}

#[test]
fn gate_planted_nonfinite() {
    pass("gate-planted-nonfinite")
}

#[test]
fn gate_planted_dc() {
    pass("gate-planted-dc")
}

#[test]
fn gate_planted_click() {
    pass("gate-planted-click")
}

#[test]
fn gate_planted_cpu() {
    pass("gate-planted-cpu")
}

#[test]
fn gate_planted_stress() {
    pass("gate-planted-stress")
}

#[test]
fn gate_missing_render() {
    pass("gate-missing-render")
}

#[test]
fn gate_empty_timing() {
    pass("gate-empty-timing")
}

#[test]
fn gate_invalid_limit() {
    pass("gate-invalid-limit")
}

#[test]
fn gate_empty_render() {
    pass("gate-empty-render")
}

#[test]
fn every_control_is_pinned() {
    let ids: Vec<&str> = controls::all().iter().map(|c| c.id).collect();
    assert_eq!(
        ids, PINNED,
        "a control was added, renamed or removed without its test"
    );
}

fn f32_wav(samples: &[f32]) -> Vec<u8> {
    let data = samples.len() * 4;
    let mut b = Vec::with_capacity(44 + data);
    b.extend_from_slice(b"RIFF");
    b.extend_from_slice(&(36 + data as u32).to_le_bytes());
    b.extend_from_slice(b"WAVEfmt ");
    b.extend_from_slice(&16u32.to_le_bytes());
    b.extend_from_slice(&3u16.to_le_bytes()); // IEEE float
    b.extend_from_slice(&1u16.to_le_bytes()); // mono
    b.extend_from_slice(&48000u32.to_le_bytes());
    b.extend_from_slice(&192000u32.to_le_bytes());
    b.extend_from_slice(&4u16.to_le_bytes());
    b.extend_from_slice(&32u16.to_le_bytes());
    b.extend_from_slice(b"data");
    b.extend_from_slice(&(data as u32).to_le_bytes());
    for s in samples {
        b.extend_from_slice(&s.to_le_bytes());
    }
    b
}

/// A judge that cannot fail is not a control: the pass judge must reject a
/// planted defect, and the planted judge must reject a clean render.
#[test]
fn the_judges_go_red_on_the_wrong_answer() {
    let tone: Vec<f32> = (0..512).map(|i| (i as f32 * 0.1).sin() * 0.1).collect();
    let gate_tone: Vec<f32> = (0..480)
        .map(|i| (i as f32 * 2.0 * std::f32::consts::PI * 997.0 / 48000.0).sin() * 0.5)
        .collect();
    let mut clean = BTreeMap::new();
    for name in ["impulse", "silence", "noise", "stress6db", "sweep", "choke"] {
        clean.insert(name, f32_wav(&tone));
    }
    clean.insert("tone", f32_wav(&gate_tone));
    fn read_of<'a>(
        m: &'a BTreeMap<&'static str, Vec<u8>>,
    ) -> impl FnMut(&str) -> Result<Vec<u8>, String> + 'a {
        move |name: &str| {
            m.get(name.strip_suffix(".wav").unwrap_or(name))
                .cloned()
                .ok_or_else(|| "missing".to_string())
        }
    }
    let (clean_doc, clean_pass) =
        evaluate("meta", read_of(&clean), "8000\n", STRESS_MAX_PEAK, None);
    assert!(clean_pass, "{clean_doc}");
    let e = judge_gate_fails(&clean_doc, clean_pass, "\"dc_dbfs\":-40.00")
        .expect_err("a clean render passed the planted judge");
    assert!(e.contains("expected a failure"), "{e}");

    let mut planted = clean.clone();
    planted.insert("silence", f32_wav(&[0.01f32; 256]));
    let (bad_doc, bad_pass) =
        evaluate("meta", read_of(&planted), "8000\n", STRESS_MAX_PEAK, None);
    assert!(!bad_pass, "{bad_doc}");
    let e = judge_gate_pass(&bad_doc, bad_pass)
        .expect_err("a planted defect passed the pass judge");
    assert!(e.contains("expected a pass"), "{e}");
}

/// A null judge that accepts a number is not a control; a pair judge that
/// accepts an empty list is not a control.
#[test]
fn the_meter_judges_go_red_too() {
    let e = judge_near(2.0, 1.0, 0.1, "probe")
        .expect_err("a wrong answer passed the tolerance judge");
    assert!(e.contains("expected"), "{e}");
    let e = judge_none(Some(-3.0), "level")
        .expect_err("a number passed the null judge");
    assert!(e.contains("expected nothing"), "{e}");
    let e = judge_masking_pair(&[], 1000.0, 2000.0, 20.0)
        .expect_err("an empty pair list passed the pair judge");
    assert!(e.contains("no 1000→2000 pair"), "{e}");
    let e = judge_no_masking_pair(&[(1000.0, 2000.0, 30.0)], 1000.0, 2000.0)
        .expect_err("a planted pair passed the null judge");
    assert!(e.contains("unexpected"), "{e}");
}

#[test]
fn the_table_runs_green() {
    let mut out = Vec::new();
    let ok = controls::run(&mut out).expect("write");
    let text = String::from_utf8(out).expect("utf8");
    assert!(ok, "{text}");
    assert_eq!(text.matches("\nPASS  ").count(), PINNED.len(), "{text}");
    assert!(!text.contains("FAIL"), "{text}");
}
