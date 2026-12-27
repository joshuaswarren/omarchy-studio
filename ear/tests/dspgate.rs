//! Gate B3.2 unit coverage: each failing condition gets a WAV that trips
//! it, and one clean set proves the doc + pass flag. WAVs are synthesized
//! f32 in memory — a render of length N is 44 header bytes + 4N.

use omarchy_studio_ear::dspgate::{
    cpu_pct, dc_dbfs, evaluate, max_step, nan_inf_subnormal, off_harmonic_db, second_diff_db,
};
use omarchy_studio_ear::wav::Wav;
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
    eval_hash(
        renders,
        timing,
        omarchy_studio_ear::dspgate::STRESS_MAX_PEAK,
        None,
    )
}

fn eval_at(
    renders: HashMap<&'static str, Vec<u8>>,
    timing: &str,
    peak_limit: f64,
) -> (String, bool) {
    eval_hash(renders, timing, peak_limit, None)
}

fn eval_hash(
    renders: HashMap<&'static str, Vec<u8>>,
    timing: &str,
    peak_limit: f64,
    expect_hash: Option<&str>,
) -> (String, bool) {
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
        expect_hash,
    )
}

fn clean_renders() -> HashMap<&'static str, Vec<u8>> {
    // Sweep: an exact 1 kHz sine at 48 kHz over 10 whole cycles —
    // nonzero, finite, far from DC or clicks.
    let sweep: Vec<f32> = (0..480)
        .map(|i| (i as f32 * 2.0 * std::f32::consts::PI / 48.0).sin() * 0.5)
        .collect();
    // Tone: the 997 Hz reference fundamental; whole cycles do not exist
    // under 48 kHz, so the residual sits a few dB of window leakage
    // below total — still far under the off-harmonic bound.
    let tone: Vec<f32> = (0..480)
        .map(|i| {
            (i as f32 * 2.0 * std::f32::consts::PI * 997.0 / 48000.0).sin() * 0.5
        })
        .collect();
    let mut m = HashMap::new();
    for name in ["impulse", "silence", "noise", "stress6db", "sweep", "choke"] {
        m.insert(name, f32_wav(&sweep));
    }
    m.insert("tone", f32_wav(&tone));
    m
}

#[test]
fn a_clean_render_dir_passes() {
    // 8 us/block of 1.333 ms = 0.6% — inside the 2% budget.
    let (doc, pass) = eval(clean_renders(), "8000\n9000\n7000\n");
    assert!(pass, "{doc}");
    assert!(doc.contains("\"pass\":true"), "{doc}");
    assert!(doc.contains("\"cpu_mean_pct\":0.60"), "{doc}");
    assert!(
        doc.contains("\"nan_inf_subnormal\":{\"impulse\":0"),
        "{doc}"
    );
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
    let hot: Vec<f32> = (0..256)
        .map(|i| if i % 2 == 0 { 4.5 } else { -4.5 })
        .collect();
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

fn wav_of(channels: Vec<Vec<f64>>) -> Wav {
    Wav {
        sample_rate: 48_000.0,
        channels,
        seconds: 0.0,
    }
}

fn f32_wav_stereo(left: &[f32], right: &[f32]) -> Vec<u8> {
    let mut b = f32_wav(&[]);
    let data: Vec<u8> = left
        .iter()
        .zip(right)
        .flat_map(|(l, r)| [l.to_le_bytes(), r.to_le_bytes()].concat())
        .collect();
    b[22..24].copy_from_slice(&2u16.to_le_bytes()); // channels
    b[28..32].copy_from_slice(&384_000u32.to_le_bytes()); // byte rate
    b[32..34].copy_from_slice(&8u16.to_le_bytes()); // block align
    b[4..8].copy_from_slice(&(36 + data.len() as u32).to_le_bytes());
    b[40..44].copy_from_slice(&(data.len() as u32).to_le_bytes());
    b.extend_from_slice(&data);
    b
}

#[test]
fn dc_is_measured_per_channel_so_opposite_offsets_do_not_cancel() {
    // +0.1 on the left and -0.1 on the right pool to a mean of exactly zero.
    assert!((dc_dbfs(&wav_of(vec![vec![0.1; 64], vec![-0.1; 64]])) + 20.0).abs() < 1e-9);
    assert!((dc_dbfs(&wav_of(vec![vec![0.0; 64], vec![-0.01; 64]])) + 40.0).abs() < 1e-9);
    let mut renders = clean_renders();
    renders.insert("noise", f32_wav_stereo(&[0.1; 128], &[-0.1; 128]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"dc_dbfs\":-20.00"), "{doc}");
    assert!(doc.contains("dc: -20.00 dBFS > -60"), "{doc}");
}

#[test]
fn dc_dbfs_signs_and_degenerate_inputs() {
    // The sign of the offset does not matter: -0.1 reads -20 dBFS, not NaN.
    assert!((dc_dbfs(&wav_of(vec![vec![-0.1; 10]])) + 20.0).abs() < 1e-9);
    assert!((dc_dbfs(&wav_of(vec![vec![0.1; 10]])) + 20.0).abs() < 1e-9);
    // A zero-mean signal, no samples, and no channels read -inf.
    assert_eq!(
        dc_dbfs(&wav_of(vec![vec![0.5, -0.5, 0.5, -0.5]])),
        f64::NEG_INFINITY
    );
    assert_eq!(dc_dbfs(&wav_of(vec![vec![]])), f64::NEG_INFINITY);
    assert_eq!(dc_dbfs(&wav_of(vec![])), f64::NEG_INFINITY);
    // An empty channel does not hide the other one.
    assert!((dc_dbfs(&wav_of(vec![vec![], vec![0.01; 4]])) + 40.0).abs() < 1e-9);
}

#[test]
fn a_negative_dc_render_fails_the_gate() {
    let mut renders = clean_renders();
    renders.insert("silence", f32_wav(&[-0.01; 256]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"dc_dbfs\":-40.00"), "{doc}");
}

#[test]
fn max_step_is_the_largest_jump_in_either_direction_within_a_channel() {
    assert_eq!(max_step(&wav_of(vec![vec![0.0, 0.25, 0.5]])), 0.25);
    assert_eq!(max_step(&wav_of(vec![vec![1.0, -1.0]])), 2.0);
    assert_eq!(max_step(&wav_of(vec![vec![0.9, 0.0, 0.1]])), 0.9);
    // Steps are taken inside a channel, never from one channel to the next.
    assert_eq!(max_step(&wav_of(vec![vec![0.0, 0.0], vec![1.0, 1.0]])), 0.0);
    assert_eq!(max_step(&wav_of(vec![vec![0.0, 0.1], vec![0.0, 0.3]])), 0.3);
    assert_eq!(max_step(&wav_of(vec![vec![0.7]])), 0.0);
    assert_eq!(max_step(&wav_of(vec![])), 0.0);
}

#[test]
fn a_falling_click_in_the_sweep_fails_and_the_bound_is_inclusive() {
    let mut renders = clean_renders();
    renders.insert("sweep", f32_wav(&[0.4, -0.4, 0.4]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"sweep_max_step\":0.80"), "{doc}");
    assert!(doc.contains("sweep: click step 0.800 > 0.5"), "{doc}");
    // A single 0.5 jump was under the old step bound; the d2 detector
    // reads the slope break as a click and the gate fails it.
    let mut renders = clean_renders();
    renders.insert("sweep", f32_wav(&[0.0, 0.5, 0.5]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"sweep_d2_dbfs\":-6.02"), "{doc}");
    assert!(doc.contains("sweep: slope-break click -6.0 dB > -18"), "{doc}");

    // A bump under the curvature bound passes: one +0.05 offset sample
    // inside a clean sweep is roughness, not a click.
    let mut sweep: Vec<f32> = (0..480)
        .map(|i| (i as f32 * 2.0 * std::f32::consts::PI / 48.0).sin() * 0.5)
        .collect();
    sweep[240] += 0.05;
    let mut renders = clean_renders();
    renders.insert("sweep", f32_wav(&sweep));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(pass, "{doc}");
}

#[test]
fn a_negative_stress_peak_counts_and_the_limit_is_inclusive() {
    let mut renders = clean_renders();
    renders.insert("stress6db", f32_wav(&[0.0, -5.0, 0.5]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("\"stress_peak\":5.00"), "{doc}");
    assert!(doc.contains("stress6db: peak 5.00 > limit 4.00"), "{doc}");
    // A peak exactly at the limit passes (the render also has to hold DC, so alternate the sign).
    let at_limit = f32_wav(&[2.0, -2.0, 2.0, -2.0]);
    let mut renders = clean_renders();
    renders.insert("stress6db", at_limit);
    let (doc, pass) = eval_at(renders, "8000\n", 2.0);
    assert!(pass, "{doc}");
    let mut renders = clean_renders();
    renders.insert("stress6db", f32_wav(&[2.000_000_2, -2.0, 2.0, -2.0]));
    let (doc, pass) = eval_at(renders, "8000\n", 2.0);
    assert!(!pass, "{doc}");
}

#[test]
fn the_subnormal_boundary_is_the_smallest_normal_f32() {
    let count = |samples: Vec<f64>| nan_inf_subnormal(&wav_of(vec![samples]));
    assert_eq!(
        count(vec![f64::from(f32::MIN_POSITIVE)]),
        0,
        "the smallest normal is fine"
    );
    assert_eq!(
        count(vec![f64::from(f32::from_bits(0x007F_FFFF))]),
        1,
        "the largest subnormal is not"
    );
    assert_eq!(
        count(vec![f64::from(f32::from_bits(1))]),
        1,
        "the smallest subnormal is not"
    );
    assert_eq!(
        count(vec![f64::from(-f32::from_bits(1))]),
        1,
        "negative subnormals count"
    );
    assert_eq!(count(vec![0.0, -0.0]), 0, "zeros are not subnormal");
    assert_eq!(
        count(vec![f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 0.5]),
        3
    );
    // Every channel is scanned.
    assert_eq!(
        nan_inf_subnormal(&wav_of(vec![vec![0.1], vec![f64::NAN], vec![]])),
        1
    );
}

#[test]
fn failure_lines_name_the_render_and_the_count() {
    let mut renders = clean_renders();
    renders.insert("noise", f32_wav(&[0.0, f32::NAN, f32::NAN, 0.0]));
    let (doc, _) = eval(renders, "8000\n");
    assert!(doc.contains("noise: 2 NaN/Inf/subnormal samples"), "{doc}");
    let mut renders = clean_renders();
    renders.insert("sweep", f32_wav(&[0.0, f32::INFINITY, 0.0]));
    let (doc, _) = eval(renders, "8000\n");
    assert!(doc.contains("sweep: 1 NaN/Inf/subnormal samples"), "{doc}");
}

#[test]
fn the_cpu_budget_edges_and_the_timing_file_rules() {
    // 1/48000 s * 64 = 1 333 333 ns per block; 2% = 26 667 ns.
    let (doc, pass) = eval(clean_renders(), "26666\n");
    assert!(pass, "{doc}");
    let (doc, pass) = eval(clean_renders(), "26668\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("cpu: mean 2.00% >= 2%"), "{doc}");
    let (doc, pass) = eval(clean_renders(), "40000\n");
    assert!(doc.contains("cpu: mean 3.00% >= 2%"), "{doc}");
    assert!(!pass);
    // Blank lines, padding, and CRLF are fine; the worst block is reported but only the mean gates.
    let (doc, pass) = eval(clean_renders(), "\n 8000 \r\n\n  900000\r\n");
    assert!(doc.contains("\"cpu_max_pct\":67.50"), "{doc}");
    assert!(!pass, "the mean of 454000 ns is 34%: {doc}");
    let (doc, pass) = eval(clean_renders(), "8000\n8000\n8000\n1000000\n");
    assert!(!pass, "the mean of 256000 ns is 19%: {doc}");
    assert!(doc.contains("\"cpu_max_pct\":75.00"), "{doc}");
    // One unreadable line is not skipped: the whole file is refused.
    for text in ["8000\nabc\n", "8000\n-5\n", "8000\n1.5\n", "   \n\n"] {
        let (doc, pass) = eval(clean_renders(), text);
        assert!(!pass, "{text:?}: {doc}");
        assert!(
            doc.contains("timing.txt: no parseable block times"),
            "{text:?}: {doc}"
        );
        assert!(doc.contains("\"cpu_mean_pct\":null"), "{text:?}: {doc}");
    }
}

#[test]
fn absurd_block_times_fail_instead_of_wrapping_the_sum() {
    // Two u64::MAX values wrap a u64 sum to a tiny mean, which would read as a pass.
    let huge = format!("{}\n{}\n", u64::MAX, u64::MAX);
    let (doc, pass) = eval(clean_renders(), &huge);
    assert!(!pass, "{doc}");
    assert!(doc.contains("cpu: mean "), "{doc}");
    let (mean, max) = cpu_pct(&[u64::MAX, u64::MAX]).unwrap();
    assert!(mean > 1e11 && max > 1e11, "{mean} {max}");
}

#[test]
fn an_empty_render_fails_instead_of_passing_vacuously() {
    // Non-vacuity sentinel: a 0-frame render would pass the NaN scan, the DC
    // bound, the click bound and the peak bound without the gate having
    // measured anything. Fail closed instead.
    let mut renders = clean_renders();
    renders.insert("impulse", f32_wav(&[]));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("impulse: empty render"), "{doc}");
    assert!(doc.contains("\"frames\":{\"impulse\":0"), "{doc}");
}

#[test]
fn the_verdict_carries_frames_and_the_sweeps_tonal_fingerprint() {
    let (doc, pass) = eval(clean_renders(), "8000\n9000\n7000\n");
    assert!(pass, "{doc}");
    assert!(doc.contains("\"frames\":{\"impulse\":480"), "{doc}");
    assert!(doc.contains("\"choke\":480}"), "{doc}");
    assert!(doc.contains("\"sweep_band_1000_db\":"), "{doc}");
    assert!(doc.contains("\"sweep_crest_db\":"), "{doc}");
}

#[test]
fn the_verdict_doc_is_json_for_awkward_directory_names() {
    let (doc, _) = evaluate(
        "a \"quoted\"\\dir\u{1}\nx",
        |_| Err("no".into()),
        "8000\n",
        4.0,
        None,
    );
    assert!(
        doc.contains(r#""render_dir":"a \"quoted\"\\dir\u0001\nx""#),
        "{doc}"
    );
    assert!(!doc.contains("\\u{"), "{doc}");
    // Failure text goes through the same escaping.
    let (doc, _) = evaluate(
        "d",
        |_| Err("bad \"name\"\u{2}".into()),
        "8000\n",
        4.0,
        None,
    );
    assert!(doc.contains(r#"impulse: bad \"name\"\u0002"#), "{doc}");
}

// ---- voice probes -----------------------------------------------------------

use omarchy_studio_ear::dspgate::{
    CHOKE_CLICK_MAX_DB, METALLIC_MAX_DB, STEAL_MIN_DB, VOICE_RENDERS, choke_click_db,
    metallic_alias_db, steal_gap_db, voice_clock,
};

/// A struck voice: a short noise burst (the mallet) into a decaying sine, the
/// shape the real template renders. `fades` applies the 5 ms choke fade from
/// `frame`; `cuts` zeroes the render from `frame` (the defect: no ramp).
fn struck(burst_at: usize, hz: f64, cut: Option<usize>, fade: Option<usize>) -> Vec<f32> {
    (0..48_000)
        .map(|i| {
            let mut env = (-(i as f64) / (5.0 * 48_000.0)).exp();
            if let Some(t) = fade {
                if i >= t {
                    env *= (-((i - t) as f64) / 240.0).exp();
                }
            }
            let attack = (i as f64 / 48.0).min(1.0); // 1 ms ramp
            let noise = if i < 96 {
                ((i as u32).wrapping_mul(2654435761u32) as i64 as f64).sin() * 0.12
            } else {
                0.0
            };
            let tone = (2.0 * std::f64::consts::PI * hz * i as f64 / 48_000.0).sin() * 0.6 * env;
            let mut x = (noise + tone) * attack;
            if let Some(t) = cut {
                if i >= t {
                    x = 0.0;
                }
            }
            // The real renderer's gate counts subnormals, so a synthetic tail
            // that decays into the f32 subnormal range would fail the suite
            // for a reason it is not about.
            if x.abs() < 1.0e-30 {
                x = 0.0;
            }
            x as f32
        })
        .collect()
}

/// Two strikes 200 ms apart; three strikes 50 ms apart for the steal.
fn strikes(hz: f64, at: &[usize], cut: Option<usize>) -> Vec<f32> {
    let parts: Vec<Vec<f32>> = at.iter().map(|&t| shifted(&struck(0, hz, None, None), t)).collect();
    let mut out = vec![0.0f32; 48_000];
    for part in parts {
        for (i, x) in part.iter().enumerate() {
            out[i] += x;
        }
    }
    if let Some(t) = cut {
        for x in out.iter_mut().skip(t) {
            *x = 0.0;
        }
    }
    out
}

fn shifted(v: &[f32], by: usize) -> Vec<f32> {
    let mut out = vec![0.0f32; 48_000];
    for (i, x) in v.iter().enumerate() {
        if i + by < out.len() {
            out[i + by] = *x;
        }
    }
    out
}

fn voice_suite(choke: Vec<f32>, retrigger: Vec<f32>, steal: Vec<f32>) -> std::collections::HashMap<&'static str, Vec<u8>> {
    let mut m = clean_renders();
    m.insert("choke", f32_wav(&choke));
    m.insert("retrigger", f32_wav(&retrigger));
    m.insert("steal", f32_wav(&steal));
    m.insert(
        "voice.txt",
        b"# clap-render --voice\nalloy=0.5\nclock=8000.0\nchoke=0.0\n".to_vec(),
    );
    m
}

#[test]
fn voice_probes_only_run_when_the_renderer_wrote_them() {
    let (doc, pass) = eval(clean_renders(), "8000\n");
    assert!(pass, "{doc}");
    assert!(doc.contains("\"voice_click_db\":null"), "{doc}");
    assert!(doc.contains("\"voice_steal_gap_db\":null"), "{doc}");
    assert!(doc.contains("\"voice_metallic_db\":null"), "{doc}");
}

#[test]
fn clean_voice_probes_pass() {
    let suite = voice_suite(
        struck(0, 120.0, None, Some(11968)),
        strikes(120.0, &[0, 9600], None),
        strikes(120.0, &[0, 2400, 4800], None),
    );
    let (doc, pass) = eval(suite, "8000\n");
    assert!(pass, "{doc}");
    // The probes were measured: the verdict carries real numbers, not nulls.
    assert!(doc.contains("\"voice_click_db\":-"), "{doc}");
    assert!(doc.contains("\"voice_steal_gap_db\":-"), "{doc}");
    assert!(doc.contains("\"voice_metallic_db\":-"), "{doc}");
}

#[test]
fn a_choke_that_chops_is_a_click_the_gate_catches() {
    let suite = voice_suite(
        struck(0, 120.0, Some(11968), None),
        strikes(120.0, &[0, 9600], None),
        strikes(120.0, &[0, 2400, 4800], None),
    );
    let (doc, pass) = eval(suite, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("choke: click"), "{doc}");
}

#[test]
fn a_steal_that_mutes_leaves_a_hole_the_gate_catches() {
    let suite = voice_suite(
        struck(0, 120.0, None, Some(11968)),
        strikes(120.0, &[0, 9600], None),
        strikes(120.0, &[0, 2400, 4800], Some(2400)),
    );
    let (doc, pass) = eval(suite, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("steal: voice mutes"), "{doc}");
}

#[test]
fn images_that_rival_their_partial_are_metallic_aliasing() {
    // The strike plus its own sample & hold image at full level: the voice
    // sounds like metal because there is no reconstruction stage at all.
    let base = strikes(120.0, &[0, 9600], None);
    // Images of the 120 Hz partial under an 8000 Hz clock: 7880 and 8120,
    // sustained so the window sees their real level, not their decay.
    let image1 = sine_at(7880.0, 5.0, 0.4);
    let image2 = sine_at(8120.0, 5.0, 0.4);
    let mut aliased = base;
    for (i, x) in image1.iter().enumerate() {
        aliased[i] += x;
    }
    for (i, x) in image2.iter().enumerate() {
        aliased[i] += x;
    }
    let suite = voice_suite(
        struck(0, 120.0, None, Some(11968)),
        aliased,
        strikes(120.0, &[0, 2400, 4800], None),
    );
    let (doc, pass) = eval(suite, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("retrigger: metallic aliasing"), "{doc}");
}

fn sine_at(hz: f64, decay_tau: f64, amp: f64) -> Vec<f32> {
    (0..48_000)
        .map(|i| {
            let env = (-i as f64 / (decay_tau * 48_000.0)).exp();
            ((2.0 * std::f64::consts::PI * hz * i as f64 / 48_000.0).sin() * amp * env) as f32
        })
        .collect()
}

#[test]
fn voice_probes_fail_closed_on_an_empty_render() {
    let mut suite = voice_suite(
        struck(0, 120.0, None, Some(11968)),
        strikes(120.0, &[0, 9600], None),
        strikes(120.0, &[0, 2400, 4800], None),
    );
    suite.insert("steal", f32_wav(&[]));
    let (doc, pass) = eval(suite, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("steal: empty render"), "{doc}");
}

#[test]
fn the_voice_measures_are_honest_about_silence_and_clocks() {
    let silent = omarchy_studio_ear::wav::Wav {
        sample_rate: 48000.0,
        channels: vec![vec![0.0; 48_000]],
        seconds: 1.0,
    };
    assert_eq!(choke_click_db(&silent), 0.0);
    assert_eq!(steal_gap_db(&silent, &[9600]), f64::NEG_INFINITY);
    assert_eq!(metallic_alias_db(&silent, 8000.0), None);
    assert_eq!(voice_clock("clock=8000\n"), Some(8000.0));
    assert_eq!(voice_clock("clock=0\n"), None);
    assert_eq!(voice_clock("no clock here\n"), None);
    assert_eq!(voice_clock("clock=nan\n"), None);
    // The bounds must stay inside the units the checks use, so a refactor
    // cannot silently turn a dB bound into a ratio.
    assert!(CHOKE_CLICK_MAX_DB < 0.0);
    assert!(STEAL_MIN_DB < 0.0);
    assert!(METALLIC_MAX_DB < 0.0);
    assert_eq!(VOICE_RENDERS, ["choke", "retrigger", "steal"]);
}

#[test]
fn second_diff_db_reads_curvature_not_step() {
    // Flat and linear signals have zero interior curvature -> -inf.
    assert_eq!(
        second_diff_db(&wav_of(vec![vec![0.3; 16]])),
        f64::NEG_INFINITY
    );
    let ramp: Vec<f64> = (0..16).map(|i| i as f64).collect();
    assert_eq!(second_diff_db(&wav_of(vec![ramp])), f64::NEG_INFINITY);
    // A unit impulse bends by 1.0 -> 0 dB; a monotone 0.5 jump by -0.5.
    assert!((second_diff_db(&wav_of(vec![vec![0.0, 0.5, 0.0]])) - 0.0).abs() < 1e-9);
    assert!((second_diff_db(&wav_of(vec![vec![0.0, 0.5, 0.5]])) + 6.02).abs() < 0.01);
    // Worst channel wins.
    assert!((second_diff_db(&wav_of(vec![vec![0.0; 8], vec![0.0, 0.25, 0.25]])) + 12.04).abs() < 0.01);
}

#[test]
fn a_retrigger_click_under_the_step_bound_fails_the_d2_check() {
    // Voice steal mid-note: the level drops instantly at a non-zero
    // crossing but stays under the 0.5 step bound. The slope break
    // still trips the gate.
    let mut sweep: Vec<f32> = (0..480)
        .map(|i| (i as f32 * 2.0 * std::f32::consts::PI / 48.0).sin() * 0.5)
        .collect();
    for s in &mut sweep[150..] {
        *s *= 0.4;
    }
    let mut renders = clean_renders();
    renders.insert("sweep", f32_wav(&sweep));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("sweep: slope-break click"), "{doc}");
}

#[test]
fn off_harmonic_db_reads_energy_off_the_tone_grid() {
    // A 997 Hz tone at 48 kHz is fully captured by the harmonic grid.
    let on: Vec<f64> = (0..480)
        .map(|i| {
            (i as f64 * 2.0 * std::f64::consts::PI * 997.0 / 48000.0).sin() * 0.5
        })
        .collect();
    assert!(off_harmonic_db(&wav_of(vec![on]), 48000.0) < -9.0);
    // A tone between grid points is all residual -> ~0 dB.
    let off: Vec<f64> = (0..480)
        .map(|i| {
            (i as f64 * 2.0 * std::f64::consts::PI * 1500.0 / 48000.0).sin() * 0.5
        })
        .collect();
    assert!(off_harmonic_db(&wav_of(vec![off]), 48000.0) > -3.0);
    // The third grid harmonic (2991 Hz) counts as harmonic energy.
    let h3: Vec<f64> = (0..480)
        .map(|i| {
            (i as f64 * 2.0 * std::f64::consts::PI * 2991.0 / 48000.0).sin() * 0.5
        })
        .collect();
    assert!(off_harmonic_db(&wav_of(vec![h3]), 48000.0) < -9.0);
    // Silence and short renders read -inf.
    assert_eq!(
        off_harmonic_db(&wav_of(vec![vec![0.0; 64]]), 48000.0),
        f64::NEG_INFINITY
    );
    assert_eq!(
        off_harmonic_db(&wav_of(vec![vec![0.5; 4]]), 48000.0),
        f64::NEG_INFINITY
    );
}

#[test]
fn an_aliased_tone_render_fails_the_off_harmonic_check() {
    // A 1.5 kHz output sits off the 997 Hz grid: every other tone check
    // reads it clean, only the alias bound trips.
    let alias: Vec<f32> = (0..480)
        .map(|i| {
            (i as f32 * 2.0 * std::f32::consts::PI * 1500.0 / 48000.0).sin() * 0.5
        })
        .collect();
    let mut renders = clean_renders();
    renders.insert("tone", f32_wav(&alias));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("tone: off-harmonic"), "{doc}");
    assert!(!doc.contains("slope-break"), "{doc}");
}

#[test]
fn a_sample_and_hold_image_fails_the_tone_check() {
    // A 30x sample-and-hold (EPROM clock-rate replay) sprays images
    // around the 1.6 kHz hold frequency — off the 997 Hz grid — while
    // the hold steps break the slope hard enough to trip both detectors.
    let mut held = Vec::with_capacity(480);
    for i in 0..480usize {
        let s = (i / 30) as f32;
        held.push((s * 30.0 * 2.0 * std::f32::consts::PI * 997.0 / 48000.0).sin() * 0.5);
    }
    let mut renders = clean_renders();
    renders.insert("tone", f32_wav(&held));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("tone: off-harmonic"), "{doc}");
    assert!(doc.contains("tone: slope-break"), "{doc}");
}

#[test]
fn golden_hash_pins_the_whole_render_dir() {
    // The doc always carries the hash; a matching expectation passes.
    let (doc, pass) = eval(clean_renders(), "8000\n");
    assert!(pass, "{doc}");
    let hash = doc
        .split("\"render_hash\":\"")
        .nth(1)
        .and_then(|s| s.get(..64))
        .expect("render_hash field")
        .to_string();
    let (doc, pass) = eval_hash(clean_renders(), "8000\n", 4.0, Some(&hash));
    assert!(pass, "{doc}");
    // The same renders are deterministic: hashing twice gives the same digest.
    let (doc2, _) = eval(clean_renders(), "8000\n");
    assert!(doc2.contains(&format!("\"render_hash\":\"{hash}\"")), "{doc2}");

    // Any change to a render flips the digest and fails the expectation.
    let mut renders = clean_renders();
    renders.insert("noise", f32_wav(&[0.01; 128]));
    let (doc, pass) = eval_hash(renders, "8000\n", 4.0, Some(&hash));
    assert!(!pass, "{doc}");
    assert!(doc.contains("!= expected"), "{doc}");

    // A wrong expectation fails closed with the actual digest in the doc.
    let (doc, pass) = eval_hash(clean_renders(), "8000\n", 4.0, Some(&"0".repeat(64)));
    assert!(!pass, "{doc}");
    assert!(doc.contains(&format!("render_hash {hash} != expected")), "{doc}");
}

#[test]
fn empty_tone_and_choke_renders_fail_closed() {
    for name in ["tone", "choke"] {
        let mut renders = clean_renders();
        renders.insert(name, f32_wav(&[]));
        let (doc, pass) = eval(renders, "8000\n");
        assert!(!pass, "{name}: {doc}");
        assert!(doc.contains(&format!("{name}: empty render")), "{name}: {doc}");
    }
}

#[test]
fn equal_loudness_inharmonic_image_fails_the_aliasing_bound() {
    let mut renders = clean_renders();
    let mixed: Vec<f32> = (0..4800)
        .map(|i| {
            let t = i as f64 / 48000.0;
            let f0 = (2.0 * std::f64::consts::PI * 997.0 * t).sin() * 0.4;
            let img = (2.0 * std::f64::consts::PI * 1500.0 * t).sin() * 0.4;
            (f0 + img) as f32
        })
        .collect();
    renders.insert("tone", f32_wav(&mixed));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("tone: off-harmonic"), "{doc}");
}

#[test]
fn voice_mode_requires_voice_txt_to_disable_carrier_checks() {
    // Providing retrigger.wav + steal.wav without voice.txt must NOT suppress
    // the carrier-tracking slope-break / aliasing checks.
    let mut renders = clean_renders();
    renders.insert("retrigger", f32_wav(&[0.0; 480]));
    renders.insert("steal", f32_wav(&[0.0; 480]));
    let bad_tone: Vec<f32> = (0..4800)
        .map(|i| (2.0 * std::f64::consts::PI * 1500.0 * i as f64 / 48000.0).sin() as f32 * 0.4)
        .collect();
    renders.insert("tone", f32_wav(&bad_tone));
    let (doc, pass) = eval(renders, "8000\n");
    assert!(!pass, "{doc}");
    assert!(doc.contains("tone: off-harmonic"), "{doc}");
}
