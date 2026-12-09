//! Gate B3.2 unit coverage: each failing condition gets a WAV that trips
//! it, and one clean set proves the doc + pass flag. WAVs are synthesized
//! f32 in memory — a render of length N is 44 header bytes + 4N.

use omarchy_studio_ear::dspgate::{cpu_pct, evaluate};
use std::collections::HashMap;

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

fn eval(renders: HashMap<&'static str, Vec<u8>>, timing: &str) -> (String, bool) {
    eval_at(renders, timing, omarchy_studio_ear::dspgate::STRESS_MAX_PEAK)
}

fn eval_at(renders: HashMap<&'static str, Vec<u8>>, timing: &str, peak_limit: f64) -> (String, bool) {
    evaluate(
        "rd",
        move |name| {
            renders
                .get(name.strip_suffix(".wav").unwrap_or(name))
                .cloned()
                .ok_or("missing".into())
        },
        timing,
        peak_limit,
    )
}

fn clean_renders() -> HashMap<&'static str, Vec<u8>> {
    // A quiet sine-ish wiggle: nonzero, finite, far from DC or clicks.
    let tone: Vec<f32> = (0..512)
        .map(|i| (i as f32 * 0.1).sin() * 0.1)
        .collect();
    let mut m = HashMap::new();
    for name in ["impulse", "silence", "noise", "stress6db", "sweep"] {
        m.insert(name, f32_wav(&tone));
    }
    m
}

#[test]
fn a_clean_render_dir_passes() {
    // 8 us/block of 1.333 ms = 0.6% — inside the 2% budget.
    let (doc, pass) = eval(clean_renders(), "8000\n9000\n7000\n");
    assert!(pass, "{doc}");
    assert!(doc.contains("\"pass\":true"), "{doc}");
    assert!(doc.contains("\"cpu_mean_pct\":0.60"), "{doc}");
    assert!(doc.contains("\"nan_inf_subnormal\":{\"impulse\":0"), "{doc}");
}

#[test]
fn nan_inf_and_subnormals_each_fail() {
    for bad in [f32::NAN, f32::INFINITY, 1e-40] {
        let mut renders = clean_renders();
        renders.insert("noise", f32_wav(&[0.0, bad, 0.0]));
        let (doc, pass) = eval(renders, "8000\n");
        assert!(!pass, "{doc}");
        assert!(doc.contains("\"noise\":1"), "{doc}");
    }
}

#[test]
fn dc_offset_over_minus_sixty_fails() {
    let mut renders = clean_renders();
    // +0.01 DC = -40 dBFS — over the -60 bound.
    renders.insert("silence", f32_wav(&[0.01; 256]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"dc_dbfs\":-40.00"), "{doc}");
}

#[test]
fn non_finite_sweep_fails_instead_of_slipping_the_click_check() {
    // NaN: f64::max drops it inside max_step, so the sweep must also run
    // the non-finite scan. Inf: skips the is_finite-guarded click check.
    for bad in [f32::NAN, f32::INFINITY] {
        let mut renders = clean_renders();
        renders.insert("sweep", f32_wav(&[0.0, bad, 0.0]));
        let (doc, pass) = eval(renders, "8000\n");
        assert!(!pass, "{doc}");
        assert!(doc.contains("\"sweep\":1"), "{doc}");
    }
}

#[test]
fn a_click_in_the_sweep_fails() {
    let mut renders = clean_renders();
    let mut sweep = vec![0.0f32; 256];
    sweep[100] = 0.9; // 0.9 FS step — a click
    renders.insert("sweep", f32_wav(&sweep));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"sweep_max_step\":0.90"), "{doc}");
}

#[test]
fn stress_peak_over_limit_fails_closed_and_flag_override_passes() {
    // Alternating +-4.5: mean ~0 so DC stays clean; peak 4.5 > 4.0 bound.
    let hot: Vec<f32> = (0..256).map(|i| if i % 2 == 0 { 4.5 } else { -4.5 }).collect();
    let mut renders = clean_renders();
    renders.insert("stress6db", f32_wav(&hot));
    let (doc, pass) = eval(renders.clone(), "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"stress_peak\":4.50"), "{doc}");
    assert!(doc.contains("peak 4.50 > limit 4.00"), "{doc}");
    // Same render under a raised bound passes the peak check.
    let (doc, pass) = eval_at(renders, "8000\n", 5.0);
    assert!(pass, "{doc}");
    assert!(doc.contains("\"peak_limit\":5.00"), "{doc}");
}

#[test]
fn over_budget_cpu_fails_and_missing_files_fail_closed() {
    // 26.667 us/block is exactly 2%; a mean above it fails.
    let (doc, pass) = eval(clean_renders(), "30000\n40000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("cpu: mean 2.62%"), "{doc}");

    let (doc, pass) = eval(HashMap::new(), "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("impulse: missing"), "{doc}");

    let (doc, pass) = eval(clean_renders(), "");
    assert!(!pass, "{doc}");
    assert!(doc.contains("timing.txt"), "{doc}");
}

#[test]
fn cpu_pct_math() {
    // 1.333 ms block: 13333 ns = ~1%, 26667 ns = ~2%.
    let (mean, max) = cpu_pct(&[13333, 26667]).unwrap();
    assert!((mean - 1.5).abs() < 0.05, "{mean}");
    assert!((max - 2.0).abs() < 0.05, "{max}");
    assert_eq!(cpu_pct(&[]), None);
}

#[test]
fn non_finite_or_nonpositive_peak_limit_fails_closed() {
    // NaN/inf would silently disable the bound (peak > NaN is always
    // false); a bound that can never hold is a config bug, not a pass.
    for limit in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 0.0, -1.0] {
        let (doc, pass) = eval_at(clean_renders(), "8000\n9000\n", limit);
        assert!(!pass, "limit {limit} must fail closed: {doc}");
        assert!(doc.contains("invalid peak limit"), "{limit}: {doc}");
    }
}
